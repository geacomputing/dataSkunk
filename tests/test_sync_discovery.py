import json
import sys
from pathlib import Path

from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.sync.discovery import permitted_endpoint
from dataskunk.explorer.sync.store import SnapshotStore
from dataskunk.explorer.sync import workflow


def saved_result(task):
    return {"provider": task["provider"], "dataset_id": task["dataset_id"], "status": "ok", "normalized": {"identifier": task["dataset_id"], "provider": {"identifier": task["provider"]}}}


def test_new_record_endpoints_are_restricted_to_catalogue_metadata():
    url = "https://cds.climate.copernicus.eu/api/catalogue/v1/collections/example"
    assert permitted_endpoint("cds", "example", url)
    assert not permitted_endpoint("ads", "example", url)
    assert not permitted_endpoint("cds", "example", url + "?token=synthetic")
    assert not permitted_endpoint("cds", "example", "https://evil.test/api/catalogue/v1/collections/example")
    assert permitted_endpoint("cmems", "item", "https://stac.marine.copernicus.eu/metadata/product/item/dataset.stac.json")
    assert not permitted_endpoint("cmems", "item", "https://stac.marine.copernicus.eu/metadata/product/item/data.nc")


def test_workflow_ingests_new_cached_stac_and_preserves_pending_work(tmp_path, monkeypatch):
    rows = (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())
    item = next(row for row in rows if row["provider"] == "cds")
    inventory = {"generated_at": "2026-12-09T12:00:00Z", "providers": {"cds": {"complete": True, "current": [{"identifier": item["dataset_id"], "source_url": item["source_url"]}]}}}
    inventory_path, input_path = tmp_path / "inventory.json", tmp_path / "normalized.jsonl"
    inventory_path.write_text(json.dumps(inventory)); input_path.write_text("")
    cache = tmp_path / "stac"; cache.mkdir()
    (cache / (digest(item["source_url"].encode()) + ".json")).write_text(json.dumps(item["document"]))
    store_path, output = tmp_path / "store.sqlite3", tmp_path / "output"
    argv = ["sync", "--input", str(input_path), "--inventory", str(inventory_path), "--store", str(store_path), "--output", str(output), "--stac-cache", str(cache), "--offline"]
    monkeypatch.setattr(sys, "argv", argv)
    workflow.main()
    first = json.loads((output / "sync_benchmark.json").read_text())
    assert first["new_stac_records"] == 1 and first["changes"] == {"added": 1}
    assert len(json.loads((output / "incremental_enrichment_plan.json").read_text())["datasets"]) == 1
    workflow.main()
    assert len(json.loads((output / "incremental_enrichment_plan.json").read_text())["datasets"]) == 1
    inventory["providers"]["cds"]["current"] = []
    inventory_path.write_text(json.dumps(inventory))
    workflow.main()
    assert json.loads((output / "incremental_enrichment_plan.json").read_text())["datasets"] == []
    store = SnapshotStore(store_path)
    assert store.db.execute("SELECT state FROM enrichment_queue").fetchone()[0] == "cancelled"
    store.close()
    inventory["providers"]["cds"]["current"] = [{"identifier": item["dataset_id"], "source_url": item["source_url"]}]
    inventory_path.write_text(json.dumps(inventory))
    workflow.main()
    assert len(json.loads((output / "incremental_enrichment_plan.json").read_text())["datasets"]) == 1


def test_missing_new_stac_marks_provider_incomplete(tmp_path, monkeypatch):
    url = "https://cds.climate.copernicus.eu/api/catalogue/v1/collections/new-dataset"
    inventory = {"generated_at": "2026-12-09T12:00:00Z", "providers": {"cds": {"complete": True, "current": [{"identifier": "new-dataset", "source_url": url}]}}}
    inventory_path, input_path = tmp_path / "inventory.json", tmp_path / "normalized.jsonl"
    inventory_path.write_text(json.dumps(inventory)); input_path.write_text("")
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["sync", "--input", str(input_path), "--inventory", str(inventory_path), "--store", str(tmp_path / "store.sqlite3"), "--output", str(output), "--stac-cache", str(tmp_path / "empty"), "--offline"])
    workflow.main()
    report = json.loads((output / "sync_benchmark.json").read_text())
    assert report["providers_complete"]["cds"] is False
    assert report["discovery_errors"][0]["kind"] == "source_unavailable"


def test_online_discovery_scrubs_synthetic_secrets_and_uses_metadata_only_endpoint(tmp_path, monkeypatch):
    import asyncio
    from dataskunk.explorer.sync import discovery
    secret = "SYNTHETIC-only-private-value"
    url = "https://cds.climate.copernicus.eu/api/catalogue/v1/collections/example"
    document = {"type": "Collection", "id": "example", "password": secret,
                "links": [{"rel": "service", "href": "https://example.test/metadata?token=" + secret}]}
    requested = []
    class Harvester:
        def __init__(self, *, cache, **kwargs): self.cache = cache
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def get_many(self, urls):
            requested.extend(urls)
            self.cache.put(url, document)
            return [(url, document, None)]
    monkeypatch.setattr(discovery, "MetadataOnlyHarvester", Harvester)
    inventory = {"generated_at": "2026-12-09T12:00:00Z", "providers": {"cds": {"current": [{"identifier": "example", "source_url": url}]}}}
    records, errors = asyncio.run(discovery.prepare_new(inventory, set(), tmp_path, inventory_path=tmp_path / "inventory", inventory_hash="x"))
    assert requested == [url] and not errors and len(records) == 1
    assert secret not in json.dumps(records)
    assert secret not in "".join(path.read_text() for path in tmp_path.glob("*.json"))


def test_catalogue_relisting_requeues_and_invalidates_old_lease(tmp_path):
    store = SnapshotStore(tmp_path / "state.sqlite3")
    item = {"identifier": "a", "provider": {"identifier": "cds"}, "catalogue_status": "listed"}
    store.ingest([item], {"cds": True})
    task = store.claim_enrichment("worker", now=100)
    item["catalogue_status"] = "not_listed"
    _, changes, _ = store.ingest([item], {"cds": True})
    assert any(change[2] == "removed_from_catalogue" for change in changes)
    assert store.pending_enrichment() == []
    assert not store.complete_enrichment(task, saved_result(task), now=101)
    item["catalogue_status"] = "listed"
    _, changes, _ = store.ingest([item], {"cds": True})
    assert any(change[2] == "relisted" for change in changes)
    assert store.pending_enrichment()[0]["state"] == "pending"
    store.close()


def test_successful_enrichment_and_ack_are_atomic(tmp_path):
    import sqlite3
    import pytest
    store = SnapshotStore(tmp_path / "state.sqlite3")
    item = {"identifier": "a", "provider": {"identifier": "cds"}}
    store.ingest([item], {"cds": True})
    task = store.claim_enrichment("worker", now=100)
    store.db.execute("CREATE TRIGGER reject_result BEFORE INSERT ON enrichment_results BEGIN SELECT RAISE(ABORT, 'injected'); END")
    store.db.commit()
    with pytest.raises(sqlite3.IntegrityError):
        store.complete_enrichment(task, saved_result(task), now=101)
    assert store.pending_enrichment()[0]["state"] == "leased"
    assert store.db.execute("SELECT count(*) FROM enrichment_results").fetchone()[0] == 0
    store.db.execute("DROP TRIGGER reject_result")
    store.db.commit()
    assert store.complete_enrichment(task, saved_result(task), now=101)
    assert store.pending_enrichment() == []
    assert store.db.execute("SELECT count(*) FROM enrichment_results").fetchone()[0] == 1
    store.close()
