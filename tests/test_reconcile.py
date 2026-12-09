import json
from pathlib import Path

from dataskunk.core.models.metadata import Claim, Dataset, MetadataStatus, Provenance, Provider, Variable
from dataskunk.explorer.sync.reconcile import export_view, reconcile
from dataskunk.explorer.sync.store import SnapshotStore


def claim(value, *, scope="variable:t", source="https://example.test/one"):
    return Claim(value=value, status=MetadataStatus.VALID, provenance=Provenance(source=source, scope=scope))


def datasets():
    previous = Dataset(identifier="dataset", provider=Provider(identifier="cds"),
        claims={"identifier": [Claim(value="dataset", status=MetadataStatus.VALID, provenance=Provenance(source="https://example.test/stac", checksum="source-hash"))]},
        variables=[Variable(identifier="t", units=[claim("K")], standard_names=[claim("air_temperature")], descriptions=[claim("original description")], extensions={"provider_attribute": "original"})],
        extensions={"provider_metadata": {"old": True}})
    candidate = Dataset(identifier="dataset", provider=Provider(identifier="cds"),
        variables=[Variable(identifier="t", units=[claim("degrees C", source="https://example.test/two")], standard_names=[claim("sea_water_temperature", source="https://example.test/two")], extensions={"provider_attribute": "candidate"}), Variable(identifier="u")],
        extensions={"provider_metadata": {"new": True}})
    return previous, candidate


def test_reconcile_preserves_evidence_and_flags_only_unresolved_differences():
    previous, candidate = datasets()
    result = reconcile(previous, candidate, result_hash="hash")
    variable = next(v for v in result.variables if v.identifier == "t")
    assert {unit.value for unit in variable.units} == {"K", "degrees C"}
    assert not any(unit.conflict for unit in variable.units)
    assert {name.value for name in variable.standard_names} == {"air_temperature", "sea_water_temperature"}
    assert all(name.conflict for name in variable.standard_names)
    assert variable.descriptions[0].value == "original description"
    assert any(v.identifier == "u" for v in result.variables)
    assert result.extensions["provider_metadata"] == {"old": True}
    assert result.extensions["incremental_candidate_extensions"][0]["dataset"]["provider_metadata"] == {"new": True}
    assert result.extensions["incremental_conflicts"]
    assert previous.variables[0].standard_names[0].conflict is False


def test_export_applies_only_matching_results_and_is_deterministic(tmp_path):
    previous, candidate = datasets()
    store_path, output = tmp_path / "state.sqlite3", tmp_path / "view.jsonl"
    store = SnapshotStore(store_path)
    store.ingest([previous.model_dump(mode="json")], {"cds": True})
    task = store.claim_enrichment("worker", now=100)
    result = {"provider": "cds", "dataset_id": "dataset", "status": "ok", "normalized": candidate.model_dump(mode="json")}
    assert store.complete_enrichment(task, result, now=101)
    store.close()
    first = export_view(store_path, output)
    second = export_view(store_path, output)
    assert first["applied"] == 1 and first["stale"] == 0 and first["output_sha256"] == second["output_sha256"]
    exported = Dataset.model_validate_json(output.read_text())
    assert any(v.identifier == "u" for v in exported.variables)
    assert exported.extensions["incremental_reconciliation"][0]["result_sha256"]
    # A model-only change after enrichment is not silently overwritten.
    previous.classifications = [{"label": "regular_grid", "certainty": "possible"}]
    store = SnapshotStore(store_path)
    store.ingest([previous.model_dump(mode="json")], {"cds": True})
    assert store.pending_enrichment()[0]["state"] == "pending"
    store.close()
    stale = export_view(store_path, output)
    assert stale["applied"] == 0
    assert Dataset.model_validate_json(output.read_text()).classifications == previous.classifications


def test_reconcile_recognizes_equivalent_extent_and_crs_representations():
    def datum(value): return Claim(value=value, status=MetadataStatus.VALID, provenance=Provenance(scope="dataset"))
    previous = Dataset(identifier="x", provider=Provider(identifier="cds"), claims={
        "bounding_box": [datum([0, 0, 10, 10])],
        "temporal_extent": [datum(["2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z"])],
        "crs": [datum("EPSG:4326")]})
    candidate = Dataset(identifier="x", provider=Provider(identifier="cds"), claims={
        "bounding_box": [datum([[0.0, 0.0, 10.0, 10.0]])],
        "temporal_extent": [datum([["2020-01-01T00:00:00+00:00", "2021-01-01T00:00:00+00:00"]])],
        "crs": [datum(4326)]})
    result = reconcile(previous, candidate, result_hash="hash")
    assert not result.extensions.get("incremental_conflicts")
    assert all(not claim.conflict for claims in result.claims.values() for claim in claims)


def test_conflicting_availability_is_preserved_as_unknown():
    from dataskunk.core.models.metadata import Availability
    previous, candidate = datasets()
    previous.availability = Availability.VERIFIED_AVAILABLE
    candidate.availability = Availability.CONFIRMED_UNAVAILABLE
    previous.variables[0].availability = Availability.VERIFIED_AVAILABLE
    candidate.variables[0].availability = Availability.CONFIRMED_UNAVAILABLE
    result = reconcile(previous, candidate, result_hash="hash")
    assert result.availability == Availability.UNKNOWN
    assert result.variables[0].availability == Availability.UNKNOWN
    assert result.extensions["incremental_candidate_statuses"][0]["values"]["availability"] == "confirmed_unavailable"
    assert result.variables[0].extensions["incremental_candidate_availability"][0]["value"] == "confirmed_unavailable"
    assert any(item["field"] == "availability" for item in result.extensions["incremental_conflicts"])


def test_timestamp_only_refresh_does_not_invalidate_enriched_result(tmp_path):
    from datetime import datetime, timezone
    previous, candidate = datasets()
    previous.claims["identifier"][0].provenance.retrieved_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    store_path, output = tmp_path / "state.sqlite3", tmp_path / "view.jsonl"
    store = SnapshotStore(store_path)
    store.ingest([previous.model_dump(mode="json")], {"cds": True})
    task = store.claim_enrichment("worker", now=100)
    result = {"provider": "cds", "dataset_id": "dataset", "status": "ok", "normalized": candidate.model_dump(mode="json")}
    assert store.complete_enrichment(task, result, now=101)
    previous.claims["identifier"][0].provenance.retrieved_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    _, changes, created = store.ingest([previous.model_dump(mode="json")], {"cds": True})
    assert created and not changes and store.pending_enrichment() == []
    store.close()
    assert export_view(store_path, output)["applied"] == 1
