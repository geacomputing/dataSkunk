import json
from types import SimpleNamespace

import pytest
import requests

from dataskunk.explorer.providers.api_base import RateLimiter
from dataskunk.explorer.providers.marine_auth import authenticate_marine
from dataskunk.explorer.providers.marine_catalogue import CONFIG_URL, MarineMetadataConnection, permitted_metadata_url


def test_marine_metadata_endpoint_allowlist_excludes_assets_and_credentials():
    assert permitted_metadata_url(CONFIG_URL)
    assert permitted_metadata_url("https://s3.waw3-1.cloudferro.com/mdl-metadata/metadata/catalog.stac.json")
    assert not permitted_metadata_url("https://s3.waw3-1.cloudferro.com/mdl-metadata/data.nc")
    assert not permitted_metadata_url("https://s3.waw3-1.cloudferro.com/mdl-native/data.json")
    assert not permitted_metadata_url("https://s3.waw3-1.cloudferro.com/mdl-metadata/../mdl-native/data.json")
    assert not permitted_metadata_url("https://s3.waw3-1.cloudferro.com/mdl-metadata/%2e%2e%2fmdl-native/data.json")
    assert not permitted_metadata_url("https://s3.waw3-1.cloudferro.com/mdl-metadata/%252e%252e%252fmdl-native/data.json")
    assert not permitted_metadata_url("https://user:secret@stac.marine.copernicus.eu/metadata/x.json")
    assert not permitted_metadata_url("https://stac.marine.copernicus.eu/metadata/x.json?token=secret")


def test_marine_transport_retries_with_pacing_and_rejects_non_json(monkeypatch):
    import dataskunk.explorer.providers.marine_catalogue as marine
    class Response:
        def __init__(self, status, mime="application/json", body=b'{}'):
            self.status_code, self.headers, self.body = status, {"Content-Type": mime}, body
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def raise_for_status(self):
            if self.status_code >= 400: raise requests.HTTPError(response=self)
        def iter_content(self, chunk_size): yield self.body
    limiter = RateLimiter(0)
    connection = MarineMetadataConnection(limiter)
    responses = iter([Response(429), Response(200, body=b'{"id":"x"}')])
    monkeypatch.setattr(connection.session, "get", lambda *a, **k: next(responses))
    monkeypatch.setattr(marine.time, "sleep", lambda seconds: None)
    assert connection.get_json_file(CONFIG_URL) == {"id": "x"}
    assert limiter.requests == 2
    monkeypatch.setattr(connection.session, "get", lambda *a, **k: Response(200, "application/octet-stream", b"scientific data"))
    with pytest.raises(ValueError): connection.get_json_file(CONFIG_URL)
    monkeypatch.setattr(connection.session, "get", lambda *a, **k: Response(302))
    with pytest.raises(ValueError): connection.get_json_file(CONFIG_URL)
    connection.close()


def test_marine_auth_uses_official_endpoints_without_returning_secrets():
    from dataskunk.explorer.providers.marine_auth import COPERNICUS_MARINE_AUTH_SYSTEM_TOKEN_ENDPOINT, COPERNICUS_MARINE_AUTH_SYSTEM_USERINFO_ENDPOINT
    secret, token = "SYNTHETIC-password", "SYNTHETIC-token"
    class Response:
        status_code = 200
        def __init__(self, body): self.body = body
        def raise_for_status(self): pass
        def json(self): return self.body
    class Session:
        def post(self, url, *, data, timeout, allow_redirects):
            assert url == COPERNICUS_MARINE_AUTH_SYSTEM_TOKEN_ENDPOINT and data["password"] == secret and not allow_redirects
            return Response({"access_token": token})
        def get(self, url, *, auth, timeout, allow_redirects):
            assert url == COPERNICUS_MARINE_AUTH_SYSTEM_USERINFO_ENDPOINT and auth.token == token and not allow_redirects
            return Response({"preferred_username": "synthetic-user"})
    result = authenticate_marine("synthetic-user", secret, Session())
    assert result == "authenticated" and secret not in result and token not in result


