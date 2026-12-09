"""Lease queued datasets, enrich metadata and atomically persist normalized results."""
from __future__ import annotations

import argparse
import json
import time
import uuid
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from dataskunk.explorer.enrichment.base import MetadataCache, digest
from dataskunk.explorer.enrichment.pilot import CF_TABLE, load_cf
from dataskunk.explorer.normalization.science_audit import CF95, parse_table
from dataskunk.explorer.providers.ads_api import ADSAdapter
from dataskunk.explorer.providers.api_base import ApiCache, RateLimiter, contains_redaction, scrub, secret_variants
from dataskunk.explorer.providers.cds_api import CDSAdapter
from dataskunk.explorer.providers.cmems_api import MarineAdapter
from dataskunk.explorer.providers.credentials import load
from dataskunk.explorer.sync.discovery import normalize_discovered, permitted_endpoint
from dataskunk.explorer.sync.store import SnapshotStore, canonical

PROVIDERS = ("cds", "ads", "cmems")


def _snapshot_source(store, task, url):
    row = store.db.execute("SELECT o.body FROM snapshot_records r JOIN objects o ON o.hash=r.object_hash WHERE r.snapshot_id=? AND r.provider=? AND r.dataset_id=?", (task["snapshot_id"], task["provider"], task["dataset_id"])).fetchone()
    if not row: return None, set()
    record = json.loads(row[0])
    checksums = {(claim.get("provenance") or {}).get("checksum") for claim in (record.get("claims") or {}).get("identifier", []) if (claim.get("provenance") or {}).get("source") == url and (claim.get("provenance") or {}).get("checksum")}
    return record, checksums


