"""Provider-independent, three-valued metadata intersection queries."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from shapely.geometry import box, shape
from shapely.ops import unary_union

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.normalization.science import convert_coordinate, resolution, vertical_kind


@dataclass(frozen=True)
class Query:
    variable: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    geometry: dict[str, Any] | None = None
    temporal: tuple[str, str] | None = None
    spatial_resolution: tuple[float, float, str] | None = None
    temporal_resolution: tuple[float, float, str] | None = None
    vertical: tuple[str, float, float, str] | None = None
    classification: str | None = None
    lifecycle: str | None = None
    access_method: str | None = None


def spatial_box(bounds):
    west, south, east, north = bounds
    if not (-180 <= west <= 180 and -180 <= east <= 180 and -90 <= south <= north <= 90): raise ValueError("Invalid WGS84 bounding box")
    return box(west, south, east, north) if west <= east else unary_union([box(west, south, 180, north), box(-180, south, east, north)])


def parse_time(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _values(claims):
    return [c.value for c in claims if c.value is not None and c.status.value not in {"invalid", "missing", "not_applicable"}]


def _bbox_values(value):
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], list): value = value[0]
    return value if isinstance(value, list) and len(value) == 4 else None


def evaluate(dataset: Dataset, query: Query, aliases: dict[str, str] | None = None) -> dict | None:
    """Return a result for matches or unknowns; None only for a proven non-match."""
    reasons = {}; aliases = aliases or {}
    if query.variable:
        wanted = aliases.get(query.variable, query.variable).casefold()
        names = {aliases.get(str(value), str(value)).casefold() for variable in dataset.variables for value in [variable.identifier, *_values(variable.standard_names)]}
        if wanted in names: reasons["variable"] = "confirmed"
        else: reasons["variable"] = "unknown"  # Variable lists can be partial.
    if query.bbox or query.geometry:
        query_geometry = shape(query.geometry) if query.geometry else None
        if query_geometry is not None and (query_geometry.is_empty or not query_geometry.is_valid): raise ValueError("Invalid query geometry")
        ambiguous_dateline = bool(query_geometry and query_geometry.bounds[2] - query_geometry.bounds[0] > 180)
        target = spatial_box(query.bbox) if query.bbox else query_geometry
        if query.bbox and query_geometry is not None and not ambiguous_dateline:
            target = target.intersection(query_geometry)
            if target.is_empty: return None
        if target.is_empty or not target.is_valid: raise ValueError("Invalid query geometry")
        tested = []; spatial_unknown = any(c.status.value in {"invalid", "unknown"} and c.value is not None for c in dataset.spatial.bounding_boxes + dataset.spatial.geometries)
        for value in _values(dataset.spatial.bounding_boxes):
            try:
                bounds = _bbox_values(value)
                if bounds: tested.append(spatial_box(bounds).intersects(target))
                else: spatial_unknown = True
            except (TypeError, ValueError): spatial_unknown = True
        geometry = _values(dataset.spatial.geometries)
        exact = []
        for value in geometry:
            try:
                g = shape(value)
                # Antimeridian semantics and coverage footprint are not guaranteed.
                if g.is_valid and not g.is_empty and g.bounds[2] - g.bounds[0] <= 180: exact.append(g.intersects(target))
                else: spatial_unknown = True
            except (TypeError, ValueError, KeyError): spatial_unknown = True
        if tested and not any(tested) and not any(exact) and not spatial_unknown and not ambiguous_dateline: return None
        reasons["spatial"] = "unknown" if ambiguous_dateline or spatial_unknown and not any(tested) and not any(exact) else "possible" if tested or exact else "unknown"
    if query.temporal:
        qs, qe = map(parse_time, query.temporal)
        if qs > qe: raise ValueError("Invalid temporal interval")
        intervals = []
        for val in _values(dataset.temporal.extents):
            if isinstance(val, list) and len(val) == 1 and isinstance(val[0], list): val = val[0]
            if isinstance(val, list) and len(val) >= 2: intervals.append(val[:2])
        starts = _values(dataset.claims.get("temporal_start", [])); ends = _values(dataset.claims.get("temporal_end", []))
        if starts or ends:
            intervals.extend([start, end] for start in (starts or [None]) for end in (ends or [None]))
        temporal_claims = dataset.temporal.extents + dataset.claims.get("temporal_start", []) + dataset.claims.get("temporal_end", [])
        comparisons = ["unknown"] if any(c.status.value in {"invalid", "unknown"} and c.value is not None for c in temporal_claims) else []
        for start, end in intervals:
            try:
                s, e = parse_time(start) if start else None, parse_time(end) if end else None
                if s and e and s > e:
                    comparisons.append("unknown"); continue
                if (s and s > qe) or (e and e < qs): comparisons.append("no")
                elif s and e: comparisons.append("yes")
                else: comparisons.append("unknown")
            except (ValueError, TypeError): comparisons.append("unknown")
        if comparisons and all(v == "no" for v in comparisons): return None
        reasons["temporal"] = "confirmed" if comparisons and all(v == "yes" for v in comparisons) else "possible" if "yes" in comparisons else "unknown"
    for key, requested, claims, axes in (("spatial_resolution", query.spatial_resolution, dataset.spatial.resolutions, dataset.spatial.axes), ("temporal_resolution", query.temporal_resolution, dataset.temporal.resolutions, dataset.temporal.axes)):
        if requested is None: continue
        low, high, unit = requested
        if low < 0 or low > high: raise ValueError("Invalid resolution range")
        normalized_range = [resolution(high if low == 0 else low, unit), resolution(high, unit)]
        if low == 0 and normalized_range[0]["status"] == "normalized": normalized_range[0]["value"] = 0.0
        if any(v["status"] != "normalized" for v in normalized_range) or normalized_range[0]["unit"] != normalized_range[1]["unit"]: raise ValueError("Unsupported resolution unit")
        wanted_unit = normalized_range[0]["unit"]; lo, hi = [v["value"] for v in normalized_range]
        vals = [resolution(v) for v in _values(claims)] + [resolution(a.step, a.unit, axis_step=True) for a in axes if a.step is not None]
        comparable = [v["value"] for v in vals if v["status"] == "normalized" and v["unit"] == wanted_unit]
        incomplete = any(c.status.value in {"invalid", "unknown"} and c.value is not None for c in claims) or any(v["status"] != "normalized" or v.get("unit") != wanted_unit for v in vals)
        if comparable and not any(lo <= x <= hi for x in comparable) and not incomplete: return None
        reasons[key] = "confirmed" if comparable and not incomplete and all(lo <= x <= hi for x in comparable) else "possible" if any(lo <= x <= hi for x in comparable) else "unknown"
    if query.vertical:
        kind, low, high, unit = query.vertical
        if low > high: raise ValueError("Invalid vertical range")
        matches = []; unknown = False
        axes = dataset.vertical + [axis for var in dataset.variables for axis in var.vertical]
        for axis in axes:
            info = vertical_kind(axis)
            if info["kind"] != kind or info["certainty"] != "confirmed": unknown = True; continue
            coords = axis.values or axis.extent or []
            try:
                vals = [convert_coordinate(v, axis.unit, unit) for v in coords if v is not None]
                if vals: matches.append(min(vals) <= high and max(vals) >= low)
                else: unknown = True
            except (ValueError, TypeError, RuntimeError): unknown = True
        if matches and not any(matches) and not unknown: return None
        reasons["vertical"] = "possible" if any(matches) else "unknown"
    if query.classification:
        matches = [c for c in dataset.classifications if c.get("label") == query.classification]
        reasons["classification"] = "confirmed" if any(c.get("certainty") == "confirmed" for c in matches) else "possible" if matches else "unknown"
    if query.lifecycle:
        if query.lifecycle in {"retired", "not_retired"}:
            retirement = (dataset.extensions.get("provider_properties") or {}).get("admp_retired_date")
            try: status = "retired" if retirement and parse_time(retirement) <= datetime.now(timezone.utc) else "not_retired" if retirement else "unknown"
            except (TypeError, ValueError): status = "unknown"
        elif query.lifecycle in {"listed", "not_listed"}:
            status = dataset.catalogue_status.value
        else: raise ValueError("Unsupported catalogue lifecycle filter")
        if status != "unknown" and status != query.lifecycle: return None
        reasons["lifecycle"] = "confirmed" if status == query.lifecycle else "unknown"
    if query.access_method:
        methods = [str(x).casefold() for x in _values(dataset.access_methods)]
        reasons["access_method"] = "confirmed" if query.access_method.casefold() in methods else "unknown"
    # Dataset-wide temporal/resolution metadata is not proof that every selected
    # variable shares it. Until a variable-level intersection is established,
    # retain the candidate as possible rather than overstate certainty.
    if query.variable and reasons.get("variable") == "confirmed":
        for key in ("temporal", "spatial_resolution", "temporal_resolution"):
            if reasons.get(key) == "confirmed": reasons[key] = "possible"
    verdict = "unknown" if "unknown" in reasons.values() else "possible" if "possible" in reasons.values() else "confirmed"
    return {"provider": dataset.provider.identifier, "dataset_id": dataset.identifier, "match": verdict, "criteria": reasons}


def search(path: Path, query: Query, aliases: dict[str, str] | None = None) -> Iterator[dict]:
    if aliases is None:
        from dataskunk.explorer.enrichment.base import digest
        from dataskunk.explorer.normalization.science_audit import CF95
        alias_path = Path(".cache/enrichment") / (digest(CF95.encode()) + ".json")
        aliases = load_aliases(alias_path) if alias_path.exists() else {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            result = evaluate(Dataset.model_validate_json(line), query, aliases)
            if result is not None: yield result


def load_aliases(path: Path) -> dict[str, str]:
    """Read the pinned CF table cache, retaining alias mappings."""
    import xml.etree.ElementTree as ET
    import hashlib
    cache = json.loads(path.read_text(encoding="utf-8"))
    raw = bytes.fromhex(cache["body_hex"])
    if hashlib.sha256(raw).hexdigest() != cache["sha256"]: raise ValueError("Invalid CF vocabulary cache checksum")
    root = ET.fromstring(raw)
    return {alias.attrib["id"]: alias.findtext("entry_id") for alias in root.findall("alias") if alias.findtext("entry_id")}
