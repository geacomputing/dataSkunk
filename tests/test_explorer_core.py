import json

import pytest

from dataskunk.core.models.metadata import Availability, Axis, Claim, Dataset, MetadataStatus, Provenance, Provider, Spatial, Temporal, Variable
from dataskunk.explorer.discovery.query import Query, evaluate
from dataskunk.explorer.normalization.classification import classify
from dataskunk.explorer.normalization.science import compare_values, resolution, unit_equivalence, vertical_kind
from dataskunk.explorer.sync.store import SnapshotStore


def saved_result(task):
    return {"provider": task["provider"], "dataset_id": task["dataset_id"], "status": "ok", "normalized": {"identifier": task["dataset_id"], "provider": {"identifier": task["provider"]}}}


def test_cf_dsg_classification_uses_metadata_not_title():
    assert classify({"title": "Drifter trajectory"}) == []
    result = classify({"properties": {"featureType": "trajectoryProfile"}})
    assert {x["label"] for x in result} == {"trajectory", "vertical_profile"}
    assert all(x["certainty"] == "confirmed" for x in result)
    assert any(x["label"] == "unstructured_mesh" for x in classify({"properties": {"cf_role": "mesh_topology"}}))


def test_udunits_normalization_and_semantic_conflict():
    assert unit_equivalence("degree_Celsius", "K")["status"] == "equivalent"
    assert unit_equivalence("degrees C", "K")["status"] == "equivalent"
    assert unit_equivalence("degree C", "K")["status"] == "equivalent"
    assert unit_equivalence("C", "K")["status"] == "unknown"
    assert unit_equivalence("C", "coulomb")["status"] == "equivalent"
    assert compare_values(273.15, 0, "K", "degrees C")["status"] == "equivalent"
    assert unit_equivalence("m", "s")["status"] == "incompatible"
    assert unit_equivalence("unknown", "m")["status"] == "unknown"
    assert unit_equivalence("days since 1900-01-01 00:00:00", "s")["status"] == "equivalent"
    assert unit_equivalence("m", "m", cell_methods="time: sum")["status"] == "unknown"
    assert resolution("PT1H")["value"] == 3600
    assert resolution("P1M")["status"] == "unknown"
    assert resolution(-2, "m", axis_step=True)["value"] == 2
    assert resolution(-2, "m")["status"] == "invalid"
    assert compare_values(1000, 1, "m", "km")["status"] == "equivalent"
    assert vertical_kind(Axis(name="level", unit="hPa"))["kind"] == "pressure"


def test_discovery_preserves_unknown_and_handles_intersections():
    dataset = Dataset(identifier="x", provider=Provider(identifier="test"), spatial=Spatial(bounding_boxes=[Claim(value=[170, -10, -170, 10], status=MetadataStatus.VALID)]), temporal=Temporal(extents=[Claim(value=[["2020-01-01T00:00:00Z", "2020-12-31T00:00:00Z"]], status=MetadataStatus.VALID)]), variables=[Variable(identifier="temp")], availability=Availability.UNKNOWN)
    result = evaluate(dataset, Query(variable="unknown", bbox=(175, -5, -175, 5), temporal=("2020-06-01", "2020-06-02")))
    assert result["match"] == "unknown"
    assert result["criteria"]["spatial"] == "possible"
    assert evaluate(dataset, Query(bbox=(0, 0, 10, 10))) is None
    assert evaluate(dataset, Query(temporal=("2025-01-01", "2025-12-31"))) is None
    assert evaluate(Dataset(identifier="y", provider=Provider(identifier="x")), Query(bbox=(0, 0, 1, 1)))["match"] == "unknown"


def test_query_alias_and_incomplete_conflicts_do_not_exclude():
    dataset = Dataset(identifier="x", provider=Provider(identifier="test"), variables=[Variable(identifier="t", standard_names=[Claim(value="new_name", status=MetadataStatus.VALID, semantic_validation={"status": "valid"})])], spatial=Spatial(bounding_boxes=[Claim(value=[0, 0, 10, 10], status=MetadataStatus.VALID), Claim(value=[0, 0, 999, 1], status=MetadataStatus.VALID)]))
    assert evaluate(dataset, Query(variable="old_name"), {"old_name": "new_name"})["match"] == "confirmed"
    assert evaluate(dataset, Query(bbox=(20, 20, 30, 30)))["match"] == "unknown"


