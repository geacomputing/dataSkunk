"""Build the extended pilot audit and provider-independent normalized records."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
import pandas as pd

from dataskunk.core.models.metadata import Dataset
from dataskunk.core.validation.specification import REQUIREMENTS
from dataskunk.explorer.audit.engine import percent
from dataskunk.explorer.enrichment.base import MetadataCache, digest, now
from dataskunk.explorer.enrichment.pilot import run
from dataskunk.explorer.normalization.common import normalize


def build(data, manifest, audit_report, stac, cache_dir, output, replay, manifest_hash):
    output.mkdir(parents=True, exist_ok=True)
    selection = {(p, i) for p, ids in manifest["datasets"].items() for i in ids}
    observed = {(d["provider"], d["identifier"]) for d in data["datasets"]}
    if len(selection) != 30 or selection != observed or any(len(ids) != 10 for ids in manifest["datasets"].values()):
        raise ValueError("Manifest and pilot must contain exactly 10 unique datasets per provider")
    replay_match = replay["api_requests"] == 0 and replay["datasets"] == data["datasets"]
    consistency = audit_report.get("consistency_checks", [])
    cache = MetadataCache(cache_dir, stac, offline=True)
    normalized, field_rows = [], []
    gains = Counter()
    enriched_checks = defaultdict(Counter)
    provider_details = defaultdict(list)
    for entry in data["datasets"]:
        provider, identifier = entry["provider"], entry["identifier"]
        doc = cache.json(entry["source_url"])
        if not isinstance(doc, dict): raise ValueError(f"Missing cached source for {identifier}")
        model = normalize(entry, doc, data["sources"])
        normalized.append(model.model_dump(mode="json"))
        cube = (doc.get("properties") or {}).get("cube:variables") or {}
        for claim in entry["candidates"]:
            if not claim["scope"].startswith("variable:"): continue
            name = claim["scope"].split(":", 1)[1]
            attrs = cube.get(name) or {}
            keys = {"variable_units": ("unit", "units"), "cf_standard_names": ("standardName", "standard_name"), "variable_descriptions": ("name", "description")}.get(claim["field"], ())
            if any(isinstance(attrs.get(key), str) for key in keys):
                enriched_checks[provider]["fail" if claim["conflict"] else "pass"] += 1
        candidates_by_field = defaultdict(list)
        for claim in entry["candidates"]: candidates_by_field[claim["field"]].append(claim)
        for field in sorted(set(entry["baseline"]) | {"request_constraints"}):
            base = entry["baseline"].get(field, {"status": "missing", "reason": "not assessed in original audit"})
            before_status = base["status"]
            before_present = before_status in {"explicit_valid", "explicit_invalid", "derived"}
            candidates = candidates_by_field[field]
            eligible = [c for c in candidates if c["scope"] == "dataset" and c["validation_status"] == "explicit_valid" and not c["conflict"]]
            after_present = before_present or bool(eligible)
            after_status = before_status if before_present or not eligible else ("derived" if eligible[0]["value_origin"] == "derived" else "explicit_valid")
            after_validation_status = "explicit_valid" if after_status == "derived" and eligible else after_status
            if not before_present and after_present:
                method = eligible[0]["extraction_method"]
                group = "request constraints" if "constraints" in method else "request form" if method.startswith("form[") else "derived vertical spacing" if method.startswith("difference of assets") else method
                gains[(provider, group)] += 1
            row = {"provider": provider, "dataset_id": identifier, "field": field, "priority": REQUIREMENTS.get(field, "optional"), "before_status": before_status, "after_status": after_status, "after_validation_status": after_validation_status, "before_present": before_present, "after_present": after_present, "comparable": before_status not in {"undetermined", "not_applicable"}, "conflicts": sum(c["conflict"] for c in candidates), "source_claims": len(candidates)}
            field_rows.append(row); provider_details[provider].append(row)
    frame = pd.DataFrame(field_rows)
    frame.to_csv(output / "field_audit.csv", index=False)
    (output / "normalized_datasets.json").write_text(json.dumps({"datasets": normalized}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (output / "common_model.schema.json").write_text(json.dumps(Dataset.model_json_schema(), indent=2) + "\n", encoding="utf-8")
    summaries = {}
    for provider, rows in provider_details.items():
        f = pd.DataFrame(rows)
        s = {}
        for label, subset in (("overall", f), ("essential", f[f.priority == "essential"])):
            eligible = subset[subset.comparable]
            s[label] = {"before": percent(int(eligible.before_present.sum()), len(eligible)), "after": percent(int(eligible.after_present.sum()), len(eligible)), "denominator": len(eligible), "undetermined_or_not_applicable": len(subset) - len(eligible)}
        s["field_validity"] = []
        for field, part in f.groupby("field"):
            counts = {}
            for stage in ("before", "after"):
                statuses = part["after_validation_status" if stage == "after" else "before_status"].value_counts()
                valid, invalid = int(statuses.get("explicit_valid", 0)), int(statuses.get("explicit_invalid", 0))
                counts[stage] = {"valid": valid, "invalid": invalid, "percent": percent(valid, valid + invalid)}
            s["field_validity"].append({"field": field, **counts})
        c = Counter(x["result"] for x in consistency if (x.get("provider"), x.get("dataset_id")) in selection and x.get("provider") == provider)
        extra = enriched_checks[provider]
        s["consistency"] = {"before": {**{k:c[k] for k in ("pass", "fail", "undetermined")}, "percent": percent(c["pass"], c["pass"] + c["fail"])}, "after": {"pass": c["pass"] + extra["pass"], "fail": c["fail"] + extra["fail"], "undetermined": c["undetermined"], "percent": percent(c["pass"] + extra["pass"], c["pass"] + c["fail"] + extra["pass"] + extra["fail"])}, "new_variable_text_conflicts": int(f.conflicts.sum()), "note": "After includes additional comparable STAC/Zarr text checks, so denominators differ."}
        s["gaps"] = sorted(Counter({field: int(part[~part.after_present].shape[0]) for field,part in f.groupby("field")}).items(), key=lambda x:(-x[1],x[0]))
        s["strategy_field_gains"] = {method: count for (p, method), count in sorted(gains.items()) if p == provider}
        summaries[provider] = s
        lines = [f"# {provider.upper()} extended pilot", "", f"Datasets: 10. Overall completeness: {s['overall']['before']}% → {s['overall']['after']}%; essential: {s['essential']['before']}% → {s['essential']['after']}%.", "", f"Baseline consistency: {s['consistency']}; field-level validity and denominators are in extended_audit.json. New comparable variable text conflicts: {s['consistency']['new_variable_text_conflicts']}.", "", "## Remaining field gaps", ""]
        lines += [f"- {field}: {count}/10" for field,count in s["gaps"] if count]
        lines += ["", "## Sources yielding newly present dataset-wide fields", "", str(s["strategy_field_gains"]), "", "Missing and unknown include different causes; see field_audit.csv. Form and product claims remain scoped. Presence does not imply data availability."]
        (output / f"{provider}_audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    aggregate = {}
    for label, part in (("overall", frame), ("essential", frame[frame.priority == "essential"])):
        eligible = part[part.comparable]
        aggregate[label] = {"before": percent(int(eligible.before_present.sum()), len(eligible)), "after": percent(int(eligible.after_present.sum()), len(eligible)), "denominator": len(eligible), "undetermined_or_not_applicable": len(part) - len(eligible)}
    result = {"executed_at_utc": now(), "selection_sha256": manifest_hash, "dataset_count": len(normalized), "aggregate": aggregate, "provider_summaries": summaries, "enrichment_request_count": data["api_requests"], "enrichment_execution_seconds": data["execution_seconds"], "prior_enrichment_runs": data.get("previous_runs", []), "cache_size_bytes": data["cache_size_bytes"], "offline_replay_request_count": replay["api_requests"], "offline_replay_matches": replay_match, "source_failures": data["errors"], "availability_note": "All normalized availability is unknown: catalogue presence is a declaration, not independent data availability verification."}
    (output / "extended_audit.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    lines = ["# Extended technical report", "", f"30 fixed datasets, 10 per provider; manifest SHA-256 `{manifest_hash}`. {manifest['selection_method']}", "", "| Provider | Overall before → after | Essential before → after |", "|---|---:|---:|"]
    for provider,s in sorted(summaries.items()): lines.append(f"| {provider} | {s['overall']['before']}% → {s['overall']['after']}% | {s['essential']['before']}% → {s['essential']['after']}% |")
    lines.append(f"| all | {aggregate['overall']['before']}% → {aggregate['overall']['after']}% | {aggregate['essential']['before']}% → {aggregate['essential']['after']}% |")
    lines += ["", f"Latest metadata requests: {data['api_requests']}; duration: {data['execution_seconds']} seconds; cache: {data['cache_size_bytes']} bytes; offline replay: {replay['api_requests']} requests, results match: {replay_match}. Source failures: {len(data['errors'])}. Prior runs, including the initial retrieval, are in extended_audit.json.", "", "The sample is deliberately diverse, not statistically representative; identifier descriptions do not establish native grid structure. See the manifest and original cached documents for selection evidence. Native grid type and altitude coverage cannot be guaranteed from collection labels. Surface and multidimensional examples, forecast/reanalysis and observation sources, and varied formats and temporal frequencies were selected. Validation assesses available metadata, not scientific truth; CF unit equivalence remains unverified. Product-level fields, request-option levels and variable-scoped claims are kept separate from dataset-level completeness.", "", "Availability is unknown unless separately verified; discovery and request options are declarations, not confirmation of accessible scientific data. NetCDF/GRIB file headers cannot safely be assumed accessible without identifying individual files and may require access to data payloads; no such downloads were made. ECMWF parameter lookup is enabled only for explicitly published parameter IDs, avoiding ambiguous name matching; the Toolbox needs independently instrumented metadata access for automated use. The manual registry is opt-in. Avoid copying product-wide grid or variable properties to individual datasets, preserve all provenance and conflicts, normalize units with UDUNITS, and scale with source-specific rate limits, conditional caching, and versioned snapshots.", "", "Provider reports and field_audit.csv contain gaps, per-field validity and consistency results. Normalized records and JSON Schema are alongside this report. Source checksums, timestamps, issues, and candidate provenance remain in the enrichment JSON."]
    (output / "technical_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("config/pilot30.json"))
    parser.add_argument("--input", type=Path, default=Path("reports/extended_pilot/enriched_metadata.json"))
    parser.add_argument("--output", type=Path, default=Path("reports/extended_pilot"))
    parser.add_argument("--stac-cache", type=Path, default=Path(".cache/stac"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/enrichment"))
    parser.add_argument("--registry", type=Path)
    args = parser.parse_args()
    raw = args.manifest.read_bytes(); manifest = json.loads(raw)
    data = json.loads(args.input.read_bytes())
    replay_dir = args.output / "offline_replay"
    selection = [(p,i) for p,ids in manifest["datasets"].items() for i in ids]
    replay = run(Path("reports/stac_metadata_assessment.json"), Path("reports/audit/dataset_audit.parquet"), args.stac_cache, args.cache, replay_dir, offline=True, selection=selection, registry=args.registry)
    result = build(data, manifest, json.loads(Path("reports/audit/metadata_audit.json").read_bytes()), args.stac_cache, args.cache, args.output, replay, digest(raw))
    print(json.dumps({k:result[k] for k in ("dataset_count", "enrichment_request_count", "offline_replay_request_count", "offline_replay_matches")}, indent=2))


if __name__ == "__main__": main()
