import json
from pathlib import Path

from dataskunk.explorer.enrichment.base import candidate, digest
from dataskunk.explorer.providers.credentials import Credentials
from dataskunk.explorer.sync.discovery import normalize_discovered
from dataskunk.explorer.sync.enrichment_worker import drain
from dataskunk.explorer.sync.store import SnapshotStore


def setup_item(tmp_path):
    fixtures = (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())
    item = next(row for row in fixtures if row["provider"] == "cds")
    inventory = {"generated_at": "2026-12-09T12:00:00Z", "providers": {"cds": {"complete": True, "current": [{"identifier": item["dataset_id"], "source_url": item["source_url"]}]}}}
    inventory_path = tmp_path / "inventory.json"
    inventory_path.write_text(json.dumps(inventory))
    stac = tmp_path / "stac"; stac.mkdir()
    source = stac / (digest(item["source_url"].encode()) + ".json")
    source.write_text(json.dumps(item["document"]))
    normalized = normalize_discovered("cds", item["dataset_id"], item["source_url"], item["document"], inventory_path=inventory_path, inventory_hash=digest(inventory_path.read_bytes()), inventory_timestamp=inventory["generated_at"])
    return item, inventory_path, stac, source, normalized


def build_store(path, normalized):
    store = SnapshotStore(path)
    store.ingest([normalized], {"cds": True})
    store.close()


def test_worker_completes_persists_and_replays_offline(tmp_path, monkeypatch):
    import dataskunk.explorer.sync.enrichment_worker as worker
    item, inventory, stac, source, normalized = setup_item(tmp_path)
    first, second = tmp_path / "first.sqlite3", tmp_path / "second.sqlite3"
    build_store(first, normalized); build_store(second, normalized)
    calls = []
    class Adapter:
        def __init__(self, credentials, limiter): pass
        def connect(self): calls.append("auth"); return "authenticated"
        def harvest(self, dataset):
            calls.append("harvest")
            return [candidate("temporal_resolution", "PT1H", item["source_url"], "test form"),
                    candidate("temporal_start", "1900-01-01T00:00:00Z", item["source_url"], "test form")], "ok"
        def close(self): pass
    monkeypatch.setattr(worker, "load", lambda provider: Credentials(key="SYNTHETIC-private-key"))
    monkeypatch.setattr(worker, "CDSAdapter", Adapter)
    api_cache, cf_cache = tmp_path / "api", tmp_path / "cf"
    result = drain(first, inventory, stac, api_cache, cf_cache, providers=("cds",), limit=1, interval=0)
    assert result["counts"] == {"completed": 1} and result["pending"] == 0
    assert calls == ["auth", "harvest"]
    store = SnapshotStore(first)
    saved = json.loads(store.db.execute("SELECT body FROM enrichment_results").fetchone()[0]); store.close()
    assert saved["normalized"]["identifier"] == item["dataset_id"]
    assert saved["normalized_scope"] == "stac_plus_current_provider_claims"
    assert saved["previous_normalized"]["identifier"] == item["dataset_id"]
    assert any(c["value"] == "PT1H" for c in saved["normalized"]["claims"]["temporal_resolution"])
    api_claim = next(c for c in saved["normalized"]["claims"]["temporal_resolution"] if c["value"] == "PT1H")
    assert api_claim["provenance"]["checksum"] is None
    assert saved["normalized"]["claims"]["identifier"][0]["provenance"]["checksum"]
    starts = saved["normalized"]["claims"]["temporal_start"]
    assert len(starts) >= 2 and any(c["value"] == "1900-01-01T00:00:00Z" and c["conflict"] for c in starts)
    assert any(c["field"] == "temporal_start" for c in saved["normalized"]["extensions"]["conflict_details"])
    assert "SYNTHETIC-private-key" not in json.dumps(saved)
    replay = drain(second, inventory, stac, api_cache, cf_cache, providers=("cds",), limit=1, offline=True, interval=0)
    assert replay["counts"] == {"completed": 1} and replay["http_requests"]["cds"] == 0
    assert calls == ["auth", "harvest"]
    store = SnapshotStore(second)
    replayed = json.loads(store.db.execute("SELECT body FROM enrichment_results").fetchone()[0]); store.close()
    assert replayed["normalized"] == saved["normalized"]