def test_query_intersects_bbox_and_polygon():
    dataset = Dataset(identifier="x", provider=Provider(identifier="test"), spatial=Spatial(bounding_boxes=[Claim(value=[0, 0, 10, 10], status=MetadataStatus.VALID)]))
    polygon = {"type": "Polygon", "coordinates": [[[20, 20], [21, 20], [21, 21], [20, 21], [20, 20]]]}
    assert evaluate(dataset, Query(bbox=(0, 0, 10, 10), geometry=polygon)) is None


def test_snapshot_detects_changes_and_never_removes_from_incomplete_provider(tmp_path):
    store = SnapshotStore(tmp_path / "state.sqlite3")
    def item(identifier, status="listed", retired=None):
        return {"identifier": identifier, "provider": {"identifier": "p"}, "catalogue_status": status, "extensions": {"provider_properties": {"admp_retired_date": retired}}}
    s1, c1, created = store.ingest([item("a"), item("b")], {"p": True})
    assert created and len(c1) == 2
    s2, changes, _ = store.ingest([item("a", retired="2020-01-01")], {"p": False})
    assert any(c[2] == "retirement_declared" for c in changes)
    assert not any(c[2] == "removed" for c in changes)
    assert store.enrichment_plan(s2) == [{"provider": "p", "dataset_id": "a"}]
    _, changes, _ = store.ingest([item("a", retired="2020-01-01")], {"p": True})
    assert any(c[1] == "b" and c[2] == "removed" for c in changes)
    store.close()


def test_duplicate_snapshot_input_rolls_back(tmp_path):
    store = SnapshotStore(tmp_path / "s.sqlite3")
    item = {"identifier": "a", "provider": {"identifier": "p"}}
    with pytest.raises(ValueError): store.ingest([item, item], {"p": True})
    assert store.latest() is None
    store.close()


def test_snapshot_preserves_provenance_without_false_semantic_change(tmp_path):
    store = SnapshotStore(tmp_path / "s.sqlite3")
    item = {"identifier": "a", "provider": {"identifier": "p"}, "claims": {"v": [{"value": 1, "retrieved_at": "2025-01-01"}]}}
    store.ingest([item], {"p": True})
    item["claims"]["v"][0]["retrieved_at"] = "2026-01-01"
    snapshot, changes, created = store.ingest([item], {"p": True})
    assert created and changes == []
    body = store.db.execute("SELECT o.body FROM objects o JOIN snapshot_records r ON o.hash=r.object_hash WHERE r.snapshot_id=?", (snapshot,)).fetchone()[0]
    assert "2026-01-01" in body
    store.close()


def test_snapshot_reversion_keeps_history_and_advances_head(tmp_path):
    store = SnapshotStore(tmp_path / "s.sqlite3")
    item = {"identifier": "a", "provider": {"identifier": "p"}, "title": "one"}
    first, _, _ = store.ingest([item], {"p": True})
    item["title"] = "two"
    second, _, _ = store.ingest([item], {"p": True})
    item["title"] = "one"
    third, changes, created = store.ingest([item], {"p": True})
    assert created and third not in {first, second} and store.latest() == third
    assert any(change[2] == "modified" for change in changes)
    assert store.ingest([item], {"p": True}) == (third, [], False)
    store.close()


