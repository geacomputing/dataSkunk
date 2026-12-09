import json
import os
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from dataskunk.explorer.providers import api_pilot, ecmwf_api
from dataskunk.explorer.providers.api_base import ApiCache, RateLimiter, scrub
from dataskunk.explorer.providers.cmems_api import MarineAdapter
from dataskunk.explorer.providers.credentials import Credentials, load


def test_credentials_private_file_and_redacted_repr(tmp_path, monkeypatch):
    monkeypatch.delenv("DATA_SKUNK_CDS_KEY", raising=False)
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    path = tmp_path / "credential.json"
    secret = "key-should-never-be-exposed"
    path.write_text(json.dumps({"key": secret}))
    path.chmod(0o644)
    with pytest.raises(ValueError, match="private") as error:
        load("cds", path)
    assert secret not in str(error.value)
    path.chmod(0o600)
    creds = load("cds", path)
    assert secret not in repr(creds)
    assert creds.key == secret


def test_cache_redacts_secrets_and_is_account_scoped(tmp_path):
    secret = "SECRET-credential-12345"
    value = [{"field": "title", "value": f"message {secret}", "password": secret, "url": "https://example.test/data?token=hidden"}]
    cache = ApiCache(tmp_path / "cache", secrets=(secret,))
    cache.put("cds", "dataset", value, (secret,))
    stored = cache.get("cds", "dataset")
    assert stored["claims"][0]["value"] == "[redacted]"
    assert stored["claims"][0]["url"] == "https://example.test/data"
    assert "password" not in stored["claims"][0]
    for path in (tmp_path / "cache").rglob("*"):
        if path.is_file(): assert secret.encode() not in path.read_bytes()
    assert ApiCache(tmp_path / "cache", secrets=("different-secret",)).get("cds", "dataset") is None
    assert scrub({secret: "value"}, (secret,)) == {}


def test_ecmwf_adapter_uses_metadata_methods_only_and_suppresses_secrets(monkeypatch, capsys):
    secret = "SECRET-credential-12345"
    class Client:
        def __init__(self, **kwargs): pass
        def check_authentication(self): print(secret); return {}
        def get_collection(self, name):
            return SimpleNamespace(json={"id": name, "extent": {"spatial": {"bbox": [[0, 0, 1, 1]]}}, "links": []}, form=[{"name": "variable", "details": {"groups": [{"values": ["temperature"]}]}}], constraints=[{"variable": ["temperature"]}])
    monkeypatch.setattr(ecmwf_api, "Client", Client)
    adapter = ecmwf_api.ECMWFAdapter("cds", Credentials(key=secret), RateLimiter(0))
    assert adapter.connect() == "authenticated"
    claims, status = adapter.harvest("example")
    assert status == "ok"
    assert {"variables", "bounding_box", "request_constraints"} <= {c["field"] for c in claims}
    assert secret not in capsys.readouterr().out
    def fail(): raise RuntimeError(secret)
    adapter._client.check_authentication = fail
    monkeypatch.setattr(ecmwf_api, "Client", lambda **kw: adapter._client)
    assert adapter.connect() == "connection_error"
    assert secret not in capsys.readouterr().err


def test_marine_uses_official_credential_check_without_writing(monkeypatch):
    captured = {}
    def login(**kwargs): captured.update(kwargs); return True
    monkeypatch.setattr("dataskunk.explorer.providers.cmems_api.copernicusmarine.login", login)
    adapter = MarineAdapter(Credentials(username="user", password="password"), RateLimiter(0))
    assert adapter.connect() == "authenticated"
    assert captured["check_credentials_valid"] is True


def test_pilot_marks_missing_credentials_unassessed(tmp_path, monkeypatch):
    monkeypatch.setattr(api_pilot, "load", lambda *a, **k: None)
    selection = {"cds": ["id1"], "ads": ["id2"], "cmems": ["id3"]}
    manifest = tmp_path / "manifest.json"; manifest.write_text(json.dumps({"datasets": selection}))
    data = {"datasets": [{"provider": p, "identifier": ids[0], "baseline": {}} for p, ids in selection.items()]}
    enrichment = tmp_path / "enrichment.json"; enrichment.write_text(json.dumps(data))
    csv = tmp_path / "fields.csv"
    pd.DataFrame([{"provider": p, "dataset_id": ids[0], "field": "variables", "priority": "essential", "comparable": True, "before_present": False, "after_present": True} for p, ids in selection.items()]).to_csv(csv, index=False)
    result = api_pilot.run(manifest, enrichment, csv, tmp_path / "out", tmp_path / "cache")
    assert all(v["authentication"] == "credentials_unavailable" for v in result["provider_status"].values())
    assert all(v["api_enrichment_percent"] is None for v in result["summaries"].values())
    assert pd.read_csv(tmp_path / "out/three_stage_comparison.csv").api_enrichment_present.isna().all()


def test_authenticated_harvest_then_incremental_cache(tmp_path, monkeypatch):
    secret = "an-api-key-never-to-be-written"
    calls = []
    class Adapter:
        def __init__(self, credentials, limiter, client): pass
        def connect(self): return "authenticated"
        def harvest(self, dataset):
            calls.append(dataset)
            return [{"field": "variables", "value": ["temperature"], "unexpected": secret, "scope": "dataset", "source_endpoint": "https://example.test/metadata?token=hidden", "validation_status": "explicit_valid", "value_origin": "explicit", "extraction_method": "client"}], "ok"
    monkeypatch.setattr(api_pilot, "CDSAdapter", Adapter)
    monkeypatch.setattr(api_pilot, "load", lambda *a, **k: Credentials(key=secret))
    manifest = tmp_path / "manifest.json"; manifest.write_text(json.dumps({"datasets": {"cds": ["dataset"]}}))
    enrichment = tmp_path / "enrichment.json"; enrichment.write_text(json.dumps({"datasets": [{"provider": "cds", "identifier": "dataset", "baseline": {}, "source_url": "https://example.test/item"}]}))
    fields = tmp_path / "fields.csv"; pd.DataFrame([{"provider": "cds", "dataset_id": "dataset", "field": "variables", "priority": "essential", "comparable": True, "before_present": False, "after_present": False}]).to_csv(fields, index=False)
    for iteration in range(2):
        result = api_pilot.run(manifest, enrichment, fields, tmp_path / "reports", tmp_path / "cache")
        assert result["summaries"]["cds"]["api_enrichment_percent"] == 100
        assert result["datasets"][0]["cache_hit"] == bool(iteration)
    assert calls == ["dataset"]
    for root in (tmp_path / "reports", tmp_path / "cache"):
        for path in root.rglob("*"):
            if path.is_file(): assert secret.encode() not in path.read_bytes()
