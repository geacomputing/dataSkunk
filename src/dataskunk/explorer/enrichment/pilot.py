"""Run the three-provider metadata enrichment pilot without downloading data."""
from __future__ import annotations

import argparse
import csv
import json
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pandas as pd

from dataskunk.explorer.audit.engine import COMMON, percent
from dataskunk.explorer.enrichment import ads, cds, cmems
from dataskunk.explorer.enrichment.base import MetadataCache, digest, now
from dataskunk.explorer.enrichment.strategies import strategy
from dataskunk.explorer.enrichment.registry import claims as registry_claims, load_registry
from dataskunk.explorer.enrichment.native_headers import enrich as native_header_claims

PILOTS = {
    "cds": "reanalysis-era5-single-levels",
    "ads": "cams-global-atmospheric-composition-forecasts",
    "cmems": "cmems_mod_med_phy-cur_anfc_4.2km-3D_PT1H-m_202611",
}
CF_TABLE = "https://cfconventions.org/Data/cf-standard-names/93/src/cf-standard-name-table.xml"


def load_cf(cache):
    raw = cache.read(CF_TABLE, fetch=True)
    if raw is None: return {}
    try:
        root = ET.fromstring(raw)
        result = {e.attrib["id"]: e.findtext("canonical_units") for e in root.findall("entry")}
        for alias in root.findall("alias"):
            target = alias.findtext("entry_id")
            if target in result: result[alias.attrib["id"]] = result[target]
        return result
    except ET.ParseError as error:
        cache.errors.append({"url": CF_TABLE, "error": str(error)})
        return {}


def cf_check(name, table):
    if not table: return {"status": "undetermined", "reason": "CF standard name table unavailable"}
    parts = name.split()
    modifiers = {"detection_minimum", "number_of_observations", "standard_error", "status_flag"}
    if not parts or len(parts) > 2 or (len(parts) == 2 and parts[1] not in modifiers):
        return {"status": "invalid_syntax", "unit_compatibility": "not evaluated"}
    base = parts[0]
    return {"status": "valid" if base in table else "not_found", "canonical_units": table.get(base), "modifier": parts[1] if len(parts) == 2 else None, "unit_compatibility": "not evaluated"}


def variable_conflict(claim, cube):
    if not claim["scope"].startswith("variable:"):
        return None
    name = claim["scope"].split(":", 1)[1]
    attrs = cube.get(name) or {}
    keys = {"variable_units": ("unit", "units"), "cf_standard_names": ("standardName", "standard_name"), "variable_descriptions": ("name", "description")}.get(claim["field"], ())
    existing = next((attrs[k] for k in keys if attrs.get(k) is not None), None)
    if isinstance(existing, str) and existing != claim["value"]:
        return {"original": existing, "candidate": claim["value"], "note": "Text differs; semantic equivalence not assessed"}
    return None


def scalar_conflict(claim, baseline):
    comparable = {"identifier", "title", "temporal_start", "temporal_end", "version", "crs", "grid_type", "spatial_resolution", "temporal_resolution"}
    if claim["field"] not in comparable or claim["scope"] != "dataset": return None
    original = json.loads(baseline.get(claim["field"], {}).get("provenance", "[]"))
    for evidence in original:
        value = evidence.get("value")
        if isinstance(value, (str, int, float)) and type(value) is type(claim["value"]) and value != claim["value"]:
            return {"original": value, "candidate": claim["value"], "note": "Text or number differs; equivalence not assessed"}
    return None