def test_incremental_plan_distinguishes_source_from_derived_changes(tmp_path):
    store = SnapshotStore(tmp_path / "s.sqlite3")
    item = {"identifier": "a", "provider": {"identifier": "p"}, "claims": {"identifier": [{"value": "a", "provenance": {"checksum": "source1"}}]}, "classifications": []}
    store.ingest([item], {"p": True})
    item["classifications"] = [{"label": "regular_grid"}]
    snapshot, changes, _ = store.ingest([item], {"p": True})
    assert any(change[2] == "modified" for change in changes)
    assert store.enrichment_plan(snapshot) == []
    item["claims"]["identifier"][0]["provenance"]["path"] = "updated.extraction.path"
    snapshot, changes, _ = store.ingest([item], {"p": True})
    assert any(change[2] == "modified" for change in changes)
    assert not any(change[2] == "source_modified" for change in changes)
    item["claims"]["identifier"][0]["provenance"]["checksum"] = "source2"
    snapshot, changes, _ = store.ingest([item], {"p": True})
    assert any(change[2] == "source_modified" for change in changes)
    assert store.enrichment_plan(snapshot) == [{"provider": "p", "dataset_id": "a"}]
    store.close()


def test_snapshot_transaction_rolls_back_after_database_failure(tmp_path):
    import sqlite3
    store = SnapshotStore(tmp_path / "s.sqlite3")
    first, _, _ = store.ingest([{"identifier": "a", "provider": {"identifier": "p"}}], {"p": True})
    store.db.execute("CREATE TRIGGER fail_insert BEFORE INSERT ON snapshot_records BEGIN SELECT RAISE(ABORT, 'injected'); END")
    store.db.commit()
    with pytest.raises(sqlite3.IntegrityError):
        store.ingest([{"identifier": "b", "provider": {"identifier": "p"}}], {"p": True})
    assert store.latest() == first
    assert store.db.execute("SELECT count(*) FROM snapshots").fetchone()[0] == 1
    store.close()


def test_variable_query_binds_coverage_and_never_uses_another_variable():
    def box_claim(bounds):
        return Claim(value=bounds, status=MetadataStatus.VALID)
    def time_claim(start, end):
        return Claim(value=[start + "T00:00:00Z", end + "T00:00:00Z"], status=MetadataStatus.VALID)
    dataset = Dataset(
        identifier="mixed", provider=Provider(identifier="test"), extensions={"variable_inventory_complete": True},
        variables=[
            Variable(identifier="temperature", spatial=Spatial(bounding_boxes=[box_claim([0, 0, 10, 10])]),
                     temporal=Temporal(extents=[time_claim("2020-01-01", "2020-12-31")]),
                     vertical=[Axis(name="depth", standard_name="depth", unit="m", values=[0, 10])]),
            Variable(identifier="salinity", spatial=Spatial(bounding_boxes=[box_claim([20, 20, 30, 30])]),
                     temporal=Temporal(extents=[time_claim("2022-01-01", "2022-12-31")]),
                     vertical=[Axis(name="depth", standard_name="depth", unit="m", values=[100, 200])]),
        ],
    )
    assert evaluate(dataset, Query(variable="temperature", bbox=(21, 21, 22, 22))) is None
    assert evaluate(dataset, Query(variable="temperature", temporal=("2022-06-01", "2022-06-02"))) is None
    assert evaluate(dataset, Query(variable="temperature", vertical=("depth", 120, 150, "m"))) is None
    result = evaluate(dataset, Query(variable="salinity", bbox=(21, 21, 22, 22), vertical=("depth", 120, 150, "m")))
    assert result["match"] == "possible"
    assert result["variable_matches"][0]["variable"] == "salinity"
    assert result["evidence"]["spatial"]["scope"] == "variable"
    dataset.extensions["variable_inventory_complete"] = False
    assert evaluate(dataset, Query(variable="temperature", bbox=(21, 21, 22, 22)))["match"] == "unknown"


def test_dataset_fallback_cannot_exclude_a_selected_variable():
    dataset = Dataset(identifier="x", provider=Provider(identifier="p"),
        spatial=Spatial(bounding_boxes=[Claim(value=[0, 0, 1, 1], status=MetadataStatus.VALID)]),
        variables=[Variable(identifier="temperature")])
    result = evaluate(dataset, Query(variable="temperature", bbox=(10, 10, 11, 11)))
    assert result["match"] == "unknown"
    assert result["criteria"]["spatial"] == "unknown"


