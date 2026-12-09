import json

import pytest

from dataskunk.core.models.metadata import Availability, Axis, Claim, Dataset, MetadataStatus, Provider, Spatial, Temporal, Variable
from dataskunk.explorer.discovery.query import Query, evaluate
from dataskunk.explorer.normalization.classification import classify
from dataskunk.explorer.normalization.science import compare_values, resolution, unit_equivalence, vertical_kind
from dataskunk.explorer.sync.store import SnapshotStore


def test_cf_dsg_classification_uses_metadata_not_title():
    assert classify({"title": "Drifter trajectory"}) == []
    result = classify({"properties": {"featureType": "trajectoryProfile"}})
    assert {x["label"] for x in result} == {"trajectory", "vertical_profile"}
    assert all(x["certainty"] == "confirmed" for x in result)
    assert any(x["label"] == "unstructured_mesh" for x in classify({"properties": {"cf_role": "mesh_topology"}}))


def test_udunits_normalization_and_semantic_conflict():
    assert unit_equivalence("degree_Celsius", "K")["status"] == "equivalent"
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
    dataset = Dataset(identifier="x", provider=Provider(identifier="test"), variables=[Variable(identifier="t", standard_names=[Claim(value="new_name", status=MetadataStatus.VALID)])], spatial=Spatial(bounding_boxes=[Claim(value=[0, 0, 10, 10], status=MetadataStatus.VALID), Claim(value=[0, 0, 999, 1], status=MetadataStatus.VALID)]))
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
        return Claim(value=[start, end], status=MetadataStatus.VALID)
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
