"""Copernicus Marine credential check and public describe metadata."""
from __future__ import annotations

from unittest.mock import patch
import requests
import copernicusmarine
from copernicusmarine.catalogue_parser.models import get_version_and_part_from_full_dataset_id
from urllib3.util.retry import Retry

from dataskunk.explorer.enrichment.base import candidate
from dataskunk.explorer.providers.api_base import quiet_client


def extract_part(section, source_url, method="copernicusmarine.describe: service"):
    claims = []
    for service in section.get("services", []):
        for key, field in (("service_name", "access_methods"), ("service_format", "formats"), ("uri", "endpoints")):
            if service.get(key): claims.append(candidate(field, service[key], source_url, method + "." + key))
        for variable in service.get("variables", []):
            name = variable.get("short_name")
            if not name: continue
            scope = f"variable:{name}"
            for key, field in (("short_name", "variables"), ("standard_name", "cf_standard_names"), ("units", "variable_units"), ("bbox", "bounding_box")):
                if variable.get(key) is not None: claims.append(candidate(field, variable[key], source_url, method + ".variables." + key, scope=scope))
            for coord in variable.get("coordinates", []):
                axis = str(coord.get("axis") or "").lower()
                if axis in {"z", "depth", "elevation"}:
                    for key, field in (("coordinate_id", "vertical_dimensions"), ("coordinate_unit", "vertical_units"), ("values", "vertical_coordinates"), ("step", "vertical_resolution")):
                        if coord.get(key) is not None: claims.append(candidate(field, coord[key], source_url, method + ".coordinates." + key, scope=scope))
                elif axis in {"x", "y", "latitude", "longitude"} and coord.get("step") is not None:
                    claims.append(candidate("spatial_resolution", coord["step"], source_url, method + ".coordinates.step", scope=scope))
                elif axis in {"t", "time"} and coord.get("step") is not None:
                    claims.append(candidate("temporal_resolution", coord["step"], source_url, method + ".coordinates.step", scope=scope))
    return claims


def parse_cached_item(document, source_url):
    """Use the official Toolbox's item parser without making network requests."""
    import pystac
    from copernicusmarine.catalogue_parser.models import CopernicusMarinePart
    try:
        _, _, part = get_version_and_part_from_full_dataset_id(document["id"])
        # This is public cached STAC metadata with no credentials. Parsing it
        # must not disable logging or redirect output for unrelated threads.
        parsed = CopernicusMarinePart.from_metadata_item(pystac.Item.from_dict(document), part, source_url)
        if parsed is None: return [], "toolbox_no_active_services"
        return extract_part(parsed.model_dump(mode="json"), source_url, "copernicusmarine cached STAC parser: service"), "cached_stac_parsed"
    except Exception:
        return [], "toolbox_parse_error"


class MarineAdapter:
    def __init__(self, credentials, limiter):
        self.credentials, self.limiter = credentials, limiter
        self.authenticated = False

    def _invoke(self, fn, **kwargs):
        original = requests.Session.send
        limiter = self.limiter
        def guarded_send(session, request, **options):
            limiter.wait()
            if options.get("verify") is False:
                raise ValueError("TLS verification is required")
            # Toolbox retries are disabled here; this adapter counts every retry itself.
            adapter = session.get_adapter(request.url)
            adapter.max_retries = Retry(total=0)
            return original(session, request, **options)
        with quiet_client(), patch.object(requests.Session, "send", guarded_send):
            return fn(**kwargs)

    def connect(self):
        if not self.credentials: return "credentials_unavailable"
        for attempt in range(3):
            try:
                valid = self._invoke(copernicusmarine.login, username=self.credentials.username, password=self.credentials.password, check_credentials_valid=True)
                self.authenticated = bool(valid)
                return "authenticated" if self.authenticated else "authentication_failed"
            except (Exception, SystemExit) as error:
                code = getattr(getattr(error, "response", None), "status_code", None)
                if code in {401, 403}: return "authentication_failed"
                if code is not None and code not in {408, 429, 500, 502, 503, 504}: return "connection_error"
                if attempt < 2: __import__("time").sleep(0.5 * (2 ** attempt))
        return "connection_error"

    def harvest(self, dataset, product, source_url):
        if not self.authenticated: return [], "not_authenticated"
        try:
            base, version, part = get_version_and_part_from_full_dataset_id(dataset)
        except Exception:
            return [], "identity_mismatch"
        for attempt in range(3):
            try:
                result = self._invoke(copernicusmarine.describe, dataset_id=base, show_all_versions=True, max_concurrent_requests=1, disable_progress_bar=True, raise_on_error=True)
                raw = result.model_dump(mode="json")
                claims, found = [], False
                for item in raw.get("products", []):
                    if product and item.get("product_id") != product: continue
                    for ds in item.get("datasets", []):
                        if ds.get("dataset_id") != base: continue
                        for ver in ds.get("versions", []):
                            if str(ver.get("label")) != version: continue
                            for section in ver.get("parts", []):
                                if section.get("name") != part: continue
                                found = True
                                claims.extend(extract_part(section, source_url))
                return (claims, "ok") if found else ([], "identity_mismatch")
            except (Exception, SystemExit) as error:
                response = getattr(error, "response", None)
                code = getattr(response, "status_code", None)
                if code in {401, 403}: return [], "authentication_failed"
                if code is not None and code not in {408, 429, 500, 502, 503, 504}: return [], "metadata_unavailable"
                if attempt < 2:
                    retry_after = getattr(response, "headers", {}).get("Retry-After", "")
                    delay = min(float(retry_after), 30.0) if str(retry_after).isdigit() else 0.5 * (2 ** attempt)
                    __import__("time").sleep(delay)
        return [], "metadata_error"