def test_unknown_standard_name_is_not_a_confirmed_variable_match():
    dataset = Dataset(identifier="x", provider=Provider(identifier="p"),
        variables=[Variable(identifier="x", standard_names=[Claim(value="air_temperature", status=MetadataStatus.UNKNOWN)])])
    assert evaluate(dataset, Query(variable="air_temperature"))["match"] == "unknown"


def test_durable_queue_recovers_expired_leases_and_rejects_stale_completion(tmp_path):
    path = tmp_path / "queue.sqlite3"
    item = {"identifier": "a", "provider": {"identifier": "p"}, "claims": {
        "identifier": [{"value": "a", "provenance": {"source": "stac", "checksum": "stac1"}}],
        "units": [{"value": "K", "provenance": {"source": "form", "checksum": "form1"}}]}}
    store = SnapshotStore(path)
    store.ingest([item], {"p": True})
    task = store.claim_enrichment("worker1", lease_seconds=10, now=100)
    assert task and store.claim_enrichment("worker2", now=105) is None
    store.close()
    store = SnapshotStore(path)
    # Re-ingesting an unchanged snapshot must retain unfinished work.
    assert store.ingest([item], {"p": True})[2] is False
    assert len(store.pending_enrichment()) == 1
    task2 = store.claim_enrichment("worker2", lease_seconds=10, now=111)
    assert task2 and not store.complete_enrichment(task, saved_result(task), now=111)
    # A complementary-source change invalidates an in-flight worker.
    item["claims"]["units"][0]["provenance"]["checksum"] = "form2"
    _, changes, _ = store.ingest([item], {"p": True})
    assert any(change[2] == "source_modified" for change in changes)
    assert not store.complete_enrichment(task2, saved_result(task2), now=112)
    task3 = store.claim_enrichment("worker3", now=112)
    assert task3["revision"] > task2["revision"]
    assert store.complete_enrichment(task3, saved_result(task3), now=112)
    assert store.pending_enrichment() == []
    store.close()


def test_presence_comparison_uses_identical_assessed_cohorts(tmp_path):
    from dataskunk.explorer.normalization.quality import run
    catalogue = tmp_path / "catalogue.jsonl"
    catalogue.write_text(Dataset(identifier="x", provider=Provider(identifier="p")).model_dump_json() + "\n")
    fields = tmp_path / "fields.csv"
    fields.write_text("provider,before_status,before_present,after_present\np,explicit_valid,True,True\np,explicit_valid,True,\np,not_assessed,False,True\n")
    conflicts = tmp_path / "conflicts.jsonl"
    conflicts.write_text("")
    result = run(catalogue, fields, conflicts, tmp_path / "cache", tmp_path / "output")
    assert result["dataset_field_presence"]["p"] == {"before_denominator": 1, "before_present": 1, "after_denominator": 1, "after_present": 1}


def test_query_projection_preserves_results_and_provenance(tmp_path):
    from dataskunk.explorer.discovery.projection import build, verify_fresh
    from dataskunk.explorer.discovery.query import search, search_projected
    dataset = Dataset(identifier="x", provider=Provider(identifier="p"),
        variables=[Variable(identifier="temp", identifier_provenance=[Provenance(source="https://example.test/metadata")], spatial=Spatial(bounding_boxes=[Claim(value=[0, 0, 10, 10], status=MetadataStatus.VALID)]))],
        extensions={"variable_inventory_complete": True, "irrelevant": "large metadata"})
    source, projection = tmp_path / "source.jsonl", tmp_path / "projection.jsonl"
    source.write_text(dataset.model_dump_json() + "\n")
    assert build(source, projection)["records"] == 1
    assert verify_fresh(source, projection)
    queries = [Query(variable="temp", bbox=(1, 1, 2, 2)), Query(variable="missing"), Query(bbox=(20, 20, 21, 21)), Query(access_method="zarr")]
    for query in queries:
        assert list(search(source, query, {})) == list(search(projection, query, {}))
        assert list(search(source, query, {})) == list(search_projected(source, projection, query, {}))
    source.write_text(source.read_text() + "\n")
    assert not verify_fresh(source, projection)
    with pytest.raises(ValueError):
        list(search_projected(source, projection, Query(), {}))
    with pytest.raises(ValueError):
        build(source, source)


