"""Metadata-only adapters for CDS and ADS official clients."""
from __future__ import annotations

import requests
import cdsapi
from ecmwf.datastores import Client

from dataskunk.explorer.enrichment.base import candidate
from dataskunk.explorer.providers.extraction import extract

URLS = {"cds": "https://cds.climate.copernicus.eu/api", "ads": "https://ads.atmosphere.copernicus.eu/api"}


class MeteredSession(requests.Session):
    def __init__(self, limiter):
        super().__init__(); self.limiter = limiter

    def send(self, request, **kwargs):
        if kwargs.get("verify") is False:
            raise ValueError("TLS verification is required")
        self.limiter.wait()
        return super().send(request, **kwargs)


class _LocalECMWFAdapter:
    def __init__(self, provider, credentials, limiter, client_kind="datastores"):
        if provider not in URLS or client_kind not in {"datastores", "cdsapi"}: raise ValueError("Unsupported provider client")
        self.provider, self.credentials, self.limiter, self.client_kind = provider, credentials, limiter, client_kind
        self._client = None

    def connect(self):
        if not self.credentials: return "credentials_unavailable"
        for attempt in range(3):
            try:
                session = MeteredSession(self.limiter)
                if self.client_kind == "cdsapi":
                    wrapper = cdsapi.Client(url=URLS[self.provider], key=self.credentials.key, quiet=True, debug=False, timeout=30, progress=False, retry_max=1, session=session)
                    self._client = getattr(wrapper, "client", None)
                    if self._client is None: return "unsupported_legacy_client"
                else:
                    self._client = Client(url=URLS[self.provider], key=self.credentials.key, timeout=30, progress=False, maximum_tries=1, session=session, log_callback=lambda *a, **k: None)
                self._client.check_authentication()
                return "authenticated"
            except Exception as error:
                self._client = None
                code = getattr(getattr(error, "response", None), "status_code", None)
                if code in {401, 403}: return "authentication_failed"
                if code is not None and code not in {408, 429, 500, 502, 503, 504}: return "connection_error"
                if attempt < 2: __import__("time").sleep(0.5 * (2 ** attempt))
        return "connection_error"

    def harvest(self, dataset):
        if self._client is None: return [], "not_authenticated"
        for attempt in range(3):
            try:
                collection = self._client.get_collection(dataset)
                document = collection.json
                partial = False
                try: form = collection.form
                except requests.HTTPError as error:
                    if getattr(error.response, "status_code", None) != 404: raise
                    form = None; partial = True
                try: constraints = collection.constraints
                except requests.HTTPError as error:
                    if getattr(error.response, "status_code", None) != 404: raise
                    constraints = None; partial = True
                if not isinstance(document, dict) or document.get("id") != dataset: return [], "identity_mismatch"
                source = f"{URLS[self.provider]}/catalogue/v1/collections/{dataset}"
                extracted = extract(self.provider, document, form)
                result = []
                for field, values in extracted.items():
                    for path, value in values:
                        if field in {"variables", "variable_descriptions", "variable_units", "cf_standard_names", "bounding_box", "spatial_resolution", "crs", "grid_type", "temporal_extent", "temporal_start", "temporal_end", "temporal_resolution", "vertical_dimensions", "vertical_coordinates", "vertical_units", "vertical_resolution", "access_methods", "formats"}:
                            endpoint = source + "/form.json" if path.startswith("form[") else source
                            result.append(candidate(field, value, endpoint, "ecmwf client: " + path))
                for index, widget in enumerate(form if isinstance(form, list) else []):
                    if not isinstance(widget, dict): continue
                    details = widget.get("details") or {}
                    name = widget.get("name")
                    if name in {"variable", "variables"}:
                        values = list(dict.fromkeys(value for group in (details.get("groups") or []) if isinstance(group, dict) for value in (group.get("values") or []) if isinstance(value, str)))
                        if values: result.append(candidate("variables", values, source + "/form.json", f"ecmwf client: form[{index}].details.groups[].values"))
                    if name in {"pressure_level", "model_level", "depth", "level"} and details.get("values"):
                        result.append(candidate("vertical_coordinates", {name: details["values"]}, source + "/form.json", f"ecmwf client: form[{index}].details.values", scope="request_options"))
                if isinstance(constraints, (dict, list)) and constraints:
                    result.append(candidate("request_constraints", constraints, source + "/constraints.json", "ecmwf client: collection.constraints"))
                return result, "ok_partial" if partial else "ok"
            except Exception as error:
                code = getattr(getattr(error, "response", None), "status_code", None)
                if code in {401, 403}: return [], "authentication_failed"
                if code is not None and code not in {408, 429, 500, 502, 503, 504}: return [], "metadata_unavailable"
                if attempt < 2:
                    retry_after = getattr(getattr(error, "response", None), "headers", {}).get("Retry-After", "")
                    delay = min(float(retry_after), 30.0) if str(retry_after).isdigit() else 0.5 * (2 ** attempt)
                    __import__("time").sleep(delay)
        return [], "metadata_error"

    def apply_constraints(self, dataset, selection):
        """Evaluate a caller-supplied selection without submitting a data request."""
        if self._client is None: return None, "not_authenticated"
        if not isinstance(selection, dict): return None, "invalid_selection"
        try:
            result = self._client.apply_constraints(dataset, selection)
            from dataskunk.explorer.providers.api_base import scrub, secret_variants
            return scrub(result, secret_variants((self.credentials.key,))), "ok"
        except Exception as error:
            code = getattr(getattr(error, "response", None), "status_code", None)
            return None, "authentication_failed" if code in {401, 403} else "constraints_unavailable"


