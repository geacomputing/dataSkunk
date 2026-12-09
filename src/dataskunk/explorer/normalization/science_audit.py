"""Reassess CF names and physical units across the normalized catalogue."""
from __future__ import annotations

import argparse
import json
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.enrichment.base import MetadataCache, digest
from dataskunk.explorer.enrichment.pilot import CF_TABLE, cf_check, load_cf
from dataskunk.explorer.normalization.science import unit_equivalence

CF95 = "https://cfconventions.org/Data/cf-standard-names/95/src/cf-standard-name-table.xml"


def parse_table(raw):
    root = ET.fromstring(raw)
    entries = {item.attrib["id"]: item.findtext("canonical_units") for item in root.findall("entry")}
    for alias in root.findall("alias"):
        target = alias.findtext("entry_id")
        if target in entries: entries[alias.attrib["id"]] = entries[target]
    return entries


def run(catalogue, cache_dir, output, offline=False):
    cache = MetadataCache(cache_dir, Path(".cache/stac"), offline=offline)
    table93 = load_cf(cache)
    raw95 = cache.read(CF95, fetch=True)
    table95 = parse_table(raw95) if raw95 else {}
    output.mkdir(parents=True, exist_ok=True)
    counts93, counts95, transitions, units, unknown_names, classification, mismatches = Counter(), Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    seen = set(); dataset_count = variable_count = 0
    result_path = output / "scientific_variable_audit.jsonl"
    with catalogue.open(encoding="utf-8") as source, result_path.open("w", encoding="utf-8") as target:
        for line in source:
            data = Dataset.model_validate_json(line); dataset_count += 1
            for label in {(entry["label"], entry["certainty"]) for entry in data.classifications}: classification[label] += 1
            for variable in data.variables:
                variable_count += 1
                names, unit_claims = {}, {}
                for claim in variable.standard_names:
                    if isinstance(claim.value, str): names.setdefault(claim.value, []).append(claim.provenance.model_dump(mode="json"))
                for claim in variable.units:
                    if isinstance(claim.value, str): unit_claims.setdefault(claim.value, []).append(claim.provenance.model_dump(mode="json"))
                name_results = []
                for name, provenance in names.items():
                    key = (data.provider.identifier, data.identifier, variable.identifier, name)
                    prior, current = cf_check(name, table93), cf_check(name, table95)
                    if key not in seen:
                        seen.add(key); counts93[prior["status"]] += 1; counts95[current["status"]] += 1; transitions[(prior["status"], current["status"])] += 1
                        if current["status"] in {"not_found", "invalid_syntax"}: unknown_names[name] += 1
                    checked_units = []
                    name_sources = {p.get("source") for p in provenance if p.get("source")}
                    for unit, unit_provenance in unit_claims.items():
                        unit_sources = {p.get("source") for p in unit_provenance if p.get("source")}
                        if not name_sources.intersection(unit_sources):
                            checked_units.append({"unit": unit, "provenance": unit_provenance, "status": "unknown", "reason": "name and unit have no common source"})
                            units["unknown"] += 1
                            continue
                        check = unit_equivalence(unit, current.get("canonical_units"), modifier=current.get("modifier"), cell_methods=variable.extensions.get("cell_methods"))
                        units[check["status"]] += 1
                        if check["status"] == "incompatible": mismatches[(name, unit, current.get("canonical_units"))] += 1
                        checked_units.append({"unit": unit, "provenance": unit_provenance, **check})
                    name_results.append({"name": name, "provenance": provenance, "cf93": prior, "cf95": current, "units": checked_units})
                target.write(json.dumps({"provider": data.provider.identifier, "dataset_id": data.identifier, "variable": variable.identifier, "names": name_results, "unit_claims": unit_claims, "vertical": [v.vertical_interpretation for v in variable.vertical]}, ensure_ascii=False) + "\n")
    marine_path = Path("reports/catalogue_harvest/cmems.jsonl")
    marine_comparison = {}
    if marine_path.is_file():
        from dataskunk.explorer.harvesting.catalogue_harvest import previous
        claims = set()
        for dataset_id, record in previous(marine_path).items():
            for claim in record.get("claims", []):
                if claim.get("field") == "cf_standard_names" and isinstance(claim.get("value"), str):
                    claims.add((dataset_id, claim.get("scope"), claim["value"]))
        old = Counter(); new = Counter(); change = Counter(); unmatched = Counter(); invalid = Counter()
        for _, _, name in claims:
            before, after = cf_check(name, table93)["status"], cf_check(name, table95)["status"]
            old[before] += 1; new[after] += 1; change[(before, after)] += 1
            if after in {"not_found", "invalid_syntax"}: unmatched[name] += 1
            if after == "invalid_syntax": invalid[name] += 1
        marine_comparison = {"claim_count": len(claims), "cf93": dict(old), "cf95": dict(new), "transitions": [{"from": a, "to": b, "count": n} for (a,b),n in sorted(change.items())], "unrecognized_names": unmatched.most_common(), "invalid_syntax_names": invalid.most_common()}
    result = {"dataset_count": dataset_count, "variable_count": variable_count, "distinct_standard_name_claims": len(seen), "cf93": dict(counts93), "cf95": dict(counts95), "transitions": [{"from": a, "to": b, "count": count} for (a,b), count in sorted(transitions.items())], "historical_marine_scope": marine_comparison, "unit_checks": dict(units), "unit_mismatches": [{"standard_name": name, "observed_unit": unit, "canonical_unit": canonical, "count": count} for (name,unit,canonical),count in mismatches.most_common()], "unrecognized_names": unknown_names.most_common(), "classifications": [{"label": label, "certainty": certainty, "datasets": count} for (label,certainty),count in sorted(classification.items())], "catalogue_sha256": digest(catalogue.read_bytes()), "tables": cache.sources, "retrieval_issues": cache.errors}
    (output / "scientific_audit_summary.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, default=Path("reports/catalogue_harvest/normalized_catalogue.jsonl"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/enrichment"))
    parser.add_argument("--output", type=Path, default=Path("reports/explorer_core"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    result = run(args.catalogue, args.cache, args.output, args.offline)
    print(json.dumps({k:result[k] for k in ("dataset_count", "variable_count", "cf93", "cf95", "unit_checks")}, indent=2))


if __name__ == "__main__": main()
