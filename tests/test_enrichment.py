import json

import pytest

from dataskunk.explorer.enrichment import cds, cmems
from dataskunk.explorer.enrichment.base import MetadataCache, digest
from dataskunk.explorer.enrichment.pilot import cf_check, variable_conflict, scalar_conflict
from dataskunk.explorer.enrichment.ecmwf_parameters import enrich as enrich_parameters
from dataskunk.explorer.enrichment.native_headers import enrich as enrich_headers


def test_offline_cache_replay_and_checksum(tmp_path, monkeypatch):
    import httpx
    url = "https://example.test/metadata.json"
    raw = b'{"value": 3}'
    cache_dir = tmp_path / "enrichment"
    cache_dir.mkdir()
    path = cache_dir / (digest(url.encode()) + ".json")
    record = {"url": url, "body_hex": raw.hex(), "sha256": digest(raw), "retrieved_at": "2026-01-01T00:00:00Z", "byte_count": len(raw)}
    path.write_text(json.dumps(record))
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: pytest.fail("offline accessed the network"))
    cache = MetadataCache(cache_dir, tmp_path / "stac", offline=True)
    assert cache.json(url, fetch=True) == {"value": 3}
    assert cache.requests == 0
    record["sha256"] = "bad"; path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="Invalid cache entry"):
        cache.read(url)


def test_metadata_cache_does_not_log_or_fetch_signed_urls(tmp_path, monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: pytest.fail("signed URL was fetched"))
    cache = MetadataCache(tmp_path / "enrichment", tmp_path / "stac")
    assert cache.read("https://example.test/metadata?token=private-value", fetch=True) is None
    assert "private-value" not in str(cache.errors)


def test_grouped_form_variables_keep_source_and_request_scope():
    class Cache:
        def json(self, url, fetch=False):
            return [{"name": "variable", "details": {"groups": [{"values": ["a", "b"]}, {"values": ["a", "c"]}]}}, {"name": "pressure_level", "details": {"values": ["100", "200"]}}]
    results = cds.enrich({"links": [{"rel": "form", "href": "form.json"}]}, "https://example.test/collection", Cache())
    var = next(c for c in results if c["field"] == "variables")
    assert var["value"] == ["a", "b", "c"]
    assert var["source_endpoint"] == "https://example.test/form.json"
    assert next(c for c in results if c["field"] == "vertical_coordinates")["scope"] == "request_options"


def test_vertical_spacing_and_cf_validation():
    class Cache:
        def json(self, url, fetch=False): return None
    doc = {"assets": {"timeChunked": {"viewDims": {"elevation": {"units": "m", "coords": {"values": [-10, -5, -2]}}}}}}
    value = cmems.enrich(doc, "https://example.test/item", Cache())[0]
    assert value["value"] == {"minimum": 3, "maximum": 5, "unit": "m", "spacing": "variable"}
    assert value["value_origin"] == "derived"
    assert cf_check("sea_water_temperature", {})["status"] == "undetermined"
    assert cf_check("sea_water_temperature", {"sea_water_temperature": "K"})["status"] == "valid"
    assert cf_check("sea_water_temperature standard_error", {"sea_water_temperature": "K"})["status"] == "valid"
    assert cf_check("sea_water_temperature invalid_modifier", {"sea_water_temperature": "K"})["status"] == "invalid_syntax"


def test_variable_conflicts_preserve_both_values():
    claim = {"scope": "variable:thetao", "field": "variable_units", "value": "degree_Celsius"}
    result = variable_conflict(claim, {"thetao": {"unit": "K"}})
    assert result["original"] == "K"
    assert result["candidate"] == "degree_Celsius"
    assert claim["value"] == "degree_Celsius"
    dataset_claim = {"scope": "dataset", "field": "grid_type", "value": "Gaussian"}
    baseline = {"grid_type": {"provenance": json.dumps([{"value": "regular"}])}}
    assert scalar_conflict(dataset_claim, baseline)["original"] == "regular"


def test_parameter_database_requires_published_id():
    class Cache:
        def __init__(self): self.urls = []
        def json(self, url, fetch=False):
            self.urls.append(url)
            return {"id": 167, "name": "2 metre temperature", "unit_id": 2} if "/param/" in url else {"id": 2, "name": "K"}
    cache = Cache()
    doc = {"properties": {"cube:variables": {"t": {"paramId": 167}, "unknown": {"name": "temperature"}}}}
    claims = enrich_parameters(doc, cache)
    assert len(cache.urls) == 2
    assert [claim["value"] for claim in claims] == ["2 metre temperature", "K"]
    assert all(claim["scope"] == "variable:t" for claim in claims)


def test_native_headers_only_follow_explicit_metadata_links():
    class Cache:
        def __init__(self): self.urls = []
        def read(self, url, fetch=False): self.urls.append(url); return b"Dataset { Int32 x; } x;"
    cache = Cache()
    doc = {"links": [{"rel": "data", "href": "https://example.test/data.nc"}, {"rel": "metadata", "href": "https://example.test/data.nc.dds"}]}
    claims = enrich_headers(doc, cache)
    assert cache.urls == ["https://example.test/data.nc.dds"]
    assert claims[0]["field"] == "native_header"
