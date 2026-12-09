"""Portable source-fixture checks; these are not reviewed query ground truth."""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from dataskunk.explorer.normalization.common import normalize


def test_all_reference_documents_normalize_offline_with_fixture_provenance():
    fixture = Path("tests/fixtures/reference60_stac.jsonl")
    manifest = json.loads(Path("config/reference60_candidates.json").read_text())
    expected = {(p, item["dataset_id"]): item for p, rows in manifest["providers"].items() for item in rows}
    seen = set()
    for line in fixture.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        key = item["provider"], item["dataset_id"]
        assert key not in seen and key in expected
        seen.add(key)
        payload = json.dumps(item["document"], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        checksum = hashlib.sha256(payload).hexdigest()
        assert checksum == item["fixture_sha256"] == expected[key]["fixture_sha256"]
        assert item["source_sha256"] == expected[key]["source_sha256"]
        parts = urlsplit(item["source_url"])
        assert parts.scheme == "https" and not (parts.username or parts.password or parts.query or parts.fragment)
        assert item["document"]["id"] == item["dataset_id"]
        entry = {"provider": item["provider"], "identifier": item["dataset_id"], "source_url": item["source_url"], "baseline": {}, "candidates": []}
        model = normalize(entry, item["document"], {item["source_url"]: {"sha256": checksum}})
        assert model.identifier == item["dataset_id"] and model.provider.identifier == item["provider"]
        for variable in model.variables:
            assert all(p.checksum == checksum for p in variable.identifier_provenance)
    assert seen == set(expected) and len(seen) == 60


def test_fixture_sanitizer_removes_synthetic_secrets():
    from scripts.build_reference_candidates import sanitize
    source = {"authorization": "SYNTHETIC-secret", "nested": [{"token": "SYNTHETIC-secret"}, "https://synthetic-user:SYNTHETIC-secret@example.test/data?token=SYNTHETIC-secret#private"]}
    cleaned = json.dumps(sanitize(source))
    assert "SYNTHETIC-secret" not in cleaned and "synthetic-user" not in cleaned
    assert "https://example.test/data" in cleaned


def test_manually_reviewed_source_variable_assertions():
    from dataskunk.explorer.discovery.query import Query, evaluate
    from dataskunk.explorer.sync.discovery import normalize_discovered
    assertions = json.loads(Path("config/reference_variable_assertions.json").read_text())
    fixtures = {item["dataset_id"]: item for item in (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())}
    models = {}
    assert assertions["status"] == "partial_source_review" and len(assertions["checks"]) == 20
    for assertion in assertions["checks"]:
        item = fixtures[assertion["dataset_id"]]
        assert item["source_sha256"] == assertion["source_sha256"]
        source = item["document"]["properties"]["cube:variables"][assertion["variable_id"]]
        assert source["standardName"] == assertion["published_standard_name"]
        if item["dataset_id"] not in models:
            from dataskunk.core.models.metadata import Dataset
            row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], item["document"], inventory_path=Path("fixture"), inventory_hash="fixture", inventory_timestamp="2026-12-09T12:00:00Z")
            models[item["dataset_id"]] = Dataset.model_validate(row)
        model = models[item["dataset_id"]]
        assert evaluate(model, Query(variable=assertion["variable_id"]))["match"] == assertion["expected_identifier_match"]
        assert evaluate(model, Query(variable=assertion["published_standard_name"]))["match"] == assertion["expected_unvalidated_standard_name_match"]


def test_manually_reviewed_provider_coverage_assertions():
    from dataskunk.core.models.metadata import Dataset
    from dataskunk.explorer.discovery.query import Query, evaluate
    from dataskunk.explorer.sync.discovery import normalize_discovered
    assertions = json.loads(Path("config/reference_coverage_assertions.json").read_text())
    fixtures = {item["dataset_id"]: item for item in (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())}
    assert assertions["status"] == "partial_source_review" and len(assertions["checks"]) == 20
    for assertion in assertions["checks"]:
        item = fixtures[assertion["dataset_id"]]
        assert item["source_sha256"] == assertion["source_sha256"]
        extent = item["document"]["extent"]
        assert extent["spatial"]["bbox"][0] == assertion["published_bbox"]
        assert extent["temporal"]["interval"][0] == assertion["published_interval"]
        row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], item["document"], inventory_path=Path("fixture"), inventory_hash="fixture", inventory_timestamp="2026-12-09T12:00:00Z")
        result = evaluate(Dataset.model_validate(row), Query(**assertion["query"]))
        assert result is not None
        assert result["match"] == assertion["expected_metadata_match"]
