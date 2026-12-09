import json
import base64
import os
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from dataskunk.explorer.providers import api_pilot, ecmwf_api
from dataskunk.explorer.providers.api_base import ApiCache, RateLimiter, scrub
from dataskunk.explorer.providers.cmems_api import MarineAdapter
from dataskunk.explorer.providers.credentials import Credentials, load
from dataskunk.explorer.providers.diagnostics import credential_file_status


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


def test_native_provider_credential_formats(tmp_path, monkeypatch):
    for name in ("CDSAPI_KEY", "DATA_SKUNK_CDS_KEY", "DATA_SKUNK_ADS_KEY", "DATA_SKUNK_CMEMS_USERNAME", "DATA_SKUNK_CMEMS_PASSWORD", "COPERNICUSMARINE_SERVICE_USERNAME", "COPERNICUSMARINE_SERVICE_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    source = tmp_path / ".cdsapirc"
    source.write_text("url: https://example.test/api\nkey: private-key\n")
    source.chmod(0o600)
    assert load("cds", source).key == "private-key"
    assert load("ads", source).key == "private-key"
    marine = tmp_path / ".copernicusmarine-credentials"
    marine.write_bytes(base64.b64encode(b"[credentials]\nusername=marine-user\npassword=marine-password\n"))
    marine.chmod(0o600)
    creds = load("cmems", marine)
    assert creds.username == "marine-user"
    assert creds.password == "marine-password"


def test_credential_diagnostic_never_reads_or_reports_content(tmp_path, monkeypatch):
    path = tmp_path / "private"
    path.write_text("secret-value")
    path.chmod(0o600)
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("diagnostic read secret"))
    assert credential_file_status("cds", path) == {"provider": "cds", "file": "regular", "private": True}
    assert "secret-value" not in str(credential_file_status("cds", path))


def test_credential_symlink_rejected(tmp_path, monkeypatch):
    monkeypatch.delenv("DATA_SKUNK_CDS_KEY", raising=False)
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    target = tmp_path / "real"; target.write_text('{"key":"secret"}'); target.chmod(0o600)
    link = tmp_path / "link"; link.symlink_to(target)
    with pytest.raises(ValueError): load("cds", link)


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
    assert scrub("https://[malformed-private-url", ()) == "[redacted]"
    prose = "https://example.test/guide [metadata notes] remain intact"
    assert scrub(prose, ()) == prose
    # A provider text can start with a URL and later contain an unmatched
    # bracket; parsing the entire prose as a URL raises ValueError.
    prose_with_bracket = "https://example.test metadata includes [unclosed text"
    assert scrub(prose_with_bracket, ()) == prose_with_bracket
    assert scrub("See https://example.test/data?token=hidden for details.", ()) == "See https://example.test/data for details."
    from dataskunk.explorer.providers.api_base import contains_redaction
    assert contains_redaction(scrub("See https://[invalid for details.", ()))


def test_ecmwf_adapter_isolates_sdk_output_and_meters_requests(tmp_path, monkeypatch, capsys, caplog):
    import logging
    import sys
    import textwrap
    package = tmp_path / "ecmwf" / "datastores"
    package.mkdir(parents=True)
    (package.parent / "__init__.py").write_text("")
    (package / "__init__.py").write_text(textwrap.dedent("""
        import logging
        import os
        from types import SimpleNamespace
        class Client:
            def __init__(self, **kwargs):
                self.key = kwargs["key"]
                self.session = kwargs["session"]
            def check_authentication(self):
                self.session.limiter.wait()
                print(self.key)
                os.write(2, self.key.encode())
                logging.warning(self.key)
                return {}
            def get_collection(self, name):
                self.session.limiter.wait()
                if name == "error":
                    raise RuntimeError(self.key)
                return SimpleNamespace(json={"id": name, "description": self.key, "extent": {"spatial": {"bbox": [[0, 0, 1, 1]]}}, "links": []}, form=[{"name": "variable", "details": {"groups": [{"values": ["temperature", self.key]}]}}], constraints=[{"variable": ["temperature"]}])
    """))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    secret = "SECRET-credential-12345"
    limiter = RateLimiter(0)
    adapter = ecmwf_api.ECMWFAdapter("cds", Credentials(key=secret), limiter)
    before = (logging.root.manager.disable, sys.stdout, sys.stderr)
    try:
        assert adapter.connect() == "authenticated"
        assert secret not in str(adapter._process.args)
        claims, status = adapter.harvest("example")
        assert status == "ok"
        assert {"variables", "bounding_box", "request_constraints"} <= {c["field"] for c in claims}
        assert secret not in json.dumps(claims)
        assert any(c["field"] == "variables" and c["validation_status"] == "undetermined" for c in claims)
        assert limiter.requests == 2
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            parallel = list(pool.map(adapter.harvest, ("first", "second")))
        assert all(status == "ok" for _, status in parallel)
        assert limiter.requests == 4
        other = ecmwf_api.ECMWFAdapter("ads", Credentials(key=secret), limiter)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                connect_future = pool.submit(other.connect)
                harvest_future = pool.submit(adapter.harvest, "third")
                assert connect_future.result() == "authenticated"
                assert harvest_future.result()[1] == "ok"
            assert limiter.requests == 6
        finally:
            other.close()
        logging.getLogger("unrelated").warning("visible concurrent diagnostic")
        assert "visible concurrent diagnostic" in caplog.text
        assert (logging.root.manager.disable, sys.stdout, sys.stderr) == before
        assert adapter.harvest("error") == ([], "metadata_error")
        adapter._process.kill()
        adapter._process.wait()
        assert adapter.harvest("example") == ([], "metadata_error")
        assert adapter.harvest("example") == ([], "not_authenticated")
        captured = capsys.readouterr()
        assert secret not in captured.out + captured.err + caplog.text
    finally:
        adapter.close()