def test_worker_failure_remains_pending_and_changed_source_is_not_acknowledged(tmp_path, monkeypatch):
    import dataskunk.explorer.sync.enrichment_worker as worker
    item, inventory, stac, source, normalized = setup_item(tmp_path)
    path = tmp_path / "store.sqlite3"; build_store(path, normalized)
    class Failed:
        def __init__(self, credentials, limiter): pass
        def connect(self): return "authenticated"
        def harvest(self, dataset): return [], "metadata_error"
        def close(self): pass
    monkeypatch.setattr(worker, "load", lambda provider: Credentials(key="synthetic"))
    monkeypatch.setattr(worker, "CDSAdapter", Failed)
    result = drain(path, inventory, stac, tmp_path / "api", tmp_path / "cf", providers=("cds",), limit=1, interval=0)
    assert result["counts"] == {"metadata_error": 1} and result["pending"] == 1
    store = SnapshotStore(path)
    assert store.db.execute("SELECT status FROM enrichment_attempts").fetchone()[0] == "metadata_error"
    assert store.db.execute("SELECT count(*) FROM enrichment_results").fetchone()[0] == 0
    store.close()
    document = json.loads(source.read_text()); document["title"] = "changed source"
    source.write_text(json.dumps(document))
    result = drain(path, inventory, stac, tmp_path / "api", tmp_path / "cf", providers=("cds",), limit=1, interval=0)
    assert result["counts"] == {"source_changed": 1} and result["pending"] == 1


def test_provider_identity_mismatch_remains_pending_with_specific_status(tmp_path, monkeypatch):
    import dataskunk.explorer.sync.enrichment_worker as worker
    item, inventory, stac, source, normalized = setup_item(tmp_path)
    path = tmp_path / "store.sqlite3"; build_store(path, normalized)
    class Adapter:
        def __init__(self, credentials, limiter): pass
        def connect(self): return "authenticated"
        def harvest(self, dataset): return [], "identity_mismatch"
        def close(self): pass
    monkeypatch.setattr(worker, "load", lambda provider: Credentials(key="synthetic"))
    monkeypatch.setattr(worker, "CDSAdapter", Adapter)
    result = drain(path, inventory, stac, tmp_path / "api", tmp_path / "cf", providers=("cds",), limit=1, interval=0)
    assert result["counts"] == {"identity_mismatch": 1} and result["pending"] == 1
    store = SnapshotStore(path)
    assert store.db.execute("SELECT status FROM enrichment_attempts").fetchone()[0] == "identity_mismatch"
    assert store.db.execute("SELECT count(*) FROM enrichment_results").fetchone()[0] == 0
    store.close()


def test_worker_continues_after_dataset_specific_failure(tmp_path, monkeypatch):
    import dataskunk.explorer.sync.enrichment_worker as worker
    first, inventory_path, stac, source, first_normalized = setup_item(tmp_path)
    fixtures = (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())
    second = next(row for row in fixtures if row["provider"] == "cds" and row["dataset_id"] != first["dataset_id"])
    inventory = json.loads(inventory_path.read_text())
    inventory["providers"]["cds"]["current"].append({"identifier": second["dataset_id"], "source_url": second["source_url"]})
    inventory_path.write_text(json.dumps(inventory))
    (stac / (digest(second["source_url"].encode()) + ".json")).write_text(json.dumps(second["document"]))
    second_normalized = normalize_discovered("cds", second["dataset_id"], second["source_url"], second["document"], inventory_path=inventory_path, inventory_hash=digest(inventory_path.read_bytes()), inventory_timestamp=inventory["generated_at"])
    path = tmp_path / "state.sqlite3"
    store = SnapshotStore(path); store.ingest([first_normalized, second_normalized], {"cds": True}); store.close()
    identifiers = sorted([first["dataset_id"], second["dataset_id"]])
    class Adapter:
        def __init__(self, credentials, limiter): pass
        def connect(self): return "authenticated"
        def harvest(self, dataset):
            if dataset == identifiers[0]: return [], "metadata_error"
            return [candidate("temporal_resolution", "PT1H", "https://example.test/metadata", "test form")], "ok"
        def close(self): pass
    monkeypatch.setattr(worker, "load", lambda provider: Credentials(key="synthetic"))
    monkeypatch.setattr(worker, "CDSAdapter", Adapter)
    result = drain(path, inventory_path, stac, tmp_path / "api", tmp_path / "cf", providers=("cds",), limit=2, interval=0)
    assert result["counts"] == {"metadata_error": 1, "completed": 1}
    assert result["pending"] == 1