def run(report_path: Path, audit_path: Path, stac: Path, cache_dir: Path, output: Path, offline=False, selection=None, registry=None):
    start = time.perf_counter()
    cache = MetadataCache(cache_dir, stac, offline)
    report_bytes = report_path.read_bytes()
    inventory = json.loads(report_bytes)["datasets"]
    audit = pd.read_parquet(audit_path)
    table = load_cf(cache)
    registry_records, registry_checksum = load_registry(registry) if registry else ([], None)
    datasets, comparisons = [], []
    for provider, identifier in (selection if selection is not None else list(PILOTS.items())):
        matches = [d for d in inventory if d.get("service") == provider and d.get("identifier") == identifier]
        if len(matches) != 1: raise ValueError(f"Expected exactly one cached inventory record for {provider}/{identifier}, got {len(matches)}")
        item = matches[0]; url = item["source_url"]
        document = cache.json(url)
        if not isinstance(document, dict) or document.get("id") != identifier: raise ValueError(f"Cached dataset document unavailable or inconsistent: {url}")
        baseline = audit[(audit.provider == provider) & (audit.dataset_id == identifier)]
        if len(baseline) != len(COMMON) or set(baseline.field) != set(COMMON):
            raise ValueError(f"Missing or incompatible audit baseline for {identifier}; rerun metadata_audit.py")
        baseline_rows = {r["field"]: r for r in baseline.to_dict("records")}
        candidates = strategy(provider).enrich(document, url, cache)
        candidates.extend(native_header_claims(document, cache))
        candidates.extend(registry_claims(registry_records, provider, identifier))
        # Compare individual Zarr variable attributes against corresponding STAC attributes.
        cube = (document.get("properties") or {}).get("cube:variables") or {}
        for c in candidates:
            c["retrieval_timestamp"] = cache.sources.get(c["source_endpoint"], {}).get("retrieved_at")
            c["conflict_detail"] = variable_conflict(c, cube) or scalar_conflict(c, baseline_rows)
            c["conflict"] = c["conflict_detail"] is not None
            if c["field"] == "cf_standard_names": c["cf_validation"] = cf_check(c["value"], table)
        cf_results = []
        for var, attrs in cube.items():
            name = attrs.get("standardName") or attrs.get("standard_name") if isinstance(attrs, dict) else None
            if name: cf_results.append({"variable": var, "standard_name": name, **cf_check(name, table)})
        before_count = after_count = eligible = 0
        all_fields = list(COMMON) + sorted({c["field"] for c in candidates} - set(COMMON))
        for field in all_fields:
            base = baseline_rows.get(field)
            original_value = json.loads(base["provenance"]) if base else []
            before_status = base["status"] if base else "missing"
            field_candidates = [c for c in candidates if c["field"] == field]
            # Only dataset-wide explicit/derived evidence contributes to completeness.
            usable = [c for c in field_candidates if c["scope"] == "dataset" and c["validation_status"] == "explicit_valid" and not c["conflict"]]
            before_present = before_status in {"explicit_valid", "explicit_invalid", "derived"}
            after_present = before_present or bool(usable)
            if field in COMMON and before_status not in {"undetermined", "not_applicable"}:
                eligible += 1; before_count += int(before_present); after_count += int(after_present)
            for c in field_candidates or [None]:
                comparisons.append({"provider": provider, "dataset_id": identifier, "field": field, "before_status": before_status, "before_present": before_present, "after_present": after_present, "original_value": json.dumps(original_value, ensure_ascii=False), "enriched_value": json.dumps(c["value"], ensure_ascii=False) if c else "", "source_endpoint": c["source_endpoint"] if c else "", "extraction_method": c["extraction_method"] if c else "", "retrieval_timestamp": c["retrieval_timestamp"] if c else None, "validation_status": c["validation_status"] if c else "", "value_origin": c["value_origin"] if c else "", "scope": c["scope"] if c else "", "conflict": c["conflict"] if c else False, "conflict_detail": json.dumps(c["conflict_detail"], ensure_ascii=False) if c and c["conflict_detail"] else ""})
        datasets.append({"provider": provider, "identifier": identifier, "source_url": url, "baseline": baseline_rows, "candidates": candidates, "cf_standard_name_checks": cf_results, "completeness": {"eligible_fields": eligible, "before_present": before_count, "after_present": after_count, "before_percent": percent(before_count, eligible), "after_percent": percent(after_count, eligible)}})
    output.mkdir(parents=True, exist_ok=True)
    with (output / "pilot_comparison.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(comparisons[0])); writer.writeheader(); writer.writerows(comparisons)
    code = [Path(__file__), Path(cds.__file__), Path(ads.__file__), Path(cmems.__file__), Path(__file__).with_name("base.py"), Path(__file__).parents[1] / "providers" / "extraction.py", Path(__file__).parents[1] / "audit" / "engine.py"]
    inputs = {str(report_path): digest(report_bytes), str(audit_path): digest(audit_path.read_bytes())}
    if registry: inputs[str(registry)] = registry_checksum
    inputs.update({str(path): digest(path.read_bytes()) for path in code})
    previous_path = output / "enriched_metadata.json"
    previous_runs = []
    if previous_path.exists():
        previous = json.loads(previous_path.read_bytes())
        previous_runs = previous.get("previous_runs", []) + [{key: previous.get(key) for key in ("executed_at_utc", "mode", "api_requests", "execution_seconds", "cache_size_bytes")}]
    data = {"version": "0.1.0", "executed_at_utc": now(), "mode": "offline" if offline else "online", "inputs": inputs, "sources": cache.sources, "errors": cache.errors, "api_requests": cache.requests, "execution_seconds": round(time.perf_counter() - start, 3), "cache_size_bytes": sum(p.stat().st_size for p in cache_dir.glob("*.json")) if cache_dir.exists() else 0, "previous_runs": previous_runs, "datasets": datasets}
    (output / "enriched_metadata.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# Metadata enrichment pilot", "", f"Executed: {data['executed_at_utc']} ({data['mode']}); network requests: {data['api_requests']}; duration: {data['execution_seconds']} s; enrichment cache: {data['cache_size_bytes']} bytes.", "", "| Provider | Cached dataset identifier | Baseline | Enriched |", "|---|---|---:|---:|"]
    for d in datasets:
        c = d["completeness"]; lines.append(f"| {d['provider']} | {d['identifier']} | {c['before_present']}/{c['eligible_fields']} ({c['before_percent']}%) | {c['after_present']}/{c['eligible_fields']} ({c['after_percent']}%) |")
    lines += ["", "Completeness follows the audit's presence denominator, excluding undetermined and not-applicable fields. Product-wide and request-option claims remain scoped and do not establish dataset-wide completeness. Invalid original values count as present; validity is separate. Lists, CF names and units may be incomplete even where a field is present.", "", "## Results and gaps", ""]
    for d in datasets:
        provider_rows = [r for r in comparisons if r["provider"] == d["provider"]]
        missing = sorted({r["field"] for r in provider_rows if r["field"] in COMMON and not r["after_present"]})
        conflicts = [r for r in provider_rows if r["conflict"]]
        lines += [f"- {d['provider'].upper()}: {len(d['candidates'])} source claims; remaining fields without confirmed dataset-wide presence: {', '.join(missing)}; text conflicts: {len(conflicts)}."]
        for conflict in conflicts:
            lines.append(f"  - {conflict['field']} ({conflict['scope']}): {conflict['conflict_detail']}")
        for claim in d["candidates"]:
            if claim.get("cf_validation", {}).get("status") == "not_found":
                lines.append(f"  - CF table 93 does not contain `{claim['value']}` ({claim['scope']}); review the source attribute.")
    lines += ["", "## Source interpretation and scaling", "", "CDS/ADS grouped form variables and request options are available without submitting a request; selections and constraint combinations must not be interpreted as native data resolution or universal availability. CMEMS product metadata describes the entire product and is retained as product-scoped evidence; explicit asset coordinates permit a derived range of vertical spacings. The linked product manual is cached; where `pdftotext` is available, matching lines are retained as product-scoped observations requiring review. Zarr consolidated metadata is requested only as `.zmetadata`, never chunks. Native NetCDF headers were not fetched: the native asset is a directory and an individual file cannot safely be assumed without a data listing. The installed Copernicus Marine Toolbox `describe` function accepts product and dataset IDs and returns parsed catalogue metadata; this pilot uses the official STAC records directly and does not invoke Toolbox, whose internal requests would need separately instrumented caching.", "", "CF table version 93 verifies standard-name membership where available. Unit equivalence requires UDUNITS and is not claimed. A label is not a CF standard name or a variable description. Keep conflicting claims and their scopes, parse provider-specific forms and product-level evidence separately, and verify versioned source metadata before scaling.", "", "Cached response timestamps, checksums, errors, field claims, CF checks and input hashes are in enriched_metadata.json; full row-level before/after evidence and conflicts are in pilot_comparison.csv. Legacy STAC cache entries lack recorded retrieval timestamps and are marked null rather than guessed.", "", "## Retrieval issues", ""]
    lines += [f"- {e['url']}: {e['error']}" for e in cache.errors] or ["- None."]
    (output / "enrichment_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use only cached metadata")
    parser.add_argument("--report", type=Path, default=Path("reports/stac_metadata_assessment.json"))
    parser.add_argument("--audit", type=Path, default=Path("reports/audit/dataset_audit.parquet"))
    parser.add_argument("--stac-cache", type=Path, default=Path(".cache/stac"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/enrichment"))
    parser.add_argument("--output", type=Path, default=Path("reports/enrichment"))
    parser.add_argument("--registry", type=Path, help="Optional JSON array of manually sourced claims")
    parser.add_argument("--manifest", type=Path, help="JSON manifest with provider-to-dataset lists")
    args = parser.parse_args()
    if args.manifest:
        manifest = json.loads(args.manifest.read_bytes())
        selection = [(provider, identifier) for provider, identifiers in manifest["datasets"].items() for identifier in identifiers]
    else:
        selection = None
    data = run(args.report, args.audit, args.stac_cache, args.cache, args.output, args.offline, selection=selection, registry=args.registry)
    for dataset in data["datasets"]:
        print(dataset["provider"].upper(), dataset["identifier"], dataset["completeness"])
    print(f"API requests: {data['api_requests']}; retrieval issues: {len(data['errors'])}")


if __name__ == "__main__": main()