def test_reference_candidates_are_portable_and_honestly_unreviewed():
    from pathlib import Path
    from urllib.parse import urlsplit
    manifest = json.loads(Path("config/reference60_candidates.json").read_text())
    assert manifest["status"] == "unreviewed_candidates"
    assert {provider: len(rows) for provider, rows in manifest["providers"].items()} == {"ads": 16, "cds": 22, "cmems": 22}
    for provider, rows in manifest["providers"].items():
        assert len({row["dataset_id"] for row in rows}) == len(rows)
        for row in rows:
            assert row["review_status"] == "unreviewed"
            assert len(row["source_sha256"]) == 64
            parts = urlsplit(row["source_url"])
            assert parts.scheme == "https" and not (parts.username or parts.password or parts.query or parts.fragment)


def test_reference_query_designs_remain_explicitly_unreviewed():
    from pathlib import Path
    data = json.loads(Path("config/reference_query_candidates.json").read_text())
    assert data["status"] == "unreviewed_candidates"
    assert len(data["queries"]) >= 20
    assert len({q["id"] for q in data["queries"]}) == len(data["queries"])
    for item in data["queries"]:
        Query(**{key: value for key, value in item.items() if key != "id"})


def test_platform_lock_contains_only_public_hashed_urls():
    from pathlib import Path
    from urllib.parse import urlsplit
    lock = Path("config/locks/linux-64.explicit.txt").read_text().splitlines()
    urls = [urlsplit(line) for line in lock if line.startswith("https://")]
    assert "@EXPLICIT" in lock and len(urls) > 100
    assert all(not (url.username or url.password or url.query) and len(url.fragment) == 64 for url in urls)


