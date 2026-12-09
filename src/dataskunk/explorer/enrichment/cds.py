"""CDS request form and constraints enrichment."""
from urllib.parse import urljoin
from dataskunk.explorer.enrichment.base import candidate
from dataskunk.explorer.enrichment.ecmwf_parameters import enrich as enrich_parameters


def enrich(document, url, cache):
    records = []
    for link in document.get("links", []):
        rel = link.get("rel")
        if rel not in {"form", "constraints"} or not link.get("href"): continue
        source = urljoin(url, link["href"])
        payload = cache.json(source, fetch=True)
        if payload is None: continue
        if rel == "constraints":
            records.append(candidate("request_constraints", payload, source, "catalogue constraints JSON"))
            continue
        for i, widget in enumerate(payload if isinstance(payload, list) else []):
            if not isinstance(widget, dict): continue
            name, details = widget.get("name"), widget.get("details") or {}
            path = f"form[{i}].details"
            if name in {"variable", "variables"}:
                groups = details.get("groups") or []
                values = list(dict.fromkeys(v for group in groups if isinstance(group, dict) for v in group.get("values", [])))
                if values: records.append(candidate("variables", values, source, path + ".groups[].values"))
            if name in {"pressure_level", "model_level", "depth", "level"} and details.get("values"):
                records.append(candidate("vertical_coordinates", {name: details["values"]}, source, path + ".values", scope="request_options"))
                records.append(candidate("vertical_dimensions", name, source, f"form[{i}].name", scope="request_options"))
            if name in {"data_format", "download_format"} and details.get("values"):
                records.append(candidate("formats", {name: details["values"]}, source, path + ".values", scope="request_options"))
            if name in {"time", "leadtime_hour", "date", "year", "month", "day", "area"}:
                records.append(candidate("request_options", {name: details}, source, path, scope="request_options"))
    return records + enrich_parameters(document, cache)