def drain(store_path: Path, inventory_path: Path, stac_cache: Path, api_cache: Path, cf_cache: Path, *, providers=PROVIDERS, limit=10, offline=False, interval=0.25, ttl_seconds=86400, include_ids=None):
    """Complete only tasks with a durable, source-checked normalized result."""
    if limit < 1 or interval < 0: raise ValueError("Invalid worker limit or interval")
    if not providers or any(provider not in PROVIDERS for provider in providers): raise ValueError("Unsupported provider")
    if include_ids is not None and (not isinstance(include_ids, (list, tuple, set)) or any(not isinstance(value, str) or not value for value in include_ids)):
        raise ValueError("Invalid dataset selection")
    started = time.perf_counter()
    inventory_bytes = inventory_path.read_bytes()
    inventory = json.loads(inventory_bytes)
    current = {(provider, item["identifier"]): item for provider, info in inventory["providers"].items() for item in info.get("current", [])}
    cf_source = MetadataCache(cf_cache, stac_cache, offline=True)
    raw95 = cf_source.read(CF95, fetch=True)
    if raw95:
        try: table = parse_table(raw95)
        except (ValueError, KeyError, ET.ParseError): table = {}
    else:
        table = {}
    cf_url = CF95 if table else CF_TABLE
    if not table: table = load_cf(cf_source)
    cf_checksum = cf_source.sources.get(cf_url, {}).get("sha256")
    store = SnapshotStore(store_path)
    owner = "worker-" + uuid.uuid4().hex
    counts, request_counts = Counter(), {}
    try:
        for provider in providers:
            if sum(counts.values()) >= limit: break
            limiter = RateLimiter(interval)
            adapter = None
            attempted = set()
            try:
                try: credentials = load(provider)
                except ValueError: credentials = None
                secrets = tuple(value for value in ((credentials.key, credentials.username, credentials.password) if credentials else ()) if value)
                variants = secret_variants(secrets)
                cache = ApiCache(api_cache, ttl_seconds=ttl_seconds, secrets=secrets) if credentials else None
                while sum(counts.values()) < limit:
                    task = store.claim_enrichment(owner, lease_seconds=600, provider=provider, exclude_ids=attempted, include_ids=include_ids)
                    if not task: break
                    attempted.add(task["dataset_id"])
                    failure = None
                    try:
                        if not credentials:
                            failure = "credentials_unavailable"
                        record = cache.get(provider, task["dataset_id"], offline=offline) if not failure else None
                        if not failure and not record and offline:
                            failure = "offline_cache_miss"
                        item = current.get((provider, task["dataset_id"]))
                        url = item.get("source_url") if item else None
                        if not failure and (not url or not permitted_endpoint(provider, task["dataset_id"], url)):
                            failure = "source_unavailable"
                        if not failure:
                            path = stac_cache / (digest(url.encode()) + ".json")
                            try:
                                raw = path.read_bytes(); document = json.loads(raw)
                            except (OSError, ValueError):
                                failure = "source_unavailable"
                        if not failure and (not isinstance(document, dict) or document.get("id") != task["dataset_id"]):
                            failure = "source_unavailable"
                        if not failure:
                            previous_normalized, expected = _snapshot_source(store, task, url)
                            sanitized = scrub(document, ())
                            sanitized_hash = digest(canonical(sanitized).encode())
                            if not expected or not expected.intersection({digest(raw), sanitized_hash}):
                                failure = "source_changed"
                        if not failure:
                            document = scrub(document, variants)
                            if contains_redaction(document): failure = "metadata_error"
                        if not failure and not record:
                            if adapter is None:
                                adapter = {"cds": CDSAdapter, "ads": ADSAdapter, "cmems": MarineAdapter}[provider](credentials, limiter)
                                authentication = adapter.connect()
                                if authentication != "authenticated":
                                    failure = authentication if authentication in {"authentication_failed", "connection_error", "credentials_unavailable"} else "connection_error"
                            if not failure:
                                if provider == "cmems":
                                    claims, status = adapter.harvest(task["dataset_id"], item.get("parent_identifier"), url)
                                else:
                                    claims, status = adapter.harvest(task["dataset_id"])
                                if status in {"ok", "ok_partial"}:
                                    record = cache.put(provider, task["dataset_id"], claims, secrets, metadata_status=status)
                                else:
                                    failure = status if status in {"authentication_failed", "metadata_unavailable", "metadata_error", "identity_mismatch"} else "metadata_error"
                        if not failure:
                            claims = scrub(record["claims"], variants)
                            normalized = normalize_discovered(provider, task["dataset_id"], url, document,
                                inventory_path=inventory_path, inventory_hash=digest(inventory_bytes), inventory_timestamp=inventory.get("generated_at"),
                                candidates=claims, retrieved_at=record["retrieved_at"], cf_table=table, cf_checksum=cf_checksum, cf_table_url=cf_url)
                            result = {"provider": provider, "dataset_id": task["dataset_id"], "status": "cached_metadata" if offline else record.get("status", "ok"),
                                      "source_status": record.get("status", "ok"), "stac_raw_sha256": digest(raw), "stac_sanitized_sha256": sanitized_hash,
                                      "provider_claims_sha256": record["sha256"], "cf_table": cf_url, "cf_table_sha256": cf_checksum, "retrieved_at": record["retrieved_at"],
                                      "claims": claims, "normalized": normalized, "normalized_scope": "stac_plus_current_provider_claims",
                                      "previous_normalized": previous_normalized}
                            result = scrub(result, variants)
                            if contains_redaction(result.get("normalized")): failure = "normalization_error"
                            elif store.complete_enrichment(task, result): counts["completed"] += 1
                            else: counts["stale"] += 1
                    except Exception:
                        failure = "worker_error"
                    if failure:
                        store.release_enrichment(task, failure)
                        counts[failure] += 1
                        # Dataset-specific failures remain pending but do not
                        # prevent independent work. Authentication failures
                        # block this provider for the current run.
                        if failure in {"credentials_unavailable", "authentication_failed", "connection_error"}: break
            finally:
                request_counts[provider] = limiter.requests
                if adapter and hasattr(adapter, "close"): adapter.close()
        pending_rows = store.pending_enrichment()
        pending = len(pending_rows)
        selected_pending = sum(row["provider"] in providers and (include_ids is None or row["dataset_id"] in include_ids) for row in pending_rows)
    finally:
        store.close()
    cache_bytes = sum(path.stat().st_size for path in api_cache.rglob("*") if path.is_file()) if api_cache.exists() else 0
    return {"counts": dict(counts), "http_requests": request_counts, "pending": pending, "selected_pending": selected_pending, "offline": offline,
            "elapsed_seconds": round(time.perf_counter() - started, 3), "api_cache_bytes": cache_bytes, "store_bytes": store_path.stat().st_size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=Path(".cache/explorer_catalogue/snapshots.sqlite3"))
    parser.add_argument("--inventory", type=Path, default=Path("reports/catalogue/current_inventory.json"))
    parser.add_argument("--stac-cache", type=Path, default=Path(".cache/stac"))
    parser.add_argument("--api-cache", type=Path, default=Path(".cache/provider_api"))
    parser.add_argument("--cf-cache", type=Path, default=Path(".cache/enrichment"))
    parser.add_argument("--provider", choices=PROVIDERS, action="append")
    parser.add_argument("--ids-file", type=Path, help="JSON array of dataset identifiers to process")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--interval", type=float, default=0.25)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--refresh", action="store_true", help="Ignore cached provider claims")
    args = parser.parse_args()
    if args.offline and args.refresh: parser.error("--offline and --refresh cannot be combined")
    ids = json.loads(args.ids_file.read_bytes()) if args.ids_file else None
    print(json.dumps(drain(args.store, args.inventory, args.stac_cache, args.api_cache, args.cf_cache,
                           providers=tuple(args.provider or PROVIDERS), limit=args.limit, offline=args.offline, interval=args.interval,
                           ttl_seconds=0 if args.refresh else 86400, include_ids=ids), indent=2))


if __name__ == "__main__": main()