def test_worker_uses_checksummed_cf95_when_available(tmp_path, monkeypatch):
    import dataskunk.explorer.sync.enrichment_worker as worker
    from dataskunk.explorer.normalization.science_audit import CF95
    item, inventory, stac, source, normalized = setup_item(tmp_path)
    path = tmp_path / "store.sqlite3"; build_store(path, normalized)
    cf_cache = tmp_path / "cf"; cf_cache.mkdir()
    raw = b'<standard_name_table><entry id="air_temperature"><canonical_units>K</canonical_units></entry></standard_name_table>'
    entry = {"url": CF95, "body_hex": raw.hex(), "sha256": digest(raw), "retrieved_at": "2026-01-01T00:00:00Z", "byte_count": len(raw)}
    (cf_cache / (digest(CF95.encode()) + ".json")).write_text(json.dumps(entry))
    class Adapter:
        def __init__(self, credentials, limiter): pass
        def connect(self): return "authenticated"
        def harvest(self, dataset):
            return [candidate("cf_standard_names", "air_temperature", item["source_url"], "test", scope="variable:t")], "ok"
        def close(self): pass
    monkeypatch.setattr(worker, "load", lambda provider: Credentials(key="synthetic"))
    monkeypatch.setattr(worker, "CDSAdapter", Adapter)
    result = drain(path, inventory, stac, tmp_path / "api", cf_cache, providers=("cds",), limit=1, interval=0)
    assert result["counts"] == {"completed": 1}
    store = SnapshotStore(path)
    saved = json.loads(store.db.execute("SELECT body FROM enrichment_results").fetchone()[0]); store.close()
    assert saved["cf_table"] == CF95 and saved["cf_table_sha256"] == digest(raw)
    claim = next(claim for claim in saved["normalized"]["claims"]["cf_standard_names"] if claim["value"] == "air_temperature")
    assert claim["semantic_validation"]["status"] == "valid"
    assert claim["semantic_validation"]["table"] == CF95


def test_worker_can_target_selected_ids_without_claiming_other_tasks(tmp_path, monkeypatch):
    import dataskunk.explorer.sync.enrichment_worker as worker
    first, inventory_path, stac, source, first_normalized = setup_item(tmp_path)
    fixtures = (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())
    second = next(row for row in fixtures if row["provider"] == "cds" and row["dataset_id"] != first["dataset_id"])
    inventory = json.loads(inventory_path.read_text())
    inventory["providers"]["cds"]["current"].append({"identifier": second["dataset_id"], "source_url": second["source_url"]})
    inventory_path.write_text(json.dumps(inventory))
    (stac / (digest(second["source_url"].encode()) + ".json")).write_text(json.dumps(second["document"]))
    second_normalized = normalize_discovered("cds", second["dataset_id"], second["source_url"], second["document"], inventory_path=inventory_path, inventory_hash=digest(inventory_path.read_bytes()), inventory_timestamp=inventory["generated_at"])
    path = tmp_path / "state.sqlite3"
    store = SnapshotStore(path); store.ingest([first_normalized, second_normalized], {"cds": True}); store.close()
    monkeypatch.setattr(worker, "load", lambda provider: Credentials(key="synthetic"))
    result = drain(path, inventory_path, stac, tmp_path / "api", tmp_path / "cf", providers=("cds",), limit=5, offline=True, include_ids=[second["dataset_id"]])
    assert result["counts"] == {"offline_cache_miss": 1}
    assert result["pending"] == 2 and result["selected_pending"] == 1
    store = SnapshotStore(path)
    attempts = store.db.execute("SELECT dataset_id,status FROM enrichment_attempts").fetchall()
    assert attempts == [(second["dataset_id"], "offline_cache_miss")]
    store.close()
