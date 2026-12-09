"""Independent, conservative source-evidence oracle for reference queries.

This module reads provider STAC documents directly. It does not import the
normalizer or discovery engine. Unsupported evidence remains unknown; source
metadata never proves that scientific data are retrievable.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from shapely.geometry import box, shape
from shapely.ops import unary_union


def _timestamp(value, *, query=False):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            if not query: return None
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def _box(value):
    while isinstance(value, list) and len(value) == 1 and isinstance(value[0], list): value = value[0]
    if not isinstance(value, (list, tuple)) or len(value) != 4: return None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value): return None
    west, south, east, north = value
    if not (-180 <= west <= 180 and -180 <= east <= 180 and -90 <= south < north <= 90) or west == east: return None
    if west <= east: return box(west, south, east, north)
    return unary_union([box(west, south, 180, north), box(-180, south, east, north)])


def _interval(doc):
    props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}
    intervals = ((doc.get("extent") or {}).get("temporal") or {}).get("interval")
    if isinstance(intervals, list) and len(intervals) == 1 and isinstance(intervals[0], list) and len(intervals[0]) >= 2:
        return intervals[0][:2], "extent.temporal.interval[0]"
    return [props.get("start_datetime"), props.get("end_datetime")], "properties.start_datetime/end_datetime"


def _duration(value, unit=None):
    units = {"s": 1, "second": 1, "seconds": 1, "min": 60, "minute": 60, "minutes": 60,
             "h": 3600, "hour": 3600, "hours": 3600, "d": 86400, "day": 86400, "days": 86400}
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and unit in units:
        return float(value) * units[unit]
    if isinstance(value, str) and unit is None:
        match = re.fullmatch(r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?", value, re.I)
        if match and any(part is not None for part in match.groups()):
            d, h, m, s = (float(part or 0) for part in match.groups())
            return d * 86400 + h * 3600 + m * 60 + s
    return None


def _quantity(value, unit):
    factors = {"m": ("m", 1), "km": ("m", 1000), "pa": ("Pa", 1), "hpa": ("Pa", 100),
               "1": ("1", 1), "degree": ("degrees", 1), "degrees": ("degrees", 1),
               "degrees_east": ("degrees", 1), "degrees_north": ("degrees", 1)}
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not isinstance(unit, str): return None
    spec = factors.get(unit.lower())
    return (float(value) * spec[1], spec[0]) if spec else None


def _query_target(query):
    bounding = _box(query["bbox"]) if query.get("bbox") else None
    if query.get("bbox") and bounding is None: return None
    geom = None
    if query.get("geometry"):
        try:
            geom = shape(query["geometry"])
            if geom.is_empty or not geom.is_valid or geom.bounds[2] - geom.bounds[0] > 180: return None
        except (ValueError, TypeError, KeyError): return None
    if bounding is not None and geom is not None: return bounding.intersection(geom)
    return bounding if bounding is not None else geom


def _declared_classifications(doc):
    props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}
    feature_map = {"point": {"point_observation"}, "timeseries": {"time_series"}, "trajectory": {"trajectory"},
                   "profile": {"vertical_profile"}, "timeseriesprofile": {"time_series", "vertical_profile"},
                   "trajectoryprofile": {"trajectory", "vertical_profile"}}
    role_map = {"timeseries_id": "time_series", "profile_id": "vertical_profile", "trajectory_id": "trajectory", "mesh_topology": "unstructured_mesh"}
    found = set()
    for key in ("featureType", "feature_type", "featureTypes"):
        value = props.get(key)
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str): found.update(feature_map.get(item.lower().replace("_", "").replace(" ", ""), set()))
    for role in (props.get("cf_role"), doc.get("cf_role")):
        if isinstance(role, str) and role.lower() in role_map: found.add(role_map[role.lower()])
    for key in ("platform_type", "observation_type"):
        value = props.get(key)
        if isinstance(value, str) and value.lower().strip() == "satellite": found.add("satellite_observation")
        if isinstance(value, str) and value.lower().strip() in {"in situ", "in-situ"}: found.add("in_situ_measurement")
    return found


def _observed_variables(doc, wanted, cf):
    props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}
    variables = props.get("cube:variables") or doc.get("cube:variables") or {}
    if not isinstance(variables, dict): return []
    aliases, valid = cf["aliases"], cf["valid_units"]
    desired = aliases.get(wanted, wanted).casefold()
    matches = []
    for name, metadata in variables.items():
        if not isinstance(metadata, dict): continue
        if str(name).casefold() == desired:
            matches.append((name, metadata, "identifier")); continue
        standard = metadata.get("standardName") or metadata.get("standard_name")
        if isinstance(standard, str):
            parts = standard.split()
            if len(parts) == 1 and parts[0] in valid and aliases.get(parts[0], parts[0]).casefold() == desired:
                matches.append((name, metadata, "validated_cf_name"))
    return matches


def source_expectation(doc, query, cf):
    """Return supported-confirmed, supported-possible, incompatible or unknown."""
    props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}
    dimensions = props.get("cube:dimensions") or doc.get("cube:dimensions") or {}
    if not isinstance(dimensions, dict): dimensions = {}
    variables = _observed_variables(doc, query["variable"], cf) if query.get("variable") else [(None, {}, None)]
    if not variables: return {"expectation": "unknown", "evidence": ["requested variable not explicitly established in source"]}
    possible_results = []
    for name, metadata, basis in variables:
        evidence = []
        states = []
        if name is not None: evidence.append("cube:variables." + str(name) + ":" + basis)
        if query.get("bbox") or query.get("geometry"):
            target = _query_target(query)
            raw_bounds = doc.get("bbox") or ((doc.get("extent") or {}).get("spatial") or {}).get("bbox")
            source = _box(raw_bounds)
            if target is None or target.is_empty or source is None:
                states.append("unknown"); evidence.append("spatial: missing, invalid or ambiguous envelope")
            else:
                # An explicit, inconsistent or antimeridian-ambiguous footprint
                # cannot be used to certify an envelope intersection.
                footprint = doc.get("geometry")
                if footprint:
                    try:
                        geometry = shape(footprint)
                        if geometry.is_empty or not geometry.is_valid or geometry.bounds[2] - geometry.bounds[0] > 180 or not source.covers(geometry):
                            states.append("unknown"); evidence.append("spatial: footprint invalid, ambiguous or inconsistent with bbox")
                        elif geometry.intersects(target):
                            states.append("possible"); evidence.append("bbox+geometry")
                        else: states.append("incompatible"); evidence.append("spatial: footprint does not intersect")
                    except (ValueError, TypeError, KeyError): states.append("unknown"); evidence.append("spatial: footprint could not be interpreted")
                elif source.intersects(target):
                    states.append("possible"); evidence.append("bbox envelope")
                else: states.append("incompatible"); evidence.append("spatial: published bbox does not intersect")
        if query.get("temporal"):
            values, path = _interval(doc)
            start, end = (_timestamp(value) if value is not None else None for value in values)
            qstart, qend = (_timestamp(value, query=True) for value in query["temporal"])
            if not qstart or not qend or (start and end and start > end): states.append("unknown"); evidence.append("temporal: invalid query or source interval")
            elif (start and start > qend) or (end and end < qstart): states.append("incompatible"); evidence.append("temporal: published interval does not intersect")
            elif start and end:
                states.append("possible" if name is not None else "confirmed"); evidence.append(path)
            else: states.append("unknown"); evidence.append("temporal: open or unzoned source interval")
        if query.get("temporal_resolution"):
            low, high, unit = query["temporal_resolution"]
            lo, hi = _duration(low, unit), _duration(high, unit)
            dims = metadata.get("dimensions") if isinstance(metadata.get("dimensions"), list) else []
            axes = [dimensions[key] for key in dims if key in dimensions and isinstance(dimensions[key], dict) and (dimensions[key].get("axis") == "t" or dimensions[key].get("type") == "temporal")]
            values = [_duration(axis.get("step"), axis.get("unit")) for axis in axes if axis.get("step") is not None]
            if lo is not None and hi is not None and values and all(value is not None and lo <= value <= hi for value in values):
                states.append("confirmed"); evidence.append("cube:dimensions.time.step")
            else: states.append("unknown"); evidence.append("temporal resolution: no compatible explicit fixed step")
        if query.get("spatial_resolution"):
            low, high, unit = query["spatial_resolution"]
            lo, hi = _quantity(low, unit), _quantity(high, unit)
            dims = metadata.get("dimensions") if isinstance(metadata.get("dimensions"), list) else []
            axes = [dimensions[key] for key in dims if key in dimensions and isinstance(dimensions[key], dict) and dimensions[key].get("axis") in {"x", "y"}]
            values = [_quantity(abs(axis["step"]), axis.get("unit")) for axis in axes if isinstance(axis.get("step"), (int, float)) and not isinstance(axis.get("step"), bool)]
            if lo and hi and values and len(values) == len(axes) and all(value and value[1] == lo[1] == hi[1] and lo[0] <= value[0] <= hi[0] for value in values):
                states.append("confirmed"); evidence.append("cube:dimensions horizontal steps and units")
            else: states.append("unknown"); evidence.append("spatial resolution: compatible axis steps and units not established")
        if query.get("vertical"):
            kind, low, high, unit = query["vertical"]
            lo, hi = _quantity(low, unit), _quantity(high, unit)
            names = metadata.get("dimensions") if isinstance(metadata.get("dimensions"), list) else list(dimensions)
            axes = [dimensions[key] for key in names if key in dimensions and isinstance(dimensions[key], dict) and dimensions[key].get("axis") == "z"]
            kind_names = {"depth": "depth", "altitude": "altitude", "height": "height", "pressure": "air_pressure", "model_level": "model_level_number"}
            found = False
            for axis in axes:
                if axis.get("standard_name") != kind_names.get(kind): continue
                if kind in {"depth", "altitude", "height"} and axis.get("positive") not in ({"down"} if kind == "depth" else {"up"}): continue
                values = axis.get("values")
                if not isinstance(values, list): continue
                converted = [_quantity(value, axis.get("unit")) for value in values]
                if lo and hi and any(value and value[1] == lo[1] == hi[1] and lo[0] <= value[0] <= hi[0] for value in converted):
                    found = True; break
            if found: states.append("possible"); evidence.append("explicit vertical standard name, direction and level")
            else: states.append("unknown"); evidence.append("vertical: explicit kind, direction and requested levels not established")
        if query.get("classification"):
            if query["classification"] in _declared_classifications(doc):
                states.append("confirmed"); evidence.append("explicit CF feature metadata")
            else: states.append("unknown"); evidence.append("classification: explicit feature evidence not established")
        if query.get("lifecycle"): states.append("unknown"); evidence.append("lifecycle: historical fixture does not establish current status")
        if query.get("access_method"):
            assets = doc.get("assets") or {}
            methods = {str(key).casefold() for key, value in assets.items() if isinstance(value, dict) and not set(value.get("roles") or []) & {"thumbnail", "overview", "metadata"}} if isinstance(assets, dict) else set()
            if query["access_method"].casefold() in methods:
                states.append("confirmed"); evidence.append("assets service key")
            else: states.append("unknown"); evidence.append("access: requested service not established by source asset keys")
        if "incompatible" in states:
            state = "incompatible" if name is None else "unknown"
        elif "unknown" in states: state = "unknown"
        elif "possible" in states: state = "supported_possible"
        else: state = "supported_confirmed"
        possible_results.append({"expectation": state, "evidence": evidence})
    priority = {"supported_confirmed": 0, "supported_possible": 1, "unknown": 2, "incompatible": 3}
    return min(possible_results, key=lambda item: priority[item["expectation"]])
