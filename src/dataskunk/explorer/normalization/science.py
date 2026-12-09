"""CF/UDUNITS checks and cautious physical-coordinate normalization."""
from __future__ import annotations

import math
import re
import threading
from functools import lru_cache

from cf_units import Unit, suppress_errors
from pyproj import Geod

_UDUNITS_LOCK = threading.RLock()
_WGS84 = Geod(ellps="WGS84")


def _udunits_spelling(unit):
    """Disambiguate explicit Celsius spellings; bare C may mean coulomb."""
    if isinstance(unit, str) and re.fullmatch(r"\s*degrees?\s+(?:C|Celsius)\s*", unit, flags=re.IGNORECASE):
        return "degree_Celsius"
    return unit


def unit_equivalence(unit: str | None, canonical: str | None, *, modifier=None, cell_methods=None) -> dict:
    if not unit or not canonical: return {"status": "unknown", "reason": "unit or canonical unit missing"}
    if cell_methods: return {"status": "unknown", "reason": "cell_methods unit transformation not evaluated"}
    if modifier == "status_flag": return {"status": "unknown", "reason": "status flag units require CF flag context"}
    expected = "1" if modifier == "number_of_observations" else canonical
    try:
        with _UDUNITS_LOCK, suppress_errors():
            observed = Unit(_udunits_spelling(unit))
            target = Unit(_udunits_spelling(expected))
            if unit.strip() == "C" and target.is_convertible(Unit("K")):
                return {"status": "unknown", "reason": "C is ambiguous between Celsius and coulomb", "observed_unit": unit, "canonical_unit": expected}
            if observed.is_unknown() or observed.is_no_unit() or target.is_unknown() or target.is_no_unit():
                return {"status": "unknown", "reason": "unit explicitly unknown or not a physical unit", "observed_unit": unit, "canonical_unit": expected}
            reference_time = observed.is_time_reference()
            if reference_time:
                # CF reference-time units include an epoch; compare the time
                # interval dimension, not the epoch-dependent representation.
                duration = re.split(r"\s+since\s+", unit, maxsplit=1, flags=re.IGNORECASE)[0]
                compatible = Unit(duration).is_convertible(target)
            else:
                compatible = observed.is_convertible(target)
        return {"status": "equivalent" if compatible else "incompatible", "observed_unit": unit, "canonical_unit": expected, "method": "UDUNITS via cf-units", "reference_time_dimension_only": reference_time}
    except (ValueError, TypeError, RuntimeError):
        return {"status": "unknown", "reason": "unit not parseable by UDUNITS", "observed_unit": unit, "canonical_unit": expected}


