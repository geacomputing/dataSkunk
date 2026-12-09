"""Conservative classification based on explicit CF and source metadata."""
from __future__ import annotations

from typing import Any


FEATURES = {
    "point": ("point_observation",),
    "timeseries": ("time_series", "fixed_station"),
    "trajectory": ("trajectory",),
    "profile": ("vertical_profile",),
    "timeseriesprofile": ("time_series", "vertical_profile", "fixed_station"),
    "trajectoryprofile": ("trajectory", "vertical_profile"),
}


def classify(document: dict[str, Any]) -> list[dict[str, str]]:
    """Return evidence-backed labels; titles and dataset identifiers are ignored."""
    props = document.get("properties") if isinstance(document.get("properties"), dict) else {}
    result: dict[tuple[str, str], dict[str, str]] = {}
    def add(label, certainty, path, value):
        result[(label, path)] = {"label": label, "certainty": certainty, "source_path": path, "evidence": str(value)}
    for path, value in (("properties.featureType", props.get("featureType")), ("properties.feature_type", props.get("feature_type")), ("properties.featureTypes", props.get("featureTypes"))):
        for value_item in value if isinstance(value, list) else [value]:
            if not isinstance(value_item, str): continue
            compact = value_item.replace("_", "").replace(" ", "").lower()
            for label in FEATURES.get(compact, ()):
                add(label, "possible" if label == "fixed_station" else "confirmed", path, value_item)
    role_map = {"timeseries_id": "time_series", "profile_id": "vertical_profile", "trajectory_id": "trajectory", "mesh_topology": "unstructured_mesh"}
    for path, value in (("properties.cf_role", props.get("cf_role")), ("cf_role", document.get("cf_role"))):
        if isinstance(value, str) and value.lower() in role_map: add(role_map[value.lower()], "confirmed", path, value)
    for path, value in (("properties.grid_type", props.get("grid_type")), ("properties.gridType", props.get("gridType"))):
        if isinstance(value, str):
            normalized = value.strip().lower().replace("-", " ").replace("_", " ")
            labels = {"regular": "regular_grid", "regular grid": "regular_grid", "regular latitude longitude": "regular_grid", "irregular": "irregular_grid", "irregular grid": "irregular_grid", "curvilinear": "irregular_grid", "unstructured": "unstructured_mesh", "unstructured mesh": "unstructured_mesh"}
            if normalized in labels: add(labels[normalized], "confirmed", path, value)
    product_labels = {"reanalysis":"reanalysis", "forecast":"forecast", "analysis":"analysis", "numerical model":"numerical_model", "observations":"observation_product", "observation":"observation_product", "static auxiliary":"static_auxiliary", "derived observation":"derived_observational_product"}
    for key in ("product_type", "productType", "product_kind"):
        value = props.get(key)
        if isinstance(value,str):
            label = product_labels.get(value.strip().lower().replace('_',' ').replace('-',' '))
            if label: add(label, "confirmed", "properties."+key, value)
    for key in ("source", "sources", "platform", "platform_type", "observation_type"):
        value = props.get(key)
        for text in value if isinstance(value, list) else [value]:
            if not isinstance(text, str): continue
            lower = text.lower()
            if "satellite" in lower: add("satellite_observation", "confirmed" if key in {"platform_type", "observation_type"} and lower.strip() == "satellite" else "possible", "properties." + key, text)
            if "in situ" in lower or "in-situ" in lower:
                # Input observations are not necessarily the distributed
                # product's observation geometry (e.g. a blended MDT grid).
                if key == "observation_type" and lower.strip() in {"in situ", "in-situ"}:
                    add("in_situ_measurement", "confirmed", "properties." + key, text)
                else:
                    add("in_situ_source", "possible", "properties." + key, text)
            if "drifter" in lower or "drifting buoy" in lower: add("drifter", "confirmed" if key == "platform_type" and lower.strip() in {"drifter", "drifting buoy"} else "possible", "properties." + key, text)
            if key == "platform_type" and lower.strip() in {"fixed station", "mooring", "fixed mooring"}: add("fixed_station", "confirmed", "properties." + key, text)
            if "numerical model" in lower or "ocean model" in lower or "atmospheric model" in lower:
                add("numerical_model_source", "possible", "properties." + key, text)
    variables = props.get("cube:variables") or document.get("cube:variables") or {}
    dimensions = props.get("cube:dimensions") or document.get("cube:dimensions") or {}
    if isinstance(dimensions, dict):
        spatial_steps = {str(value.get("axis")).lower() for value in dimensions.values() if isinstance(value, dict) and value.get("axis") in {"x", "y"} and isinstance(value.get("step"), (int, float)) and not isinstance(value.get("step"), bool) and value["step"] != 0}
        if spatial_steps == {"x", "y"}:
            add("regular_grid", "possible", "properties.cube:dimensions", "explicit nonzero steps on both horizontal axes")
    if isinstance(variables, dict):
        for name, metadata in variables.items():
            if not isinstance(metadata, dict): continue
            role = metadata.get("cf_role")
            if isinstance(role, str) and role.lower() in role_map: add(role_map[role.lower()], "confirmed", f"properties.cube:variables.{name}.cf_role", role)
            if metadata.get("mesh") or metadata.get("topology_dimension") is not None:
                add("unstructured_mesh", "possible", f"properties.cube:variables.{name}", "mesh/topology attribute")
            dims = metadata.get("dimensions")
            if isinstance(dims, list) and len(dims) >= 3 and any(x["label"] == "numerical_model" for x in result.values()):
                add("multidimensional_model", "possible", f"properties.cube:variables.{name}.dimensions", dims)
    if any(x["label"] == "trajectory" for x in result.values()) and any(x["label"] == "drifter" for x in result.values()):
        confirmed = all(any(x["label"] == label and x["certainty"] == "confirmed" for x in result.values()) for label in ("trajectory", "drifter"))
        add("drifter_trajectory", "confirmed" if confirmed else "possible", "combined explicit metadata", "trajectory and drifter evidence")
    return list(result.values())
