import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.harvesting import catalogue_harvest, catalogue_inventory
from dataskunk.explorer.providers.credentials import Credentials
from dataskunk.explorer.providers.cmems_api import parse_cached_item
from dataskunk.explorer.harvesting.marine_live import summarize


@pytest.mark.asyncio
async def test_inventory_incomplete_does_not_claim_removed(tmp_path, monkeypatch):
    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def get_json(self, url):
            if "marine" in url: return {"type": "Catalog", "links": [{"rel": "child", "href": "bad.json"}]}
            return {"collections": [], "links": []}
        async def get_many(self, urls): return [(url, None, "failure") for url in urls]
    monkeypatch.setattr(catalogue_inventory, "JsonHarvester", Client)
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"datasets": [{"service": "cmems", "identifier": "old", "source_url": "https://example.test/old"}]}))
    result = await catalogue_inventory.inventory(path, tmp_path / "cache", tmp_path / "current.json")
    assert not result["providers"]["cmems"]["complete"]
    assert result["providers"]["cmems"]["missing_from_current"] == []
    assert result["providers"]["cmems"]["unresolved_if_incomplete"] == 1


def test_worker_resumes_and_preserves_cached_snapshot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path(".cache/stac").mkdir(parents=True)
    source_url = "https://example.test/collection"
    (Path(".cache/stac") / (digest(source_url.encode()) + ".json")).write_text(json.dumps({"id": "example"}))
    calls = []
    class Adapter:
        def __init__(self, credentials, limiter): pass
        def connect(self): return "authenticated"
        def harvest(self, dataset): calls.append(dataset); return [], "ok"
    monkeypatch.setattr(catalogue_harvest, "CDSAdapter", Adapter)
    monkeypatch.setattr(catalogue_harvest, "load", lambda _: Credentials(key="test-secret"))
    items = [{"identifier": "example", "source_url": source_url}]
    catalogue_harvest.worker("cds", items, tmp_path / "out", tmp_path / "api", 0)
    catalogue_harvest.worker("cds", items, tmp_path / "out", tmp_path / "api", 0)
    assert calls == ["example"]
    assert len((tmp_path / "out/cds.jsonl").read_text().splitlines()) == 1


def test_official_marine_parser_keeps_variable_scopes(monkeypatch):
    import pystac
    from copernicusmarine.catalogue_parser.models import CopernicusMarinePart
    monkeypatch.setattr(pystac.Item, "from_dict", lambda data: object())
    part = SimpleNamespace(model_dump=lambda **kw: {"services": [{"service_name": "subset", "variables": [{"short_name": "temp", "standard_name": "sea_water_temperature", "units": "K", "coordinates": [{"axis": "z", "coordinate_id": "depth", "coordinate_unit": "m", "values": [0, 10]}]}]}]})
    monkeypatch.setattr(CopernicusMarinePart, "from_metadata_item", lambda *a: part)
    claims, status = parse_cached_item({"id": "example_202601"}, "https://example.test/item")
    assert status == "cached_stac_parsed"
    assert any(c["field"] == "variable_units" and c["value"] == "K" and c["scope"] == "variable:temp" for c in claims)
    assert any(c["field"] == "vertical_coordinates" and c["scope"] == "variable:temp" for c in claims)


def test_retired_successor_requires_matching_product_base_and_part(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path(".cache/stac").mkdir(parents=True)
    cache = tmp_path / "marine"; cache.mkdir()
    url = "https://example.test/old/dataset.stac.json"
    (Path(".cache/stac") / (digest(url.encode()) + ".json")).write_text(json.dumps({"properties": {"admp_retired_date": "2020-01-01T00:00:00Z"}}))
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"datasets": [{"service": "cmems", "identifier": "demo_202001", "parent_identifier": "P", "source_url": url}]}))
    product = {"product_id": "P", "status": "ok", "retrieved_at": "2020-01-01T00:00:00Z", "payload": {"products": [{"product_id": "P", "datasets": [{"dataset_id": "demo", "versions": [{"label": "202101", "parts": [{"name": "default", "services": [{}], "url_metadata": "https://example.test/demo_202101/dataset.stac.json"}]}]}]}]}}
    (cache / (digest(b"P") + ".json")).write_text(json.dumps(product))
    result = summarize(baseline, cache, tmp_path / "out", 0, 0)
    row = json.loads((tmp_path / "out/marine_verification.jsonl").read_text())
    assert result["retired_in_past"] == 1
    assert result["possible_successors_for_retired"] == 1
    assert row["successor"]["dataset_id"] == "demo_202101"
    assert row["data_availability"] == "unknown"