def test_concurrent_queue_workers_cannot_claim_same_task(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    path = tmp_path / "queue.sqlite3"
    store = SnapshotStore(path)
    store.ingest([{"identifier": "a", "provider": {"identifier": "p"}}], {"p": True})
    store.close()
    barrier = Barrier(2)
    def acquire(owner):
        local = SnapshotStore(path)
        barrier.wait()
        try:
            return local.claim_enrichment(owner, now=100)
        finally:
            local.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = list(pool.map(acquire, ("one", "two")))
    assert sum(task is not None for task in tasks) == 1


def test_reused_worker_identity_cannot_complete_an_expired_lease(tmp_path):
    store = SnapshotStore(tmp_path / "queue.sqlite3")
    store.ingest([{"identifier": "a", "provider": {"identifier": "p"}}], {"p": True})
    first = store.claim_enrichment("worker", lease_seconds=10, now=100)
    second = store.claim_enrichment("worker", lease_seconds=10, now=111)
    assert first["lease_token"] != second["lease_token"]
    assert not store.complete_enrichment(first, saved_result(first), now=112)
    assert store.complete_enrichment(second, saved_result(second), now=112)
    store.close()


def test_reference_excerpt_preserves_provider_variable_and_coordinate_evidence():
    from pathlib import Path
    manifest = json.loads(Path("config/reference60_candidates.json").read_text())
    row = next(item for item in manifest["providers"]["cmems"] if item["dataset_id"] == "cmems_mod_med_phy-cur_anfc_4.2km-3D_PT1H-m_202611")
    excerpt = row["source_excerpt"]
    assert excerpt["variables"]["uo"]["standardName"] == "eastward_sea_water_velocity"
    assert excerpt["variables"]["uo"]["unit"] == "m s-1"
    assert excerpt["dimensions"]["elevation"]["unit"] == "m"
    assert excerpt["dimensions"]["elevation"]["values_count"] >= len(excerpt["dimensions"]["elevation"]["values"])


def test_combined_constraints_cannot_mix_variables_with_same_cf_name():
    name = Claim(value="air_temperature", status=MetadataStatus.VALID, semantic_validation={"status": "valid"})
    def variable(identifier, bounds, start, end):
        return Variable(identifier=identifier, standard_names=[name],
                        spatial=Spatial(bounding_boxes=[Claim(value=bounds, status=MetadataStatus.VALID)]),
                        temporal=Temporal(extents=[Claim(value=[start + "T00:00:00Z", end + "T00:00:00Z"], status=MetadataStatus.VALID)]))
    data = Dataset(identifier="x", provider=Provider(identifier="p"),
        extensions={"variable_inventory_complete": True},
        variables=[variable("surface", [0, 0, 5, 5], "2020-01-01", "2020-12-31"),
                   variable("upper", [20, 20, 25, 25], "2022-01-01", "2022-12-31")])
    query = Query(variable="air_temperature", bbox=(1, 1, 2, 2), temporal=("2022-03-01", "2022-03-02"))
    assert evaluate(data, query) is None
    data.extensions["variable_inventory_complete"] = False
    assert evaluate(data, query)["match"] == "unknown"


def test_structurally_valid_unrecognized_cf_name_is_not_confirmed():
    dataset = Dataset(identifier="x", provider=Provider(identifier="p"), variables=[
        Variable(identifier="temperature_id", standard_names=[Claim(value="unrecognized_name", status=MetadataStatus.VALID, semantic_validation={"status": "not_found"})])])
    result = evaluate(dataset, Query(variable="unrecognized_name"))
    assert result["match"] == "unknown"
    assert result["evidence"]["variable"]["basis"] == "unvalidated_cf_name"
    assert evaluate(dataset, Query(variable="temperature_id"))["match"] == "confirmed"


def test_conflicting_cf_name_claims_do_not_produce_confirmed_match():
    dataset = Dataset(identifier="x", provider=Provider(identifier="p"), variables=[Variable(identifier="temp", standard_names=[
        Claim(value="air_temperature", status=MetadataStatus.VALID, semantic_validation={"status": "valid"}),
        Claim(value="sea_water_temperature", status=MetadataStatus.VALID, semantic_validation={"status": "valid"}, conflict=True)])])
    assert evaluate(dataset, Query(variable="air_temperature"))["match"] == "unknown"


def test_conflicting_coverage_claims_are_never_confirmed_or_excluded():
    dataset = Dataset(identifier="x", provider=Provider(identifier="p"),
        spatial=Spatial(bounding_boxes=[Claim(value=[0, 0, 1, 1], status=MetadataStatus.VALID, conflict=True)]),
        temporal=Temporal(extents=[Claim(value=["2020-01-01", "2020-12-31"], status=MetadataStatus.VALID, conflict=True)]))
    assert evaluate(dataset, Query(bbox=(10, 10, 11, 11)))["match"] == "unknown"
    assert evaluate(dataset, Query(temporal=("2020-03-01", "2020-03-02")))["match"] == "unknown"
    assert evaluate(dataset, Query(temporal=("2025-03-01", "2025-03-02")))["match"] == "unknown"


def test_source_timestamps_without_timezones_remain_unknown():
    dataset = Dataset(identifier="x", provider=Provider(identifier="p"),
        temporal=Temporal(extents=[Claim(value=["2020-01-01T00:00:00", "2020-12-31T23:59:59"], status=MetadataStatus.VALID)]))
    assert evaluate(dataset, Query(temporal=("2020-03-01", "2020-03-02")))["match"] == "unknown"
    assert evaluate(dataset, Query(temporal=("2025-03-01", "2025-03-02")))["match"] == "unknown"


def test_degenerate_source_bbox_cannot_prove_spatial_exclusion():
    dataset = Dataset(identifier="x", provider=Provider(identifier="cds"),
        spatial=Spatial(bounding_boxes=[Claim(value=[179.75, -89.75, 179.75, 89.75], status=MetadataStatus.VALID)]))
    result = evaluate(dataset, Query(bbox=(20, 33, 25, 40)))
    assert result is not None and result["match"] == "unknown"
