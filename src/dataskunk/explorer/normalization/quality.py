"""Independent presence, validity, consistency and metadata-usability metrics."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
import re
from urllib.parse import urlsplit

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.discovery.query import load_aliases, parse_time
from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.normalization.science import compare_values, unit_equivalence
from dataskunk.explorer.normalization.science_audit import CF95


def reconcile(conflict, aliases):
    field = conflict.get("field")
    detail = conflict.get("details") or {}
    left, right = detail.get("original"), detail.get("candidate")
    if field in {"license", "licence"} and isinstance(left, str) and isinstance(right, str):
        def spdx(value):
            parsed = urlsplit(value)
            if parsed.scheme:
                if parsed.scheme != 'https' or parsed.hostname != 'spdx.org' or parsed.query or parsed.fragment or parsed.username or parsed.password: return None
                match = re.fullmatch(r'/licenses/([A-Za-z0-9][A-Za-z0-9.+-]*?)(?:\.html)?/?', parsed.path)
                return match.group(1) if match else None
            return value if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.+-]*', value) else None
        a,b=spdx(left),spdx(right)
        return {"status":"equivalent" if a and a==b else "unknown", "policy":"preserve both; SPDX identifier/official URL comparison"}
    if field in {"temporal_start", "temporal_end"}:
        try: return {"status": "equivalent" if parse_time(left, allow_naive=False) == parse_time(right, allow_naive=False) else "conflict", "policy": "preserve both; do not select automatically"}
        except (ValueError, TypeError): return {"status": "unknown", "policy": "preserve both; manual review"}
    if field in {"variable_units", "vertical_units"} and isinstance(left, str) and isinstance(right, str):
        check = unit_equivalence(left, right)
        return {"status": "dimensionally_equivalent" if check["status"] == "equivalent" else "conflict" if check["status"] == "incompatible" else "unknown", "policy": "preserve both; equivalence does not imply identical values"}
    if field == "cf_standard_names" and isinstance(left, str) and isinstance(right, str):
        return {"status": "equivalent" if aliases.get(left, left) == aliases.get(right, right) else "unknown", "policy": "preserve both; aliases only"}
    return compare_values(left, right)


def run(catalogue, field_audit, conflicts_path, cache_dir, output):
    output.mkdir(parents=True, exist_ok=True)
    presence = defaultdict(Counter)
    with field_audit.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["provider"]
            # Compare exactly the same dataset-field observations on both
            # sides; an absent after assessment cannot count only in baseline.
            if row["before_status"] not in {"undetermined", "not_applicable", "not_assessed"} and row["before_present"] in {"True", "False"} and row["after_present"] in {"True", "False"}:
                presence[key]["before_denominator"] += 1
                presence[key]["before_present"] += int(row["before_present"] == "True")
                presence[key]["after_denominator"] += 1
                presence[key]["after_present"] += int(row["after_present"] == "True")
    aliases_path = cache_dir / (digest(CF95.encode()) + ".json")
    aliases = load_aliases(aliases_path) if aliases_path.exists() else {}
    semantic = Counter()
    with conflicts_path.open(encoding="utf-8") as source, (output / "semantic_conflicts.jsonl").open("w", encoding="utf-8") as target:
        for line in source:
            row = json.loads(line); result = reconcile(row, aliases); semantic[result["status"]] += 1
            target.write(json.dumps({**row, "semantic_review": result}, ensure_ascii=False) + "\n")
    dataset_metrics = defaultdict(Counter); variable_metrics = defaultdict(Counter); validity = defaultdict(Counter)
    with catalogue.open(encoding="utf-8") as source, (output / "dataset_quality.csv").open("w", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(target, fieldnames=["provider", "dataset_id", "metadata_search_readiness", "scientific_readiness", "actual_data_availability", "variables", "catalogue_status"])
        writer.writeheader()
        for line in source:
            data = Dataset.model_validate_json(line); provider = data.provider.identifier
            for claims in data.claims.values():
                for claim in claims: validity[provider][claim.status.value] += 1
            bbox = any(c.status.value == "valid" and c.value is not None for c in data.spatial.bounding_boxes)
            starts = any(c.status.value == "valid" and c.value for c in data.claims.get("temporal_start", []))
            ends = any(c.status.value == "valid" and c.value for c in data.claims.get("temporal_end", []))
            methods = any(c.status.value == "valid" and c.value for c in data.access_methods)
            ready = bool(data.variables and bbox and starts and ends and methods)
            status = "metadata_ready" if ready else "incomplete_or_unknown"
            dataset_metrics[provider][status] += 1
            has_conflict = any(claim.conflict for claims in data.claims.values() for claim in claims)
            scientifically_ready = ready and any(v.unit_validation.get("status") == "equivalent" and v.standard_names for v in data.variables)
            scientific_status = "requires_conflict_review" if has_conflict else "metadata_candidate" if scientifically_ready else "incomplete_or_unknown"
            dataset_metrics[provider]["scientific_" + scientific_status] += 1
            writer.writerow({"provider": provider, "dataset_id": data.identifier, "metadata_search_readiness": status, "scientific_readiness": scientific_status, "actual_data_availability": data.availability.value, "variables": len(data.variables), "catalogue_status": data.catalogue_status.value})
            for variable in data.variables:
                variable_metrics[provider]["total"] += 1
                if any(c.value is not None for c in variable.units): variable_metrics[provider]["unit_present"] += 1
                if any(c.value is not None for c in variable.standard_names): variable_metrics[provider]["cf_name_present"] += 1
                variable_metrics[provider]["unit_" + variable.unit_validation.get("status", "unknown")] += 1
    result = {"dataset_field_presence": {p: dict(c) for p,c in presence.items()}, "claim_validity": {p: dict(c) for p,c in validity.items()}, "semantic_conflicts": dict(semantic), "dataset_metadata_readiness": {p: dict(c) for p,c in dataset_metrics.items()}, "variable_metadata": {p: dict(c) for p,c in variable_metrics.items()}, "definition": "Presence, structural claim validity, semantic conflict checks and metadata search readiness are independent. Search readiness requires a variable, valid bounding box, start, end and access method. The more stringent scientific metadata candidate additionally requires a variable with a CF name and dimensionally equivalent unit, with no flagged conflicts. Neither measure asserts service or data availability. Variable unit checks compare only published units and applicable CF names."}
    (output / "quality_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, default=Path("reports/catalogue_harvest/normalized_catalogue.jsonl"))
    parser.add_argument("--fields", type=Path, default=Path("reports/catalogue_harvest/catalogue_field_audit.csv"))
    parser.add_argument("--conflicts", type=Path, default=Path("reports/catalogue_harvest/catalogue_conflicts.jsonl"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/enrichment"))
    parser.add_argument("--output", type=Path, default=Path("reports/explorer_core"))
    args = parser.parse_args()
    result = run(args.catalogue, args.fields, args.conflicts, args.cache, args.output)
    print(json.dumps({k:result[k] for k in ("semantic_conflicts", "dataset_metadata_readiness", "variable_metadata")}, indent=2))


if __name__ == "__main__": main()
