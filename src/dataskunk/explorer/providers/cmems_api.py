"""Copernicus Marine credential check and public describe metadata."""
from __future__ import annotations

from copernicusmarine.catalogue_parser.models import get_version_and_part_from_full_dataset_id

from dataskunk.explorer.enrichment.base import candidate
from dataskunk.explorer.providers.api_base import contains_redaction, scrub, secret_variants
from dataskunk.explorer.providers.ecmwf_api import ECMWFAdapter
from dataskunk.explorer.providers.marine_catalogue import MarineMetadataConnection, describe_metadata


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


class MarineAuthProcess(ECMWFAdapter):
    """Use the isolated transport for the Marine authentication endpoint."""

    _worker_module = "dataskunk.explorer.providers.isolated_marine_worker"

    def __init__(self, credentials, limiter):
        super().__init__("cds", credentials, limiter)

    def connect(self):
        if not self.credentials: return "credentials_unavailable"
        with self._lock:
            self.close()
            try: self._start()
            except OSError:
                self.close()
                return "connection_error"
            result = self._call({"op": "connect", "username": self.credentials.username, "password": self.credentials.password})
            self._authenticated = result == "authenticated"
            if not self._authenticated: self.close()
            return result or "connection_error"


class MarineAdapter:
    def __init__(self, credentials, limiter):
        self.credentials, self.limiter = credentials, limiter
        self.authenticated = False

    def connect(self):
        if not self.credentials: return "credentials_unavailable"
        worker = MarineAuthProcess(self.credentials, self.limiter)
        try:
            status = worker.connect()
            self.authenticated = status == "authenticated"
            return status
        finally:
            worker.close()

    def harvest(self, dataset, product, source_url):
        if not self.authenticated: return [], "not_authenticated"
        try:
            base, version, part = get_version_and_part_from_full_dataset_id(dataset)
        except Exception:
            return [], "identity_mismatch"
        connection = MarineMetadataConnection(self.limiter)
        try:
            result = describe_metadata(connection, product_id=product, dataset_id=base)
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
            if found:
                claims = scrub(claims, secret_variants((self.credentials.username, self.credentials.password)))
                for claim in claims:
                    if contains_redaction(claim.get("value")): claim["validation_status"] = "undetermined"
                return claims, "ok"
            return [], "identity_mismatch"
        except (Exception, SystemExit) as error:
            code = getattr(getattr(error, "response", None), "status_code", None)
            if code in {401, 403}: return [], "authentication_failed"
            return [], "metadata_unavailable" if code is not None and code not in {408, 429, 500, 502, 503, 504} else "metadata_error"
        finally:
            connection.close()
