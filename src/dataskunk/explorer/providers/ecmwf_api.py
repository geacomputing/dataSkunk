"""Metadata-only adapters for CDS and ADS official clients."""
from __future__ import annotations

import requests
import cdsapi
from ecmwf.datastores import Client

from dataskunk.explorer.enrichment.base import candidate
from dataskunk.explorer.providers.api_base import quiet_client
from dataskunk.explorer.providers.extraction import extract

URLS = {"cds": "https://cds.climate.copernicus.eu/api", "ads": "https://ads.atmosphere.copernicus.eu/api"}


class MeteredSession(requests.Session):
    def __init__(self, limiter):
        super().__init__(); self.limiter = limiter

    def send(self, request, **kwargs):
        self.limiter.wait()
        return super().send(request, **kwargs)


class ECMWFAdapter:
    def __init__(self, provider, credentials, limiter, client_kind="datastores"):
        if provider not in URLS or client_kind not in {"datastores", "cdsapi"}: raise ValueError("Unsupported provider client")
        self.provider, self.credentials, self.limiter, self.client_kind = provider, credentials, limiter, client_kind
        self._client = None

    def connect(self):
        if not self.credentials: return "credentials_unavailable"
        for attempt in range(3):
            try:
                with quiet_client():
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
                with quiet_client():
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
            with quiet_client():
                result = self._client.apply_constraints(dataset, selection)
            from dataskunk.explorer.providers.api_base import scrub, secret_variants
            return scrub(result, secret_variants((self.credentials.key,))), "ok"
        except Exception as error:
            code = getattr(getattr(error, "response", None), "status_code", None)
            return None, "authentication_failed" if code in {401, 403} else "constraints_unavailable"