def test_marine_authentication_process_is_closed(monkeypatch):
    from dataskunk.explorer.providers import cmems_api
    captured = {}
    class Worker:
        def __init__(self, credentials, limiter):
            captured["credentials"] = credentials
        def connect(self): return "authenticated"
        def close(self): captured["closed"] = True
    monkeypatch.setattr(cmems_api, "MarineAuthProcess", Worker)
    adapter = MarineAdapter(Credentials(username="synthetic-user", password="synthetic-password"), RateLimiter(0))
    assert adapter.connect() == "authenticated"
    assert captured["closed"] is True
    assert captured["credentials"].username == "synthetic-user"


def test_missing_form_or_constraints_preserve_collection_metadata(monkeypatch):
    import requests
    response = requests.Response(); response.status_code = 404
    class Collection:
        json = {"id": "example", "extent": {"spatial": {"bbox": [[0, 0, 1, 1]]}}, "links": []}
        @property
        def form(self): raise requests.HTTPError(response=response)
        @property
        def constraints(self): raise requests.HTTPError(response=response)
    class Client:
        def get_collection(self, name): return Collection()
    adapter = ecmwf_api._LocalECMWFAdapter("cds", Credentials(key="secret"), RateLimiter(0))
    adapter._client = Client()
    claims, status = adapter.harvest("example")
    assert status == "ok_partial"
    assert any(claim["field"] == "bounding_box" for claim in claims)
    assert not any(claim["field"] == "request_constraints" for claim in claims)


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


def test_encoded_synthetic_credentials_do_not_enter_cache(tmp_path):
    from urllib.parse import quote
    from dataskunk.explorer.providers.api_base import secret_variants
    username, password = "synthetic+user", "synthetic/p@ssword!"
    combined = base64.b64encode(f"{username}:{password}".encode()).decode()
    encoded = base64.b64encode(password.encode()).decode()
    claims = [{"field": "description", "value": value} for value in (username, password, combined, encoded, quote(password, safe=""))]
    cache = ApiCache(tmp_path / "cache", secrets=(username, password))
    cache.put("cmems", "synthetic", claims, (username, password))
    restored = cache.get("cmems", "synthetic")
    assert all(claim["value"] == "[redacted]" for claim in restored["claims"])
    payload = b"".join(path.read_bytes() for path in (tmp_path / "cache").rglob("*") if path.is_file())
    for value in secret_variants((username, password)):
        assert value.encode() not in payload


def test_cached_marine_parser_does_not_change_process_logging(monkeypatch):
    import logging
    import sys
    import pystac
    from copernicusmarine.catalogue_parser.models import CopernicusMarinePart
    from dataskunk.explorer.providers import cmems_api
    old_level, old_stdout, old_stderr = logging.root.manager.disable, sys.stdout, sys.stderr
    monkeypatch.setattr(cmems_api, "get_version_and_part_from_full_dataset_id", lambda value: ("base", "version", "part"))
    monkeypatch.setattr(pystac.Item, "from_dict", lambda document: object())
    def parse(*args):
        assert logging.root.manager.disable == old_level
        assert sys.stdout is old_stdout and sys.stderr is old_stderr
        return None
    monkeypatch.setattr(CopernicusMarinePart, "from_metadata_item", parse)
    assert cmems_api.parse_cached_item({"id": "synthetic"}, "https://example.test/metadata") == ([], "toolbox_no_active_services")


def test_worker_modules_are_safe_to_import_into_host_process():
    import importlib
    import logging
    import sys
    before = (logging.root.manager.disable, sys.stdout, sys.stderr)
    importlib.import_module("dataskunk.explorer.providers.isolated_ecmwf_worker")
    importlib.import_module("dataskunk.explorer.providers.isolated_marine_worker")
    assert (logging.root.manager.disable, sys.stdout, sys.stderr) == before
