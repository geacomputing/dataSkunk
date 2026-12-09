"""Provider-independent, three-valued metadata intersection queries."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

from shapely.geometry import box, shape
from shapely.ops import unary_union

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.normalization.science import angular_linear_range, axis_resolution, convert_coordinate, resolution, unit_equivalence, vertical_kind
from dataskunk.explorer.normalization.variable_semantics import comparable_unqualified, height_qualification_supported
from dataskunk.explorer.normalization.conditional_coverage import conditional_axis_time_possible, conditional_time_possible, same_constraint_rows_possible


@lru_cache(maxsize=256)
def _vertical_unit_valid(kind: str, unit: str) -> bool:
    expected = {"depth": "m", "height": "m", "altitude": "m", "pressure": "Pa", "model_level": "1"}
    return kind in expected and unit_equivalence(unit, expected[kind])["status"] == "equivalent"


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

    def __post_init__(self):
        if self.vertical is None: return
        if not isinstance(self.vertical, (tuple, list)) or len(self.vertical) != 4:
            raise ValueError("Vertical filter requires kind, minimum, maximum and unit")
        kind, low, high, unit = self.vertical
        if not isinstance(kind, str) or not isinstance(unit, str) or not _vertical_unit_valid(kind, unit):
            raise ValueError("Unsupported vertical coordinate kind or incompatible unit")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (low, high)) or low > high:
            raise ValueError("Invalid vertical range")


def spatial_box(bounds):
    west, south, east, north = bounds
    if not (-180 <= west <= 180 and -180 <= east <= 180 and -90 <= south <= north <= 90): raise ValueError("Invalid WGS84 bounding box")
    return box(west, south, east, north) if west <= east else unary_union([box(west, south, 180, north), box(-180, south, east, north)])


def parse_time(value, *, allow_naive=True):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None and not allow_naive:
        raise ValueError("Source timestamp has no timezone")
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _values(claims):
    return [c.value for c in claims if c.value is not None and c.status.value == "valid" and not c.conflict]


def _bbox_values(value):
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], list): value = value[0]
    return value if isinstance(value, list) and len(value) == 4 else None


def _overlap_despite_temporal_conflict(dataset, start, end):
    """Use unanimous overlap as a hint without resolving contradictory claims."""
    claims = dataset.temporal.extents + dataset.claims.get("temporal_start", []) + dataset.claims.get("temporal_end", [])
    if not any(claim.conflict for claim in claims): return False
    if any(claim.value is not None and claim.status.value != "valid" for claim in claims): return False
    extents = []
    try:
        for claim in dataset.temporal.extents:
            if claim.value is None: continue
            value = claim.value
            if isinstance(value,list) and len(value)==1 and isinstance(value[0],list): value=value[0]
            if not isinstance(value,list) or len(value)!=2 or not all(value): return False
            s,e=(parse_time(x,allow_naive=False) for x in value)
            if s>e or s>end or e<start:return False
            extents.append((s,e))
        if len(set(extents)) < 2: return False
        for name in ('temporal_start','temporal_end'):
            for claim in dataset.claims.get(name,[]):
                if claim.value is None: continue
                value=parse_time(claim.value,allow_naive=False)
                if name=='temporal_start' and value>end or name=='temporal_end' and value<start:return False
        return True
    except (ValueError,TypeError):return False


def _evaluate_dataset(dataset: Dataset, query: Query, aliases: dict[str, str] | None = None, *, resolution_bbox=None) -> dict | None:
    """Return a result for matches or unknowns; None only for a proven non-match."""
    reasons = {}; details = {}; aliases = aliases or {}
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
        tested = []; spatial_unknown = any((c.status.value in {"invalid", "unknown"} or c.conflict) and c.value is not None for c in dataset.spatial.bounding_boxes + dataset.spatial.geometries)
        for value in _values(dataset.spatial.bounding_boxes):
            try:
                bounds = _bbox_values(value)
                # A zero-width envelope may be a valid point/line or a provider
                # placeholder. Without an independently usable footprint it
                # cannot establish exclusion from a region.
                if bounds and (bounds[0] == bounds[2] or bounds[1] == bounds[3]): spatial_unknown = True
                elif bounds: tested.append(spatial_box(bounds).intersects(target))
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
        comparisons = ["unknown"] if any((c.status.value in {"invalid", "unknown"} or c.conflict) and c.value is not None for c in temporal_claims) else []
        for start, end in intervals:
            try:
                s, e = parse_time(start, allow_naive=False) if start else None, parse_time(end, allow_naive=False) if end else None
                if s and e and s > e:
                    comparisons.append("unknown"); continue
                if (s and s > qe) or (e and e < qs): comparisons.append("no")
                elif s and e: comparisons.append("yes")
                else: comparisons.append("unknown")
            except (ValueError, TypeError): comparisons.append("unknown")
        if comparisons and all(v == "no" for v in comparisons): return None
        reasons["temporal"] = "confirmed" if comparisons and all(v == "yes" for v in comparisons) else "possible" if "yes" in comparisons else "unknown"
        if reasons["temporal"] == "unknown" and _overlap_despite_temporal_conflict(dataset, qs, qe):
            reasons["temporal"] = "possible"
            details["temporal"] = {"conflict_policy":"all conflicting published intervals overlap this query; disagreement retained"}
    for key, requested, claims, axes in (("spatial_resolution", query.spatial_resolution, dataset.spatial.resolutions, dataset.spatial.axes), ("temporal_resolution", query.temporal_resolution, dataset.temporal.resolutions, dataset.temporal.axes)):
        if requested is None: continue
        low, high, unit = requested
        if low < 0 or low > high: raise ValueError("Invalid resolution range")
        normalized_range = [resolution(high if low == 0 else low, unit), resolution(high, unit)]
        if low == 0 and normalized_range[0]["status"] == "normalized": normalized_range[0]["value"] = 0.0
        if any(v["status"] != "normalized" for v in normalized_range) or normalized_range[0]["unit"] != normalized_range[1]["unit"]: raise ValueError("Unsupported resolution unit")
        wanted_unit = normalized_range[0]["unit"]; lo, hi = [v["value"] for v in normalized_range]
        vals = [resolution(v) for v in _values(claims)] + [axis_resolution(a) for a in axes if a.step is not None]
        comparable = [v["value"] for v in vals if v["status"] == "normalized" and v["unit"] == wanted_unit]
        incomplete = any((c.status.value in {"invalid", "unknown"} or c.conflict) and c.value is not None for c in claims) or any(v["status"] != "normalized" or v.get("unit") != wanted_unit for v in vals)
        approximate = []
        if key == "spatial_resolution" and wanted_unit == "m":
            bounds = resolution_bbox or next((_bbox_values(c.value) for c in dataset.spatial.bounding_boxes if c.status.value == "valid" and not c.conflict and _bbox_values(c.value)), None)
            if bounds:
                approximate = [r for axis in axes if (r := angular_linear_range(axis, bounds)) is not None]
        if any(low_value <= hi and high_value >= lo for low_value, high_value in approximate):
            reasons[key] = "possible"
            continue
        derived = any(v.get("unit_origin") == "derived" for v in vals)
        conditional = any(c.semantic_validation.get("conditional_nominal") for c in claims)
        if comparable and not any(lo <= x <= hi for x in comparable) and not incomplete and not derived and not conditional: return None
        reasons[key] = "confirmed" if comparable and not incomplete and not derived and not conditional and all(lo <= x <= hi for x in comparable) else "possible" if any(lo <= x <= hi for x in comparable) else "unknown"
    if query.vertical:
        kind, low, high, unit = query.vertical
        if low > high: raise ValueError("Invalid vertical range")
        matches = []; unknown = False; intersections = []; nearest = []
        axes = dataset.vertical + [axis for var in dataset.variables for axis in var.vertical]
        for axis in axes:
            info = vertical_kind(axis)
            if info["kind"] != kind or info["certainty"] != "confirmed": unknown = True; continue
            request_options = axis.extensions.get("request_option_only") is True
            if request_options: unknown = True  # other valid request combinations may exist
            coords = axis.values or axis.extent or []
            try:
                vals = [convert_coordinate(v, axis.unit, unit) for v in coords if v is not None]
                if any(not math.isfinite(value) for value in vals): unknown = True; continue
                if vals:
                    exact = axis.values is not None and any(low <= value <= high for value in vals)
                    overlap = exact if request_options else min(vals) <= high and max(vals) >= low
                    matches.append(overlap)
                    if overlap:
                        intersections.append("request_option" if request_options else "sampled_level" if exact else "extent_overlap")
                        if axis.values is not None and low == high:
                            value = min(vals, key=lambda x: abs(x - low))
                            nearest.append({"value": value, "unit": unit, "distance": abs(value - low), "provenance": axis.provenance.model_dump(mode="json")})
                else: unknown = True
            except (ValueError, TypeError, RuntimeError): unknown = True
        if matches and not any(matches) and not unknown: return None
        reasons["vertical"] = "possible" if any(matches) else "unknown"
        if intersections:
            details["vertical"] = {"intersection": "sampled_level" if "sampled_level" in intersections else "request_option" if "request_option" in intersections else "extent_overlap",
                                   "availability": "not verified", "interpolation": "not established"}
            if nearest: details["vertical"]["nearest_published_levels"] = nearest
    if query.classification:
        classification = {"profile": "vertical_profile", "station": "fixed_station", "satellite": "satellite_observation", "in_situ": "in_situ_measurement", "model": "numerical_model"}.get(query.classification, query.classification)
        matches = [c for c in dataset.classifications if c.get("label") == classification and c.get("status") != "superseded"]
        reasons["classification"] = "confirmed" if any(c.get("certainty") == "confirmed" for c in matches) else "possible" if matches else "unknown"
    if query.lifecycle:
        if query.lifecycle in {"retired", "not_retired"}:
            retirement = (dataset.extensions.get("provider_properties") or {}).get("admp_retired_date")
            try: status = "retired" if retirement and parse_time(retirement, allow_naive=False) <= datetime.now(timezone.utc) else "not_retired" if retirement else "unknown"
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
    result = {"provider": dataset.provider.identifier, "dataset_id": dataset.identifier, "match": verdict, "criteria": reasons}
    if details: result["details"] = details
    return result


def evaluate(dataset: Dataset, query: Query, aliases: dict[str, str] | None = None) -> dict | None:
    """Evaluate variable-bound conjunctions against one variable at a time.

    Dataset-wide coverage is a fallback hint, not proof about a variable.
    Variable inventories are not assumed complete.
    """
    if not query.variable:
        return _evaluate_dataset(dataset, query, aliases)
    aliases = aliases or {}

    def canon(value):
        value = str(value)
        return aliases.get(value, value).casefold()

    wanted = canon(query.variable)
    variables = []
    for variable in dataset.variables:
        if canon(variable.identifier) == wanted:
            variables.append((variable, "confirmed", "identifier"))
            continue
        provider_alias = any(isinstance(item, dict) and item.get("relation") == "parameter_identity" and item.get("status") == "valid"
                             and item.get("provenance", {}).get("source") and item.get("provenance", {}).get("checksum")
                             and canon(item.get("value")) == wanted for item in variable.extensions.get("semantic_aliases", []))
        if provider_alias:
            variables.append((variable, "confirmed", "provider_parameter_alias"))
            continue
        claims = [claim for claim in variable.standard_names if claim.value is not None
                  and claim.status.value not in {"invalid", "missing", "not_applicable"}
                  and canon(claim.value) == wanted]
        if claims:
            validated = (any(claim.status.value == "valid" and claim.semantic_validation.get("status") == "valid" and not claim.conflict for claim in claims)
                         and not any(claim.conflict for claim in variable.standard_names))
            qualifier_ok = comparable_unqualified(variable, query.variable)
            height_ok = height_qualification_supported(variable)
            conditional = any(claim.status.value == "unknown" and claim.semantic_validation.get("status") == "valid" and claim.semantic_validation.get("conditional_encoding") and not claim.conflict for claim in claims)
            basis = "statistical_qualifier_unresolved" if not qualifier_ok else "height_qualifier_unresolved" if not height_ok else "validated_cf_name" if validated else "conditional_eccodes_cf_name" if conditional else "unvalidated_cf_name"
            state = "confirmed" if validated and qualifier_ok and height_ok else "possible" if conditional and qualifier_ok and height_ok else "unknown"
            variables.append((variable, state, basis))
    fields = ("bbox", "geometry", "temporal", "spatial_resolution", "temporal_resolution", "vertical", "classification", "lifecycle", "access_method")
    groups = [("spatial", ("bbox", "geometry")), ("temporal", ("temporal",)),
              ("spatial_resolution", ("spatial_resolution",)), ("temporal_resolution", ("temporal_resolution",)),
              ("vertical", ("vertical",)), ("classification", ("classification",)),
              ("lifecycle", ("lifecycle",)), ("access_method", ("access_method",))]
    matches = []
    for variable, variable_status, basis in variables or [(None, "unknown", "unlisted")]:
        reasons = {"variable": variable_status}
        evidence = {"variable": {"scope": "variable", "identifier": variable.identifier, "basis": basis} if variable else {"scope": "unknown"}}
        if variable:
            if basis == "provider_parameter_alias":
                evidence["variable"]["provenance"] = [item["provenance"] for item in variable.extensions.get("semantic_aliases", []) if item.get("status") == "valid" and canon(item.get("value")) == wanted]
            else:
                provenance = variable.identifier_provenance if basis == "identifier" else [claim.provenance for claim in variable.standard_names if claim.value is not None and canon(claim.value) == wanted]
                evidence["variable"]["provenance"] = [item.model_dump(mode="json") for item in provenance]
                if basis == "conditional_eccodes_cf_name":
                    evidence["variable"]["conditions"] = [claim.semantic_validation for claim in variable.standard_names if claim.value is not None and canon(claim.value) == wanted and claim.semantic_validation.get("conditional_encoding")]
        excluded = False
        for label, names in groups:
            if not any(getattr(query, name) is not None for name in names):
                continue
            scoped = False
            data = dataset
            if variable is not None:
                spatial, temporal = variable.spatial, variable.temporal
                if label == "spatial": scoped = bool(spatial.bounding_boxes or spatial.geometries)
                elif label == "spatial_resolution": scoped = bool(spatial.resolutions or spatial.axes)
                elif label == "temporal": scoped = bool(temporal.extents)
                elif label == "temporal_resolution": scoped = bool(temporal.resolutions or temporal.axes)
                elif label == "vertical": scoped = bool(variable.vertical)
                data = data.model_copy(update={"variables": [variable]})
                if scoped and label in {"spatial", "spatial_resolution"}:
                    data = data.model_copy(update={"spatial": spatial})
                elif scoped and label in {"temporal", "temporal_resolution"}:
                    claims = dict(data.claims)
                    if label == "temporal":
                        claims.pop("temporal_start", None)
                        claims.pop("temporal_end", None)
                    data = data.model_copy(update={"temporal": temporal, "claims": claims})
                elif scoped and label == "vertical":
                    data = data.model_copy(update={"vertical": []})
            only = {name: None for name in fields}
            only.update({name: getattr(query, name) for name in names})
            only["variable"] = None
            partial = _evaluate_dataset(data, replace(query, **only), aliases, resolution_bbox=query.bbox)
            dataset_criterion = label in {"classification", "lifecycle", "access_method"}
            if partial is None:
                if scoped or (dataset_criterion and variable is not None):
                    excluded = True
                    break
                reasons[label] = "unknown"
            else:
                verdict = partial["criteria"][label]
                if not scoped and not dataset_criterion and verdict == "confirmed":
                    verdict = "possible"
                if label == "temporal_resolution" and scoped and query.temporal and variable is not None and verdict == "possible":
                    has_rows = any(c.semantic_validation.get("conditional_nominal") and c.semantic_validation.get("constraint_rows") for c in variable.temporal.resolutions)
                    if has_rows and conditional_time_possible(variable.temporal.resolutions, query.temporal) is not True:
                        verdict = "unknown"
                if label == "vertical" and scoped and query.temporal and variable is not None and verdict == "possible":
                    has_rows = any(axis.extensions.get("request_option_only") and axis.extensions.get("constraint_rows") for axis in variable.vertical)
                    if has_rows and conditional_axis_time_possible(variable.vertical, query.vertical, query.temporal) is not True:
                        verdict = "unknown"
                reasons[label] = verdict
            evidence[label] = {"scope": "variable" if scoped else "dataset", "identifier": variable.identifier if scoped else dataset.identifier}
            if partial and label in partial.get("details", {}): evidence[label].update(partial["details"][label])
            if scoped:
                if label == "spatial":
                    evidence_items = variable.spatial.bounding_boxes + variable.spatial.geometries
                elif label == "spatial_resolution":
                    evidence_items = variable.spatial.resolutions + variable.spatial.axes
                elif label == "temporal":
                    evidence_items = variable.temporal.extents
                elif label == "temporal_resolution":
                    evidence_items = variable.temporal.resolutions + variable.temporal.axes
                    evidence[label]["conditional_claims"] = [c.semantic_validation for c in variable.temporal.resolutions if c.semantic_validation.get("conditional_nominal")]
                else:
                    evidence_items = variable.vertical
                    evidence[label]["conditional_axes"] = [axis.extensions for axis in variable.vertical if axis.extensions.get("request_option_only")]
                evidence[label]["provenance"] = [item.provenance.model_dump(mode="json") for item in evidence_items]
        if not excluded:
            if variable is not None and query.temporal_resolution and query.vertical and reasons.get("temporal_resolution") == reasons.get("vertical") == "possible":
                compatible = same_constraint_rows_possible(variable.temporal.resolutions, variable.vertical, query.temporal_resolution, query.vertical, query.temporal)
                if compatible is False:
                    reasons["temporal_resolution"] = reasons["vertical"] = "unknown"
                    evidence["vertical"]["reason"] = "conditional cadence and level lack a common request row"
            verdict = "unknown" if "unknown" in reasons.values() else "possible" if "possible" in reasons.values() else "confirmed"
            matches.append({"match": verdict, "criteria": reasons, "evidence": evidence, "variable": variable.identifier if variable else None})
    if not matches:
        if dataset.extensions.get("variable_inventory_complete") is True and all(state == "confirmed" for _, state, _ in variables):
            return None
        # A partial inventory can omit another variable with the requested CF
        # name. Do not turn failure of the listed candidates into absence.
        return {"provider": dataset.provider.identifier, "dataset_id": dataset.identifier,
                "match": "unknown", "criteria": {"variable": "unknown"},
                "evidence": {"variable": {"scope": "dataset", "reason": "variable inventory is not known to be complete"}},
                "variable_matches": []}
    order = {"confirmed": 0, "possible": 1, "unknown": 2}
    best = min(matches, key=lambda match: order[match["match"]])
    return {"provider": dataset.provider.identifier, "dataset_id": dataset.identifier,
            "match": best["match"], "criteria": best["criteria"], "evidence": best["evidence"],
            "variable_matches": matches}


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


def rank_candidate(result: dict) -> tuple:
    """Explainable deterministic ordering; never alter match or criteria."""
    criteria = result.get("criteria") or {}
    evidence = result.get("evidence") or {}
    variable = criteria.get("variable")
    known = sum(value in {"confirmed", "possible"} for value in criteria.values())
    confirmed = sum(value == "confirmed" for value in criteria.values())
    provenance = sum(bool(item.get("provenance")) for item in evidence.values() if isinstance(item, dict))
    return (0 if variable == "confirmed" else 1 if variable == "possible" else 2,
            -known, -confirmed, -provenance, result.get("provider", ""), result.get("dataset_id", ""))


def search_ranked(path: Path, query: Query, aliases: dict[str, str] | None = None) -> Iterator[dict]:
    """Rank all returned candidates, including unresolved ones, without promotion."""
    yield from sorted(search(path, query, aliases), key=rank_candidate)


def search_projected(source: Path, projection: Path, query: Query, aliases: dict[str, str] | None = None) -> Iterator[dict]:
    """Search a projection only after verifying both files against its manifest."""
    from dataskunk.explorer.discovery.projection import verify_fresh
    if not verify_fresh(source, projection):
        raise ValueError("Missing, stale or corrupt projection manifest")
    yield from search(projection, query, aliases)


def load_aliases(path: Path) -> dict[str, str]:
    """Read the pinned CF table cache, retaining alias mappings."""
    import xml.etree.ElementTree as ET
    import hashlib
    cache = json.loads(path.read_text(encoding="utf-8"))
    raw = bytes.fromhex(cache["body_hex"])
    if hashlib.sha256(raw).hexdigest() != cache["sha256"]: raise ValueError("Invalid CF vocabulary cache checksum")
    root = ET.fromstring(raw)
    return {alias.attrib["id"]: alias.findtext("entry_id") for alias in root.findall("alias") if alias.findtext("entry_id")}
