"""Normalize newly discovered, metadata-only STAC records for synchronization."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

from dataskunk.core.models.metadata import CatalogueStatus, Claim, MetadataStatus, Provenance
from dataskunk.explorer.audit.engine import validate
from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.harvesting.stac import DiskCache, JsonHarvester
from dataskunk.explorer.normalization.common import normalize
from dataskunk.explorer.providers.api_base import scrub
from dataskunk.explorer.providers.extraction import extract

HOSTS = {"cds": "cds.climate.copernicus.eu", "ads": "ads.atmosphere.copernicus.eu", "cmems": "stac.marine.copernicus.eu"}


def permitted_endpoint(provider, identifier, url):
    """Only a specific provider's catalogue document can be fetched."""
    try:
        if not isinstance(identifier, str) or identifier in {".", ".."} or "/" in identifier or "\\" in identifier:
            return False
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != HOSTS[provider] or parts.username or parts.password or parts.query or parts.fragment or parts.port not in (None, 443):
            return False
        if provider in {"cds", "ads"}:
            return parts.path == "/api/catalogue/v1/collections/" + quote(identifier, safe="-_.~")
        segments = parts.path.strip("/").split("/")
        return len(segments) == 4 and segments[0] == "metadata" and segments[-2] == quote(identifier, safe="-_.~") and segments[-1] == "dataset.stac.json"
    except (ValueError, KeyError, TypeError):
        return False


class SanitizedCache(DiskCache):
    def put(self, url, payload):
        super().put(url, scrub(payload, ()))


class MetadataOnlyHarvester(JsonHarvester):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        # A redirect could otherwise escape the verified catalogue URL and
        # point to a data asset or a different host.
        self.client.follow_redirects = False


def normalize_discovered(provider, identifier, url, document, *, inventory_path, inventory_hash, inventory_timestamp):
    if not isinstance(document, dict) or document.get("id") != identifier:
        raise ValueError("Source identity mismatch")
    document = scrub(document, ())
    raw = json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    source_hash = digest(raw)
    extracted = extract(provider, document)
    baseline = {}
    for field, evidence in extracted.items():
        state, reason = validate(field, evidence)
        provenance = [{"source": digest(url.encode()) + ".json", "path": path, "value": value} for path, value in evidence]
        baseline[field] = {"status": state, "reason": reason, "provenance": json.dumps(provenance, ensure_ascii=False)}
    entry = {"provider": provider, "identifier": identifier, "source_url": url, "baseline": baseline, "candidates": []}
    model = normalize(entry, document, {url: {"sha256": source_hash}})
    model.catalogue_status = CatalogueStatus.LISTED
    model.catalogue_status_evidence = [Claim(value="listed", status=MetadataStatus.VALID,
        provenance=Provenance(source=str(inventory_path), checksum=inventory_hash, retrieved_at=inventory_timestamp,
                              method="identifier comparison against refreshed STAC inventory", origin="derived"))]
    model.extensions["harvest_status"] = "initial_stac_only"
    model.extensions["source_checksum_scope"] = "sanitized canonical STAC document"
    return model.model_dump(mode="json")


async def prepare_new(inventory, known, cache: Path, *, inventory_path: Path, inventory_hash: str, offline=False, concurrency=3, interval=0.25):
    """Fetch only newly listed STAC documents; failures leave completeness false."""
    if concurrency < 1 or interval < 0: raise ValueError("Invalid metadata request limits")
    missing, errors, records = [], [], []
    for provider, info in inventory["providers"].items():
        if provider not in HOSTS: continue
        for item in info.get("current", []):
            identifier, url = item.get("identifier"), item.get("source_url")
            if (provider, identifier) in known: continue
            if not isinstance(identifier, str) or not isinstance(url, str) or not permitted_endpoint(provider, identifier, url):
                errors.append({"provider": provider, "dataset_id": identifier, "kind": "unsafe_metadata_endpoint"})
            else:
                missing.append((provider, identifier, url))
    disk = SanitizedCache(cache, timedelta(days=1), False)
    documents = {}
    for _, _, url in missing:
        if offline:
            path = disk._path(url)
            try: documents[url] = json.loads(path.read_bytes())
            except (OSError, ValueError): pass
        else:
            doc = disk.get(url)
            if doc is not None: documents[url] = doc
    pending = [url for _, _, url in missing if url not in documents]
    if pending and not offline:
        async with MetadataOnlyHarvester(cache=disk, concurrency=concurrency, timeout_seconds=30, retries=3, request_interval=interval) as client:
            for url, document, error in await client.get_many(pending):
                if document is not None: documents[url] = document
    for provider, identifier, url in missing:
        document = documents.get(url)
        if document is None:
            errors.append({"provider": provider, "dataset_id": identifier, "kind": "source_unavailable"})
            continue
        try:
            records.append(normalize_discovered(provider, identifier, url, document,
                inventory_path=inventory_path, inventory_hash=inventory_hash, inventory_timestamp=inventory.get("generated_at")))
        except (ValueError, KeyError, TypeError):
            errors.append({"provider": provider, "dataset_id": identifier, "kind": "source_invalid"})
    return records, errors
