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
    assert first["totals"]["possible_unverified"] == 51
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