def resolution(value, unit=None, *, axis_step=False):
    """Normalize to degrees, metres or seconds without a location-dependent conversion."""
    if isinstance(value, str) and unit is None:
        text = value.strip()
        if re.fullmatch(r"(?:irregular|variable|event[- ]based)", text, re.I):
            return {"status": "unknown", "kind": "irregular", "original": value, "reason": "sampling is not a fixed interval"}
        calendar = re.fullmatch(r"(?:P(\d+(?:\.\d+)?)([MY])|(monthly|yearly|annual|annually)|(?:\d+(?:\.\d+)?\s*[- ]\s*)?(?:months?|years?))", text, re.I)
        if calendar:
            return {"status": "unknown", "kind": "calendar", "original": value, "reason": "calendar period has no fixed duration"}
        week = re.fullmatch(r"P(\d+(?:\.\d+)?)W", text, re.I)
        if week:
            seconds = float(week.group(1)) * 604800
            return {"status": "normalized", "kind": "fixed", "value": seconds, "unit": "s", "original": value} if seconds > 0 else {"status": "invalid", "original": value}
        match = re.fullmatch(r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?", value, re.I)
        if match and any(x is not None for x in match.groups()):
            day, hour, minute, second = (float(x or 0) for x in match.groups())
            result = day * 86400 + hour * 3600 + minute * 60 + second
            return {"status": "normalized", "value": result, "unit": "s", "original": value} if result > 0 else {"status": "invalid", "original": value}
        vocabulary = {"hourly": "hour", "daily": "day", "weekly": "week", "minutely": "minute", "secondly": "second"}
        text = vocabulary.get(text.lower(), text)
        text_match = re.fullmatch(r"(?:(\d+(?:\.\d+)?)\s*[- ]\s*)?(seconds?|secs?|s|minutes?|mins?|hours?|hrs?|h|days?|weeks?|w)", text, re.I)
        if text_match:
            amount = float(text_match.group(1) or 1)
            units = text_match.group(2).lower()
            factor = 604800 if units.startswith(("w",)) else 86400 if units.startswith("d") else 3600 if units.startswith(("h",)) else 60 if units.startswith("m") else 1
            return {"status": "normalized", "kind": "fixed", "value": amount * factor, "unit": "s", "original": value} if amount > 0 else {"status": "invalid", "original": value}
        spatial = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(km|kilomet(?:er|re)s?|m|met(?:er|re)s?)", text, re.I)
        if spatial:
            result = resolution(float(spatial.group(1)), spatial.group(2))
            result["original"] = value
            return result
        return {"status": "unknown", "original": value, "reason": "unrecognized or non-fixed interval"}
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value == 0 or (value < 0 and not axis_step):
        return {"status": "invalid", "original": value}
    if not unit: return {"status": "unknown", "original": value, "reason": "unit missing"}
    if not isinstance(unit, str): return {"status": "unknown", "original": value, "reason": "unit is not a string"}
    try:
        with _UDUNITS_LOCK, suppress_errors():
            spelling = re.sub(r"(?i)^met(?:er|re)s?_(?:north|east)$", "m", unit.strip())
            source = Unit(spelling)
            for target in ("degrees", "m", "s"):
                dest = Unit(target)
                if source.is_convertible(dest):
                    return {"status": "normalized", "value": abs(float(source.convert(value, dest))), "unit": target, "original": value, "original_unit": unit, "direction": "descending" if value < 0 else "ascending"}
    except (ValueError, TypeError, RuntimeError): pass
    return {"status": "unknown", "original": value, "original_unit": unit}


def axis_resolution(axis):
    """Derive angular units only for named WGS84 geographic axes."""
    if axis.step is None: return {"status": "unknown", "reason": "step missing"}
    if axis.unit: return resolution(axis.step, axis.unit, axis_step=True)
    crs = str(axis.reference_system).upper().replace(" ", "")
    name = axis.name.lower()
    standard = (axis.standard_name or "").lower()
    is_lon = axis.axis == "x" and (name in {"lon", "longitude"} or standard == "longitude") and (not standard or standard == "longitude")
    is_lat = axis.axis == "y" and (name in {"lat", "latitude"} or standard == "latitude") and (not standard or standard == "latitude")
    if crs in {"4326", "EPSG:4326"} and (is_lon or is_lat):
        result = resolution(axis.step, "degrees", axis_step=True)
        result.update({"unit_origin": "derived", "unit_basis": "EPSG:4326 and geographic axis semantics", "original_unit": None})
        return result
    return resolution(axis.step, axis.unit, axis_step=True)


@lru_cache(maxsize=4096)
def _angular_linear_range(step, direction, south, north):
    """Approximate geodesic spacing over latitude bounds; never a proof of grid topology."""
    if not (0 < step <= 180 and -90 <= south < north <= 90): return None
    latitudes = [south, north]
    if south <= 0 <= north: latitudes.append(0.0)
    if direction == "y" and south <= -step / 2 <= north: latitudes.append(-step / 2)
    distances = []
    for latitude in latitudes:
        if direction == "x":
            _, _, distance = _WGS84.inv(0, latitude, step, latitude)
        elif direction == "y":
            start = min(latitude, 90 - step)
            if start < -90: return None
            _, _, distance = _WGS84.inv(0, start, 0, start + step)
        else: return None
        distances.append(abs(distance))
    return min(distances), max(distances)


def angular_linear_range(axis, bounds):
    """Estimate metres for a geographic step at the supplied WGS84 latitude range."""
    step = axis_resolution(axis)
    if step.get("status") != "normalized" or step.get("unit") != "degrees": return None
    crs = str(axis.reference_system).upper().replace(" ", "")
    if crs not in {"4326", "EPSG:4326"} or axis.axis not in {"x", "y"}: return None
    if not isinstance(bounds, (tuple, list)) or len(bounds) != 4: return None
    try: return _angular_linear_range(step["value"], axis.axis, float(bounds[1]), float(bounds[3]))
    except (ValueError, TypeError, IndexError): return None


def vertical_kind(axis):
    standard = (axis.standard_name or "").lower()
    exact = {"depth": "depth", "height": "height", "altitude": "altitude", "air_pressure": "pressure", "model_level_number": "model_level"}
    if standard in {"depth", "height", "altitude"} and axis.positive and axis.positive.lower() != ("down" if standard == "depth" else "up"):
        return {"kind": "unknown", "certainty": "unknown", "basis": "standard name and positive direction conflict"}
    if standard in exact: return {"kind": exact[standard], "certainty": "confirmed", "basis": "standard_name"}
    if axis.unit:
        try:
            with _UDUNITS_LOCK, suppress_errors():
                if Unit(axis.unit).is_convertible(Unit("Pa")): return {"kind": "pressure", "certainty": "confirmed", "basis": "pressure unit"}
        except (ValueError, TypeError, RuntimeError): pass
    hint = axis.name.lower()
    if hint in {"depth", "altitude", "height", "pressure", "level", "lev", "elevation"}:
        return {"kind": {"level": "model_level", "lev": "model_level", "elevation": "height"}.get(hint, hint), "certainty": "possible", "basis": "coordinate name only"}
    return {"kind": "unknown", "certainty": "unknown", "basis": "insufficient metadata"}


def compare_values(left, right, left_unit=None, right_unit=None):
    """No automatic selection: return comparable equivalence or unresolved."""
    if left == right and left_unit == right_unit: return {"status": "equivalent", "policy": "preserve both"}
    if isinstance(left, (int, float)) and not isinstance(left, bool) and isinstance(right, (int, float)) and not isinstance(right, bool) and left_unit and right_unit:
        try:
            with _UDUNITS_LOCK, suppress_errors():
                source, target = Unit(_udunits_spelling(right_unit)), Unit(_udunits_spelling(left_unit))
                if source.is_convertible(target):
                    converted = float(source.convert(right, target))
                    return {"status": "equivalent" if math.isclose(left, converted, rel_tol=1e-8, abs_tol=1e-10) else "conflict", "policy": "preserve both", "converted_right": converted}
        except (ValueError, TypeError, RuntimeError): pass
    return {"status": "unknown", "policy": "preserve both; manual review"}


def convert_coordinate(value, source_unit, target_unit):
    with _UDUNITS_LOCK, suppress_errors():
        source, target = Unit(source_unit), Unit(target_unit)
        if not source.is_convertible(target): raise ValueError("Incompatible coordinate units")
        return float(source.convert(float(value), target))
