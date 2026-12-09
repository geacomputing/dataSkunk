"""Loss-aware publication of completed enrichment candidates for discovery."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.discovery.query import parse_time
from dataskunk.explorer.normalization.science import unit_equivalence
from dataskunk.explorer.sync.store import SnapshotStore, canonical

SCALAR_FIELDS = {"identifier", "title", "temporal_start", "temporal_end", "temporal_extent", "bounding_box", "geometry", "crs", "grid_type", "temporal_resolution", "vertical_units", "variable_units", "cf_standard_names"}
UNIT_FIELDS = {"variable_units", "vertical_units"}


def _key(value):
    if hasattr(value, "model_dump"): value = value.model_dump(mode="json")
    return canonical(value)


def _extend(target, incoming):
    known = {_key(value) for value in target}
    for value in incoming:
        key = _key(value)
        if key not in known:
            target.append(copy.deepcopy(value))
            known.add(key)


def _merge_spatial(target, incoming):
    for field in ("bounding_boxes", "geometries", "crs", "resolutions", "grid_types", "axes"):
        _extend(getattr(target, field), getattr(incoming, field))


def _merge_temporal(target, incoming):
    for field in ("extents", "resolutions", "axes"):
        _extend(getattr(target, field), getattr(incoming, field))


def _equivalent(field, left, right, aliases):
    if left == right: return True
    if isinstance(left, (int, float)) and not isinstance(left, bool) and isinstance(right, (int, float)) and not isinstance(right, bool):
        return math.isclose(left, right, rel_tol=1e-8, abs_tol=1e-10)
    if field in {"bounding_box", "temporal_extent"}:
        def unwrap(value):
            while isinstance(value, list) and len(value) == 1 and isinstance(value[0], list): value = value[0]
            return value
        left, right = unwrap(left), unwrap(right)
        if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
            if field == "bounding_box" and len(left) == 4:
                try: return all(math.isclose(float(a), float(b), rel_tol=1e-8, abs_tol=1e-10) for a, b in zip(left, right))
                except (TypeError, ValueError): return False
            if field == "temporal_extent" and len(left) == 2:
                try:
                    return all(a == b if a is None or b is None else parse_time(a, allow_naive=False) == parse_time(b, allow_naive=False) for a, b in zip(left, right))
                except (TypeError, ValueError): return False
    if field == "crs":
        try:
            from pyproj import CRS
            return CRS.from_user_input(left).equals(CRS.from_user_input(right))
        except Exception:
            return False
    if field in UNIT_FIELDS and isinstance(left, str) and isinstance(right, str):
        return unit_equivalence(left, right)["status"] == "equivalent"
    if field == "cf_standard_names" and isinstance(left, str) and isinstance(right, str):
        return aliases.get(left, left) == aliases.get(right, right)
    if field in {"temporal_start", "temporal_end"}:
        try: return parse_time(left, allow_naive=False) == parse_time(right, allow_naive=False)
        except (ValueError, TypeError): return False
    return False


def _flag_differences(field, claims, aliases, *, variable_scope=None):
    """Keep disagreeing claims and mark them unresolved, never select a winner."""
    conflicts = []
    valid = [claim for claim in claims if claim.status.value == "valid" and claim.value is not None]
    for index, left in enumerate(valid):
        for right in valid[index + 1:]:
            left_scope, right_scope = left.provenance.scope, right.provenance.scope
            if variable_scope is None and left_scope != right_scope: continue
            # Dataset-scoped variable metadata may contain many variables.
            if variable_scope is None and field in {"variable_units", "cf_standard_names"} and not left_scope.startswith("variable:"):
                continue
            if _equivalent(field, left.value, right.value, aliases): continue
            left.conflict = right.conflict = True
            pairs = sorted(((left.value, left.provenance.source), (right.value, right.provenance.source)), key=canonical)
            conflicts.append({"field": field, "scope": variable_scope or left_scope, "status": "unresolved",
                              "values": [pair[0] for pair in pairs], "sources": [pair[1] for pair in pairs]})
    # Multiple claims can repeat the same disagreement from several extractors.
    unique = {}
    for conflict in conflicts: unique.setdefault(canonical(conflict), conflict)
    return list(unique.values())


def reconcile(previous: Dataset, candidate: Dataset, *, result_hash: str, aliases=None) -> Dataset:
    """Combine query-relevant evidence while retaining both source records."""
    if previous.identifier != candidate.identifier or previous.provider.identifier != candidate.provider.identifier:
        raise ValueError("Cannot reconcile different datasets")
    aliases = aliases or {}
    merged = previous.model_copy(deep=True)
    for field in ("versions", "access_methods", "request_constraints", "vertical", "availability_evidence", "catalogue_status_evidence", "service_metadata_evidence"):
        _extend(getattr(merged, field), getattr(candidate, field))
    _merge_spatial(merged.spatial, candidate.spatial)
    _merge_temporal(merged.temporal, candidate.temporal)
    status_conflicts = []
    candidate_statuses = {}
    for field in ("availability", "catalogue_status", "service_metadata_status", "service_availability"):
        old, new = getattr(merged, field), getattr(candidate, field)
        if old != new:
            candidate_statuses[field] = new.value
            if old.value != "unknown" and new.value != "unknown":
                status_conflicts.append({"field": field, "scope": "dataset", "status": "unresolved", "values": [old.value, new.value], "sources": []})
                setattr(merged, field, type(old)("unknown"))
    if candidate.declared_retirement != previous.declared_retirement and candidate.declared_retirement is not None:
        candidate_statuses["declared_retirement"] = candidate.declared_retirement
        if previous.declared_retirement is not None:
            status_conflicts.append({"field": "declared_retirement", "scope": "dataset", "status": "unresolved", "values": [previous.declared_retirement, candidate.declared_retirement], "sources": []})
            merged.declared_retirement = None
    for field, claims in candidate.claims.items():
        _extend(merged.claims.setdefault(field, []), claims)
    _extend(merged.classifications, candidate.classifications)
    variables = {variable.identifier: variable for variable in merged.variables}
    for incoming in candidate.variables:
        variable = variables.get(incoming.identifier)
        if variable is None:
            merged.variables.append(incoming.model_copy(deep=True))
            variables[incoming.identifier] = merged.variables[-1]
            continue
        for field in ("identifier_provenance", "descriptions", "units", "standard_names", "vertical", "availability_evidence"):
            _extend(getattr(variable, field), getattr(incoming, field))
        if variable.availability != incoming.availability:
            variable.extensions.setdefault("incremental_candidate_availability", []).append({"result_sha256": result_hash, "value": incoming.availability.value})
            if variable.availability.value != "unknown" and incoming.availability.value != "unknown":
                status_conflicts.append({"field": "availability", "scope": "variable:" + variable.identifier, "status": "unresolved", "values": [variable.availability.value, incoming.availability.value], "sources": []})
                variable.availability = type(variable.availability)("unknown")
        _extend(variable.dimension_names, incoming.dimension_names)
        _merge_spatial(variable.spatial, incoming.spatial)
        _merge_temporal(variable.temporal, incoming.temporal)
        if incoming.unit_validation and incoming.unit_validation != variable.unit_validation:
            _extend(variable.extensions.setdefault("incremental_unit_validations", []), [incoming.unit_validation])
    if merged.product is None and candidate.product is not None:
        merged.product = candidate.product.model_copy(deep=True)
    elif merged.product and candidate.product and merged.product.identifier == candidate.product.identifier:
        for field, claims in candidate.product.claims.items():
            _extend(merged.product.claims.setdefault(field, []), claims)
    extra = {key: value for key, value in candidate.extensions.items() if key not in merged.extensions or merged.extensions[key] != value}
    variable_extra = {incoming.identifier: incoming.extensions for incoming in candidate.variables
                      if incoming.identifier in variables and incoming.extensions != {key: value for key, value in variables[incoming.identifier].extensions.items() if key not in {"incremental_unit_validations", "incremental_candidate_availability"}}}
    if extra or variable_extra or (merged.product and candidate.product and merged.product.identifier != candidate.product.identifier):
        merged.extensions.setdefault("incremental_candidate_extensions", []).append({"result_sha256": result_hash,
            "dataset": extra, "variables": variable_extra,
            "product": candidate.product.model_dump(mode="json") if candidate.product and merged.product and merged.product.identifier != candidate.product.identifier else None})
    if candidate_statuses:
        merged.extensions.setdefault("incremental_candidate_statuses", []).append({"result_sha256": result_hash, "values": candidate_statuses})
    conflicts = status_conflicts
    for field, claims in merged.claims.items():
        if field in SCALAR_FIELDS: conflicts.extend(_flag_differences(field, claims, aliases))
    for variable in merged.variables:
        conflicts.extend(_flag_differences("variable_units", variable.units, aliases, variable_scope="variable:" + variable.identifier))
        conflicts.extend(_flag_differences("cf_standard_names", variable.standard_names, aliases, variable_scope="variable:" + variable.identifier))
        for field, claims in (("bounding_box", variable.spatial.bounding_boxes), ("geometry", variable.spatial.geometries),
                              ("crs", variable.spatial.crs), ("temporal_extent", variable.temporal.extents),
                              ("temporal_resolution", variable.temporal.resolutions)):
            conflicts.extend(_flag_differences(field, claims, aliases, variable_scope="variable:" + variable.identifier))
    # Spatial/temporal query fields hold copies of claims from the generic map;
    # ensure unresolved conflicts also affect those queryable copies.
    for field, claims in (("bounding_box", merged.spatial.bounding_boxes), ("geometry", merged.spatial.geometries),
                          ("crs", merged.spatial.crs),
                          ("temporal_extent", merged.temporal.extents), ("temporal_resolution", merged.temporal.resolutions)):
        conflicts.extend(_flag_differences(field, claims, aliases))
    merged.extensions.setdefault("incremental_reconciliation", []).append({"result_sha256": result_hash, "policy": "preserve previous and candidate claims; flag unresolved differences"})
    if conflicts:
        unique = {canonical(conflict): conflict for conflict in conflicts}
        merged.extensions.setdefault("incremental_conflicts", []).extend(unique.values())
    return merged


def export_view(store_path: Path, output: Path, *, aliases=None):
    """Write a deterministic view; results stale against the head are not applied."""
    if store_path.resolve() == output.resolve(): raise ValueError("Output must not overwrite the snapshot store")
    store = SnapshotStore(store_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=".enriched-", suffix=".tmp", dir=output.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    applied = stale = records = 0
    try:
        head = store.latest()
        if not head: raise ValueError("No snapshot available")
        query = """SELECT r.provider,r.dataset_id,r.semantic_hash,o.body,q.state,q.revision,e.snapshot_id,e.result_hash,e.body
                   FROM snapshot_records r JOIN objects o ON o.hash=r.object_hash
                   LEFT JOIN enrichment_queue q ON q.provider=r.provider AND q.dataset_id=r.dataset_id
                   LEFT JOIN enrichment_results e ON e.provider=q.provider AND e.dataset_id=q.dataset_id AND e.revision=q.revision
                   WHERE r.snapshot_id=? ORDER BY r.provider,r.dataset_id"""
        with temporary.open("w", encoding="utf-8") as target:
            for provider, identifier, current_hash, body, state, revision, source_snapshot, result_hash, result_body in store.db.execute(query, (head,)):
                previous = Dataset.model_validate_json(body)
                if state == "done" and result_body:
                    origin = store.db.execute("SELECT semantic_hash FROM snapshot_records WHERE snapshot_id=? AND provider=? AND dataset_id=?", (source_snapshot, provider, identifier)).fetchone()
                    if not origin or origin[0] != current_hash:
                        stale += 1
                    else:
                        if hashlib.sha256(result_body.encode()).hexdigest() != result_hash: raise ValueError("Enrichment result checksum mismatch")
                        result = json.loads(result_body)
                        previous = reconcile(previous, Dataset.model_validate(result["normalized"]), result_hash=result_hash, aliases=aliases)
                        applied += 1
                target.write(previous.model_dump_json() + "\n")
                records += 1
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
        store.close()
    digest = hashlib.sha256()
    with output.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""): digest.update(chunk)
    return {"snapshot_id": head, "records": records, "applied": applied, "stale": stale,
            "output_sha256": digest.hexdigest(), "generated_at": datetime.now(timezone.utc).isoformat()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=Path(".cache/explorer_catalogue/snapshots.sqlite3"))
    parser.add_argument("--output", type=Path, default=Path("reports/catalogue_harvest/enriched_view.jsonl"))
    parser.add_argument("--aliases", type=Path, help="Checksum-verified cached CF alias table")
    args = parser.parse_args()
    alias_path = args.aliases
    if alias_path is None:
        from dataskunk.explorer.enrichment.base import digest
        from dataskunk.explorer.normalization.science_audit import CF95
        default = Path(".cache/enrichment") / (digest(CF95.encode()) + ".json")
        if default.exists(): alias_path = default
    if alias_path:
        from dataskunk.explorer.discovery.query import load_aliases
        aliases = load_aliases(alias_path)
        alias_checksum = json.loads(alias_path.read_bytes())["sha256"]
    else:
        aliases = {}
        alias_checksum = None
    result = export_view(args.store, args.output, aliases=aliases)
    result["cf_alias_table_sha256"] = alias_checksum
    manifest = args.output.with_suffix(args.output.suffix + ".manifest.json")
    temporary = manifest.with_suffix(manifest.suffix + ".tmp")
    temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    temporary.replace(manifest)
    print(json.dumps(result, indent=2))


if __name__ == "__main__": main()