class ECMWFAdapter:
    """Run the official client in a dedicated process with metered requests."""

    _worker_module = "dataskunk.explorer.providers.isolated_ecmwf_worker"

    def __init__(self, provider, credentials, limiter, client_kind="datastores"):
        if provider not in URLS or client_kind not in {"datastores", "cdsapi"}:
            raise ValueError("Unsupported provider client")
        import threading
        self.provider, self.credentials, self.limiter, self.client_kind = provider, credentials, limiter, client_kind
        self._process = None
        self._buffer = b""
        self._lock = threading.RLock()
        self._authenticated = False

    def _start(self):
        import os
        import subprocess
        import sys
        from pathlib import Path
        env = os.environ.copy()
        for name in tuple(env):
            upper = name.upper()
            if (upper.startswith("DATA_SKUNK_") and any(word in upper for word in ("KEY", "PASSWORD", "USERNAME", "CREDENTIAL"))) or upper in {"CDSAPI_KEY", "COPERNICUSMARINE_SERVICE_USERNAME", "COPERNICUSMARINE_SERVICE_PASSWORD"}:
                env.pop(name, None)
        root = str(Path(__file__).resolve().parents[3])
        env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        self._process = subprocess.Popen([sys.executable, "-m", self._worker_module],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, bufsize=0)
        os.set_blocking(self._process.stdin.fileno(), False)
        self._buffer = b""

    def _write(self, message, deadline):
        import json
        import os
        import select
        import time
        data = (json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        if len(data) > 10_000_000: raise ValueError("Metadata worker request too large")
        view = memoryview(data)
        while view:
            timeout = deadline - time.monotonic()
            if timeout <= 0 or not select.select([], [self._process.stdin], [], timeout)[1]:
                raise TimeoutError("Metadata worker input timed out")
            try: written = os.write(self._process.stdin.fileno(), view)
            except BlockingIOError: continue
            if written <= 0: raise OSError("Metadata worker input closed")
            view = view[written:]

    def _read(self, deadline):
        import json
        import os
        import select
        import time
        while b"\n" not in self._buffer:
            timeout = deadline - time.monotonic()
            if timeout <= 0 or not select.select([self._process.stdout], [], [], timeout)[0]:
                raise TimeoutError("Metadata worker timed out")
            data = os.read(self._process.stdout.fileno(), 65536)
            if not data: raise RuntimeError("Metadata worker stopped")
            self._buffer += data
            if len(self._buffer) > 50_000_000: raise ValueError("Metadata worker response too large")
        line, self._buffer = self._buffer.split(b"\n", 1)
        return json.loads(line)

    def _call(self, command):
        import time
        from dataskunk.explorer.providers.api_base import scrub, secret_variants
        with self._lock:
            try:
                deadline = time.monotonic() + 180
                self._write(command, deadline)
                while True:
                    response = self._read(deadline)
                    if response.get("event") == "rate":
                        self.limiter.wait()
                        self._write({"grant": True}, deadline)
                    elif response.get("event") == "result":
                        return scrub(response.get("value"), secret_variants((self.credentials.key, self.credentials.username, self.credentials.password)))
                    else:
                        break
            except (OSError, ValueError, TypeError, KeyError, AttributeError, TimeoutError, RuntimeError):
                pass
            self._authenticated = False
            self._stop()
            return None

    def _stop(self):
        process, self._process = self._process, None
        if process:
            try:
                if process.stdin: process.stdin.close()
            except OSError:
                pass
            try:
                if process.poll() is None:
                    process.terminate()
                    try: process.wait(timeout=2)
                    except Exception: process.kill(); process.wait()
            except OSError:
                pass
            try:
                if process.stdout: process.stdout.close()
            except OSError:
                pass

    def close(self):
        with self._lock:
            self._authenticated = False
            self._stop()

    def __del__(self):
        try: self.close()
        except Exception: pass

    def connect(self):
        if not self.credentials: return "credentials_unavailable"
        with self._lock:
            self.close()
            try: self._start()
            except OSError:
                self.close()
                return "connection_error"
            status = self._call({"op": "connect", "provider": self.provider, "client_kind": self.client_kind, "key": self.credentials.key})
            self._authenticated = status == "authenticated"
            if not self._authenticated: self.close()
            return status or "connection_error"

    def harvest(self, dataset):
        with self._lock:
            if not self._authenticated: return [], "not_authenticated"
            result = self._call({"op": "harvest", "dataset": dataset})
            return (result[0], result[1]) if isinstance(result, list) and len(result) == 2 else ([], "metadata_error")

    def apply_constraints(self, dataset, selection):
        with self._lock:
            if not self._authenticated: return None, "not_authenticated"
            if not isinstance(selection, dict): return None, "invalid_selection"
            result = self._call({"op": "constraints", "dataset": dataset, "selection": selection})
            return (result[0], result[1]) if isinstance(result, list) and len(result) == 2 else (None, "constraints_unavailable")
