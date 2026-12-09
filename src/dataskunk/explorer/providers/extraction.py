"""Extract evidence without filling dataset fields from unrelated product metadata."""

from __future__ import annotations

from typing import Any


def get(doc: Any, path: str) -> Any:
    value = doc
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


COMMON = {
    "identifier": ["id"], "title": ["title", "properties.title"],
    "description": ["description", "properties.description"],
    "provider": ["providers", "properties.producer", "properties.institution"],
    "keywords": ["keywords", "properties.keywords"],
    "bounding_box": ["bbox", "extent.spatial.bbox"],
    "geometry": ["geometry"], "crs": ["properties.proj:code", "properties.proj:epsg", "proj:code", "proj:epsg"],
    "spatial_resolution": ["properties.gsd", "gsd", "properties.spatial_resolution"],
    "grid_type": ["properties.grid_type", "properties.gridType"],
    "temporal_extent": ["extent.temporal.interval", "properties.start_datetime", "properties.datetime"],
    "temporal_start": ["properties.start_datetime"], "temporal_end": ["properties.end_datetime"],
    "temporal_resolution": ["properties.temporal_resolution"],
    "vertical_dimensions": [], "vertical_coordinates": [], "vertical_units": [], "vertical_resolution": [],
    "variables": ["properties.cube:variables", "cube:variables", "summaries.variables"],
    "variable_descriptions": [], "variable_units": [], "cf_standard_names": [],
    "product_type": ["properties.product_type", "properties.productType"], "data_type": ["properties.featureType", "properties.featureTypes", "properties.data_type"],
    "access_methods": [], "endpoints": [], "formats": [],
    "license": ["license", "properties.license", "properties.licence"],
    "version": ["version", "properties.version"],
    "updated": ["updated", "properties.updated", "properties.admp_updated"],
}


def present(value: Any) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def extract(provider: str, doc: dict, form: Any = None) -> dict[str, list[tuple[str, Any]]]:
    result = {field: [(p, get(doc, p)) for p in paths if present(get(doc, p))] for field, paths in COMMON.items()}
    intervals = get(doc, "extent.temporal.interval")
    if isinstance(intervals, list) and intervals and isinstance(intervals[0], list) and len(intervals[0]) >= 2:
        for index, field in ((0, "temporal_start"), (1, "temporal_end")):
            if present(intervals[0][index]): result[field].append((f"extent.temporal.interval[0][{index}]", intervals[0][index]))
    props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}
    dims = props.get("cube:dimensions") or doc.get("cube:dimensions") or {}
    dims_path = "properties.cube:dimensions" if props.get("cube:dimensions") else "cube:dimensions"
    if isinstance(dims, dict):
        for name, dim in dims.items():
            if not isinstance(dim, dict):
                continue
            path = f"{dims_path}.{name}"
            axis = str(dim.get("axis", "")).lower()
            if axis in {"x", "y"}:
                for key, field in (("step", "spatial_resolution"), ("reference_system", "crs")):
                    if present(dim.get(key)): result[field].append((path + "." + key, dim[key]))
            if axis == "t" or dim.get("type") == "temporal":
                if present(dim.get("step")): result["temporal_resolution"].append((path + ".step", dim["step"]))
                if present(dim.get("extent")) and not result["temporal_extent"]: result["temporal_extent"].append((path + ".extent", dim["extent"]))
            if axis == "z" or name.lower() in {"depth", "elevation", "altitude", "pressure", "level", "lev"}:
                result["vertical_dimensions"].append((path, dim))
                for key, field in (("values", "vertical_coordinates"), ("unit", "vertical_units"), ("step", "vertical_resolution")):
                    if present(dim.get(key)): result[field].append((path + "." + key, dim[key]))
    variables = props.get("cube:variables") or doc.get("cube:variables") or {}
    variables_path = "properties.cube:variables" if props.get("cube:variables") else "cube:variables"
    if isinstance(variables, dict):
        for name, var in variables.items():
            if not isinstance(var, dict): continue
            for key in ("description", "name"):
                if present(var.get(key)):
                    result["variable_descriptions"].append((f"{variables_path}.{name}.{key}", var[key])); break
            for keys, field in ((('unit', 'units'), 'variable_units'), (('standard_name', 'standardName'), 'cf_standard_names')):
                for key in keys:
                    if present(var.get(key)):
                        result[field].append((f"{variables_path}.{name}.{key}", var[key])); break
    if provider in {"cds", "ads"}:
        for i, widget in enumerate(form if isinstance(form, list) else []):
            if isinstance(widget, dict) and widget.get("name") in {"variable", "variables"} and present(widget.get("details", {}).get("values")):
                result["variables"].append((f"form[{i}].details.values", widget["details"]["values"]))
            if isinstance(widget, dict) and widget.get("name") in {"format", "data_format", "download_format"} and present(widget.get("details", {}).get("values")):
                result["formats"].append((f"form[{i}].details.values", widget["details"]["values"]))
        for keyword in doc.get("keywords", []):
            if isinstance(keyword, str) and keyword.lower().startswith("product type:"):
                result["product_type"].append(("keywords", keyword))
    if provider == "cmems":
        for key, field in (("admp_sample_period", "temporal_resolution"),):
            if present(props.get(key)): result[field].append(("properties." + key, props[key]))
    for i, link in enumerate(doc.get("links", [])):
        if not isinstance(link, dict): continue
        if link.get("rel") in {"retrieve", "service", "data", "download"}:
            result["access_methods"].append((f"links[{i}].rel", link.get("rel")))
            if present(link.get("href")): result["endpoints"].append((f"links[{i}].href", link["href"]))
        if link.get("rel") == "license" and present(link.get("href")):
            result["license"].append((f"links[{i}].href", link["href"]))
    for name, asset in (doc.get("assets") or {}).items():
        if not isinstance(asset, dict): continue
        if set(asset.get("roles") or []) & {"thumbnail", "overview", "metadata"}: continue
        result["access_methods"].append((f"assets.{name}", name))
        if present(asset.get("href")): result["endpoints"].append((f"assets.{name}.href", asset["href"]))
        if present(asset.get("type")): result["formats"].append((f"assets.{name}.type", asset["type"]))
    return result
