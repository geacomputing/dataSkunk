"""CF/UDUNITS checks and cautious physical-coordinate normalization."""
from __future__ import annotations

import math
import re
import threading

from cf_units import Unit, suppress_errors

_UDUNITS_LOCK = threading.RLock()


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
        match = re.fullmatch(r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?", value, re.I)
        if match and any(x is not None for x in match.groups()):
            day, hour, minute, second = (float(x or 0) for x in match.groups())
            result = day * 86400 + hour * 3600 + minute * 60 + second
            return {"status": "normalized", "value": result, "unit": "s", "original": value} if result > 0 else {"status": "invalid", "original": value}
        return {"status": "unknown", "original": value, "reason": "not a fixed ISO duration"}
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value == 0 or (value < 0 and not axis_step):
        return {"status": "invalid", "original": value}
    if not unit: return {"status": "unknown", "original": value, "reason": "unit missing"}
    try:
        with _UDUNITS_LOCK, suppress_errors():
            source = Unit(unit)
            for target in ("degrees", "m", "s"):
                dest = Unit(target)
                if source.is_convertible(dest):
                    return {"status": "normalized", "value": abs(float(source.convert(value, dest))), "unit": target, "original": value, "original_unit": unit, "direction": "descending" if value < 0 else "ascending"}
    except (ValueError, TypeError, RuntimeError): pass
    return {"status": "unknown", "original": value, "original_unit": unit}


def vertical_kind(axis):
    standard = (axis.standard_name or "").lower()
    exact = {"depth": "depth", "height": "height", "altitude": "altitude", "air_pressure": "pressure", "model_level_number": "model_level"}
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