def test_isolated_marine_auth_cannot_leak_synthetic_credentials(tmp_path, monkeypatch, capsys, caplog):
    import logging
    import sys
    import textwrap
    from dataskunk.explorer.providers.cmems_api import MarineAuthProcess
    from dataskunk.explorer.providers.credentials import Credentials
    (tmp_path / "fake_marine_worker.py").write_text(textwrap.dedent('''
        import json, os, sys
        from dataskunk.explorer.providers.isolated_protocol import WorkerProtocol
        protocol = WorkerProtocol()
        for line in sys.stdin:
            request = json.loads(line)
            if request.get("op") == "connect":
                protocol.wait()
                protocol.wait()
                print(request["username"])
                os.write(2, request["password"].encode())
                protocol.send({"event": "result", "value": "authenticated"})
    '''))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(MarineAuthProcess, "_worker_module", "fake_marine_worker")
    username, password = "SYNTHETIC-user-canary", "SYNTHETIC-password-canary"
    limiter = RateLimiter(0)
    worker = MarineAuthProcess(Credentials(username=username, password=password), limiter)
    old = (logging.root.manager.disable, sys.stdout, sys.stderr)
    try:
        assert worker.connect() == "authenticated"
        assert username not in str(worker._process.args) and password not in str(worker._process.args)
        assert limiter.requests == 2
        logging.getLogger("unrelated").warning("visible parent log")
        assert "visible parent log" in caplog.text
        assert (logging.root.manager.disable, sys.stdout, sys.stderr) == old
        output = capsys.readouterr()
        assert username not in output.out + output.err + caplog.text
        assert password not in output.out + output.err + caplog.text
    finally:
        worker.close()


def test_marine_catalogue_parser_uses_explicit_connection_without_global_patch(monkeypatch):
    import logging
    import sys
    import dataskunk.explorer.providers.marine_catalogue as marine
    config = {"catalogues": [{"stac": "https://s3.waw3-1.cloudferro.com/mdl-metadata/metadata/catalog.stac.json", "idMapping": "https://s3.waw3-1.cloudferro.com/mdl-metadata/dataset_product_id_mapping.json", "stacRoot": "https://s3.waw3-1.cloudferro.com/mdl-metadata/metadata/"}]}
    class Connection:
        def get_json_file(self, url):
            assert url == CONFIG_URL
            return config
    seen = {}
    def fetch(**kwargs):
        seen.update(kwargs)
        return []
    monkeypatch.setattr(marine, "fetch_all_products_items", fetch)
    original_send = requests.Session.send
    before = (logging.root.manager.disable, sys.stdout, sys.stderr)
    result = marine.describe_metadata(Connection(), product_id="synthetic-product")
    assert result.products == []
    assert seen["force_product_ids"] == ["synthetic-product"] and seen["max_concurrent_requests"] == 0
    assert requests.Session.send is original_send
    assert (logging.root.manager.disable, sys.stdout, sys.stderr) == before


def test_marine_adapter_redacts_public_metadata_before_return(monkeypatch):
    from dataskunk.explorer.providers import cmems_api
    from dataskunk.explorer.providers.credentials import Credentials
    secret = "SYNTHETIC-password-value"
    dataset = "cmems_mod_med_phy-cur_anfc_4.2km-3D_PT1H-m_202611"
    base, version, part = cmems_api.get_version_and_part_from_full_dataset_id(dataset)
    payload = {"products": [{"product_id": "product", "datasets": [{"dataset_id": base, "versions": [{"label": version, "parts": [{"name": part, "services": [{"service_name": "zarr", "uri": "https://example.test/data?token=" + secret, "variables": [{"short_name": "uo", "standard_name": secret, "units": "m s-1"}]}]}]}]}]}]}
    class Connection:
        def __init__(self, limiter): pass
        def close(self): pass
    class Result:
        def model_dump(self, **kwargs): return payload
    monkeypatch.setattr(cmems_api, "MarineMetadataConnection", Connection)
    monkeypatch.setattr(cmems_api, "describe_metadata", lambda *a, **k: Result())
    adapter = cmems_api.MarineAdapter(Credentials(username="synthetic-user", password=secret), RateLimiter(0))
    adapter.authenticated = True
    claims, status = adapter.harvest(dataset, "product", "https://example.test/source")
    assert status == "ok" and secret not in json.dumps(claims)
    assert any(c["field"] == "cf_standard_names" and c["validation_status"] == "undetermined" for c in claims)
    assert any(c["field"] == "endpoints" and c["value"] == "[redacted]" and c["validation_status"] == "undetermined" for c in claims)
