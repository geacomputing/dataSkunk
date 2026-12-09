import json
from pathlib import Path

from dataskunk.explorer.audit.reference_matrix import run
from dataskunk.explorer.audit.reference_oracle import source_expectation


def test_frozen_source_reference_matrix_is_offline_reproducible(tmp_path):
    first = run(tmp_path / "first")
    second = run(tmp_path / "second")
    assert first["datasets"] == 60 and first["queries"] == 50 and first["totals"]["cases"] == 3000
    assert first["totals"].get("known_false_exclusion", 0) == 0
    assert first["totals"].get("exclusion_unverified", 0) == 0
    assert first["totals"].get("confirmed_overstated", 0) == 0
    assert first["totals"].get("confirmed_unverified", 0) == 0
    assert first["totals"]["actual_confirmed"] == 5
    # The frozen v1 oracle intentionally remains unchanged: newly derived
    # units/envelopes produce more possible results that v1 cannot verify.
    assert first["totals"]["possible_unverified"] == 132
    assert first["totals"]["expected_unknown"] > 2500
    assert first["matrix_sha256"] == second["matrix_sha256"]
    assert first["inputs"] == second["inputs"]


def test_source_oracle_requires_explicit_vertical_and_feature_evidence():
    cf = {"aliases": {}, "valid_units": {"air_temperature": "K"}}
    document = {"title": "Drifter trajectory", "properties": {"cube:variables": {"t": {"standardName": "air_temperature", "dimensions": ["z"]}},
        "cube:dimensions": {"z": {"axis": "z", "standard_name": "depth", "positive": "down", "unit": "m", "values": [0, 10, 20]}}}}
    query = {"variable": "air_temperature", "vertical": ["depth", 5, 15, "m"]}
    assert source_expectation(document, query, cf)["expectation"] == "supported_possible"
    assert source_expectation(document, {"classification": "trajectory"}, cf)["expectation"] == "unknown"
    document["properties"]["cube:dimensions"]["z"].pop("standard_name")
    assert source_expectation(document, query, cf)["expectation"] == "unknown"


def test_extended_reference_preserves_cohort_and_no_new_confirmations_or_exclusions(tmp_path):
    old = run(tmp_path / "v1")
    new = run(tmp_path / "v2", version=2)
    manifest = json.loads(Path("tests/fixtures/reference_expectations_v2.manifest.json").read_text())
    assert old["totals"]["cases"] == new["totals"]["cases"] == 3000
    assert manifest["transitions"]["unknown -> supported_possible"] == 79
    assert new["totals"].get("confirmed_unverified", 0) == 0
    assert new["totals"].get("known_false_exclusion", 0) == 0
    assert new["totals"].get("exclusion_unverified", 0) == 0
    assert new["totals"]["actual_confirmed"] == 5


def test_extended_oracle_does_not_ignore_a_conflicting_source_footprint():
    from dataskunk.explorer.audit.reference_oracle_v2 import source_expectation as extended
    doc = {'bbox': [0, -89, 360, 89], 'geometry': {'type': 'Polygon', 'coordinates': [[[0,0],[1,0],[1,1],[0,1],[0,0]]]}}
    result = extended(doc, {'bbox': [20, 33, 25, 40]}, {'aliases': {}, 'valid_units': {}})
    assert result['expectation'] == 'unknown'


def test_source_oracle_does_not_contradict_reviewed_reference_cases():
    queries = json.loads(Path("config/reference_queries_v1.json").read_text())["queries"]
    by_query = {json.dumps({key: value for key, value in query.items() if key != "id"}, sort_keys=True): query["id"] for query in queries}
    expected = {(row["provider"], row["dataset_id"], row["query_id"]): row for row in (json.loads(line) for line in Path("tests/fixtures/reference_expectations.jsonl").open())}
    reviewed = 0
    for filename in ("reference_coverage_assertions.json", "reference_multidimensional_assertions.json", "reference_unknown_assertions.json"):
        for item in json.loads(Path("config", filename).read_text())["checks"]:
            query_id = by_query.get(json.dumps(item["query"], sort_keys=True))
            if not query_id: continue
            row = expected[(item["provider"], item["dataset_id"], query_id)]
            assert row["expectation"] != "incompatible"
            if item["expected_metadata_match"] == "unknown":
                assert row["expectation"] != "supported_confirmed"
            reviewed += 1
    assert reviewed >= 40
