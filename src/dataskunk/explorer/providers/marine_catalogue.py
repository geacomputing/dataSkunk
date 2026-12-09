"""Metadata-only Marine Toolbox catalogue parsing with an explicit transport.

The Toolbox high-level describe call does not expose a session injection hook.
This adapter uses its pinned catalogue parser with a controlled connection.
"""
from __future__ import annotations

import json
import time
from urllib.parse import unquote, urlsplit

import requests
from copernicusmarine.catalogue_parser.catalogue_parser import (
    _check_product, _construct_marine_data_store_product, fetch_all_products_items, merge_catalogues,
)
from copernicusmarine.catalogue_parser.models import CopernicusMarineCatalogue
from copernicusmarine.core_functions.marine_datastore_config import CatalogueConfig
from dataskunk.explorer.providers.api_base import scrub

CONFIG_URL = "https://stac.marine.copernicus.eu/clients-config-v1"


def permitted_metadata_url(url, *, allow_root=False):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.password or parts.query or parts.fragment or parts.port not in (None, 443):
            return False
        decoded = unquote(parts.path)
        if unquote(decoded) != decoded or "\\" in decoded or any(segment in {".", ".."} for segment in decoded.split("/")):
            return False
        if parts.hostname == "stac.marine.copernicus.eu":
            return parts.path == "/clients-config-v1" or (parts.path.startswith("/metadata/") and (parts.path.endswith(".json") or allow_root))
        if parts.hostname == "s3.waw3-1.cloudferro.com":
            return parts.path.startswith("/mdl-metadata/") and (parts.path.endswith(".json") or allow_root)
        return False
    except (TypeError, ValueError):
        return False


class MarineMetadataConnection:
    def __init__(self, limiter, *, timeout=30, max_bytes=20_000_000, retries=2):
        self.limiter, self.timeout, self.max_bytes, self.retries = limiter, timeout, max_bytes, retries
        self.session = requests.Session()

    def close(self):
        self.session.close()

    def get_json_file(self, url):
        if not permitted_metadata_url(url):
            raise ValueError("Unapproved Marine metadata endpoint")
        for attempt in range(self.retries + 1):
            self.limiter.wait()
            try:
                with self.session.get(url, timeout=self.timeout, allow_redirects=False, stream=True) as response:
                    if 300 <= response.status_code < 400: raise ValueError("Marine metadata redirects are not followed")
                    response.raise_for_status()
                    mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                    if mime != "application/json" and not mime.endswith("+json"):
                        raise ValueError("Marine endpoint did not return JSON metadata")
                    chunks, length = [], 0
                    for chunk in response.iter_content(chunk_size=65536):
                        length += len(chunk)
                        if length > self.max_bytes: raise ValueError("Marine metadata response exceeds limit")
                        chunks.append(chunk)
                value = json.loads(b"".join(chunks))
                if not isinstance(value, dict): raise ValueError("Invalid Marine metadata response")
                return scrub(value, ())
            except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as error:
                response = getattr(error, "response", None)
                code = getattr(response, "status_code", None)
                if attempt >= self.retries or (code is not None and code not in {408, 429, 500, 502, 503, 504}): raise
                retry_after = getattr(response, "headers", {}).get("Retry-After", "")
                delay = min(float(retry_after), 30.0) if str(retry_after).isdigit() else 0.5 * (2 ** attempt)
                time.sleep(delay)
        raise RuntimeError("Marine metadata retry loop ended unexpectedly")


def describe_metadata(connection, *, product_id=None, dataset_id=None):
    """Use official Toolbox parsing on public metadata through the given connection."""
    if not product_id and not dataset_id:
        raise ValueError("A Marine product or dataset is required")
    configuration = connection.get_json_file(CONFIG_URL)
    results = []
    for item in configuration.get("catalogues", []):
        config = CatalogueConfig(stac_catalogue_url=item["stac"], dataset_product_mapping_url=item["idMapping"], root_metadata_url=item["stacRoot"].rstrip("/"))
        if not (permitted_metadata_url(config.stac_catalogue_url) and permitted_metadata_url(config.dataset_product_mapping_url) and permitted_metadata_url(config.root_metadata_url, allow_root=True)):
            raise ValueError("Unapproved Marine catalogue configuration")
        product_ids = [product_id] if product_id else []
        if not product_ids and dataset_id:
            mapped = connection.get_json_file(config.dataset_product_mapping_url).get(dataset_id)
            product_ids = mapped.split(",") if isinstance(mapped, str) and mapped else []
        if not product_ids: continue
        products = fetch_all_products_items(connection=connection, force_product_ids=product_ids, force_dataset_id=dataset_id,
            max_concurrent_requests=0, catalogue_config=config, disable_progress_bar=True, raise_on_error=True)
        parsed = []
        for product in products:
            if product:
                value = _construct_marine_data_store_product(product, dataset_id, True)
                if value and _check_product(value, product_ids): parsed.append(value)
        if parsed: results.append(CopernicusMarineCatalogue(products=sorted(parsed, key=lambda value: value.product_id)))
    return merge_catalogues(results)
