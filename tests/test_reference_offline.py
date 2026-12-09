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
