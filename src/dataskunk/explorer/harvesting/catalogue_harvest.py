"""Resume a bounded, metadata-only harvest over a previous STAC inventory."""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.enrichment.base import MetadataCache
from dataskunk.explorer.enrichment.pilot import CF_TABLE, cf_check, load_cf, scalar_conflict, variable_conflict
from dataskunk.explorer.providers.ads_api import ADSAdapter
from dataskunk.explorer.providers.api_base import ApiCache, RateLimiter, scrub, secret_variants
from dataskunk.explorer.providers.cds_api import CDSAdapter
from dataskunk.explorer.providers.cmems_api import MarineAdapter, parse_cached_item
from dataskunk.explorer.providers.credentials import load

SUCCESS = {"ok", "ok_partial", "cached_stac_parsed", "toolbox_no_active_services"}


def previous(path):
    result = {}
    if path.exists():
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    result[row["dataset_id"]] = row
                except (ValueError, KeyError):
                    continue
    return result


def atomic_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def worker(provider, items, output, cache_dir, interval, refresh=False):
    output = Path(output); cache_dir = Path(cache_dir)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{provider}.jsonl"
    prior = previous(path)
    progress_path = output / f"{provider}_progress.json"
    history = []
    if progress_path.is_file():
        try:
            old_progress = json.loads(progress_path.read_bytes())
            history = old_progress.get("previous_runs", [])
            history.append({key: old_progress.get(key) for key in ("authentication", "processed", "complete", "http_requests", "elapsed_seconds")})
        except (ValueError, OSError):
            pass
    limiter = RateLimiter(interval)
    started = time.monotonic()
    try: creds = load(provider)
    except ValueError: creds = None
    if not creds:
        atomic_json(progress_path, {"provider": provider, "authentication": "credentials_unavailable", "total": len(items), "processed": len(prior), "complete": False, "previous_runs": history})
        return
    secrets = tuple(v for v in (creds.key, creds.username, creds.password) if v)
    variants = secret_variants(secrets)
    cache = ApiCache(cache_dir, ttl_seconds=86400, secrets=secrets)
    adapter = {"cds": CDSAdapter, "ads": ADSAdapter, "cmems": MarineAdapter}[provider](creds, limiter)
    authentication = adapter.connect()
    if authentication != "authenticated":
        atomic_json(progress_path, {"provider": provider, "authentication": authentication, "total": len(items), "processed": len(prior), "complete": False, "http_requests": limiter.requests, "previous_runs": history})
        return
    with path.open("a", encoding="utf-8") as handle:
        for item in items:
            identifier, url = item["identifier"], item["source_url"]
            source = Path(".cache/stac") / (digest(url.encode()) + ".json")
            try: raw = source.read_bytes(); document = json.loads(raw)
            except (OSError, ValueError): raw = b""; document = None
            old = prior.get(identifier)
            if old and not refresh and old.get("status") in SUCCESS and old.get("source_sha256") == (digest(raw) if raw else None):
                try: age = (datetime.now(timezone.utc) - datetime.fromisoformat(old["processed_at"])).total_seconds()
                except (KeyError, ValueError, TypeError): age = float("inf")
                if 0 <= age < 86400: continue
            if not isinstance(document, dict) or document.get("id") != identifier:
                claims, status, cached = [], "source_unavailable", False
            elif provider == "cmems":
                claims, status = parse_cached_item(document, url)
                cached = True
                claims = scrub(claims, variants)
            else:
                record = cache.get(provider, identifier)
                cached = record is not None
                if record is None:
                    claims, status = adapter.harvest(identifier)
                    if status in {"ok", "ok_partial"}: record = cache.put(provider, identifier, claims, secrets, metadata_status=status)
                else:
                    status = record.get("status", "ok")
                claims = record["claims"] if record else []
            row = {"provider": provider, "dataset_id": identifier, "source_url": url, "source_sha256": digest(raw) if raw else None, "status": status, "cache_hit": cached, "processed_at": datetime.now(timezone.utc).isoformat(), "claims": claims}
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            handle.flush()
            prior[identifier] = row
            if len(prior) % 10 == 0:
                atomic_json(progress_path, {"provider": provider, "authentication": authentication, "total": len(items), "processed": len(prior), "complete": False, "http_requests": limiter.requests, "elapsed_seconds": round(time.monotonic() - started, 2), "statuses": dict(Counter(v["status"] for v in prior.values())), "previous_runs": history})
    atomic_json(progress_path, {"provider": provider, "authentication": authentication, "total": len(items), "processed": len(prior), "complete": True, "http_requests": limiter.requests, "elapsed_seconds": round(time.monotonic() - started, 2), "statuses": dict(Counter(v["status"] for v in prior.values())), "previous_runs": history})


def report(baseline, audit_path, output):
    data = json.loads(baseline.read_bytes())["datasets"]
    rows = {}
    for provider in ("cds", "ads", "cmems"):
        for identifier, result in previous(output / f"{provider}.jsonl").items(): rows[(provider, identifier)] = result
    audit = pd.read_parquet(audit_path)
    summaries = {}; variable_coverage = defaultdict(lambda: defaultdict(set)); field_rows = []
    cf_names = defaultdict(set)
    inactive_reasons = Counter()
    baseline_groups = {(provider, identifier): {r["field"]: r for r in group.to_dict("records")} for (provider, identifier), group in audit.groupby(["provider", "dataset_id"], sort=False)}
    sensitive = []
    for provider in ("cds", "ads", "cmems"):
        try: credential = load(provider)
        except ValueError: credential = None
        if credential: sensitive.extend(v for v in (credential.key, credential.username, credential.password) if v)
    variants = secret_variants(sensitive)
    conflicts = []
    for provider in ("cds", "ads", "cmems"):
        datasets = [x for x in data if x["service"] == provider]
        relevant = audit[audit.provider == provider]
        before = after = denominator = all_before = all_denominator = 0
        for record in relevant.itertuples():
            present = record.status in {"explicit_valid", "explicit_invalid", "derived"}
            harvested = rows.get((provider, record.dataset_id), {})
            assessed = harvested.get("status") in {"ok", "ok_partial", "cached_stac_parsed"}
            claim = any(c.get("field") == record.field and c.get("scope") == "dataset" and c.get("validation_status") == "explicit_valid" for c in harvested.get("claims", [])) if assessed else False
            field_rows.append({"provider": provider, "dataset_id": record.dataset_id, "field": record.field, "before_status": record.status, "before_present": present, "after_present": (present or claim) if assessed else None, "harvest_status": harvested.get("status", "not_processed")})
            if record.status in {"undetermined", "not_applicable"}: continue
            all_denominator += 1
            all_before += int(present)
            if not assessed: continue
            denominator += 1
            before += int(present)
            after += int(present or claim)
        states = Counter(rows.get((provider, item["identifier"]), {}).get("status", "not_processed") for item in datasets)
        for item in datasets:
            harvested = rows.get((provider, item["identifier"]), {})
            source_path = Path(".cache/stac") / (digest(item["source_url"].encode()) + ".json")
            try: doc = json.loads(source_path.read_bytes())
            except (OSError, ValueError): doc = {}
            if provider == "cmems" and harvested.get("status") == "toolbox_no_active_services":
                retirement = (doc.get("properties") or {}).get("admp_retired_date")
                try:
                    parsed_date = datetime.fromisoformat(str(retirement).replace("Z", "+00:00"))
                    if parsed_date.tzinfo is None: parsed_date = parsed_date.replace(tzinfo=timezone.utc)
                    inactive_reasons["declared_retired_past" if parsed_date < datetime.now(timezone.utc) else "other"] += 1
                except ValueError:
                    inactive_reasons["retirement_unknown"] += 1
            cube = (doc.get("properties") or {}).get("cube:variables") or {}
            baseline_fields = baseline_groups.get((provider, item["identifier"]), {})
            for claim in harvested.get("claims", []):
                mismatch = scalar_conflict(claim, baseline_fields) or variable_conflict(claim, cube)
                if mismatch:
                    conflicts.append(scrub({"provider": provider, "dataset_id": item["identifier"], "field": claim["field"], "scope": claim["scope"], "source_endpoint": claim["source_endpoint"], "details": mismatch}, variants))
                if str(claim.get("scope", "")).startswith("variable:") and claim.get("field") in {"variables", "variable_units", "cf_standard_names", "spatial_resolution", "temporal_resolution", "vertical_coordinates"}:
                    variable_coverage[provider][claim["field"]].add((item["identifier"], claim["scope"]))
                if claim.get("field") == "cf_standard_names" and isinstance(claim.get("value"), str):
                    cf_names[provider].add((item["identifier"], claim.get("scope"), claim["value"]))
            assessed = harvested.get("status") in {"ok", "ok_partial", "cached_stac_parsed"}
            constraint = any(c.get("field") == "request_constraints" and c.get("scope") == "dataset" and c.get("validation_status") == "explicit_valid" for c in harvested.get("claims", []))
            field_rows.append({"provider": provider, "dataset_id": item["identifier"], "field": "request_constraints", "before_status": "not_assessed", "before_present": None, "after_present": constraint if assessed and harvested.get("status") == "ok" else None, "harvest_status": harvested.get("status", "not_processed")})
        summaries[provider] = {"datasets": len(datasets), "statuses": dict(states), "assessed_datasets": sum(states[s] for s in ("ok", "ok_partial", "cached_stac_parsed")), "all_baseline_presence_percent": round(100 * all_before / all_denominator, 2) if all_denominator else None, "assessable_fields": denominator, "baseline_presence_percent": round(100 * before / denominator, 2) if denominator else None, "after_presence_percent": round(100 * after / denominator, 2) if denominator else None, "variable_scoped_claim_counts": {field: len(values) for field, values in variable_coverage[provider].items()}}
    cf_cache = MetadataCache(Path(".cache/enrichment"), Path(".cache/stac"), offline=True)
    table = load_cf(cf_cache)
    for provider, entries in cf_names.items():
        counts = Counter(cf_check(name, table)["status"] for _, _, name in entries)
        unknown_names = Counter(name for _, _, name in entries if cf_check(name, table)["status"] in {"not_found", "invalid_syntax"})
        summaries[provider]["cf_standard_name_results"] = {"unique_dataset_variable_name_claims": len(entries), "statuses": dict(counts), "most_frequent_unrecognized_names": unknown_names.most_common(20), "table": CF_TABLE, "table_sha256": cf_cache.sources.get(CF_TABLE, {}).get("sha256"), "unit_equivalence": "not_checked"}
    summaries["cmems"]["toolbox_inactive_reasons"] = dict(inactive_reasons)
    pd.DataFrame(field_rows).to_csv(output / "catalogue_field_audit.csv", index=False)
    with (output / "catalogue_conflicts.jsonl").open("w", encoding="utf-8") as handle:
        for conflict in conflicts: handle.write(json.dumps(conflict, ensure_ascii=False) + "\n")
    info = {"generated_at": datetime.now(timezone.utc).isoformat(), "baseline_sha256": digest(baseline.read_bytes()), "audit_sha256": digest(audit_path.read_bytes()), "conflict_count": len(conflicts), "providers": summaries, "progress": {p: json.loads((output / f"{p}_progress.json").read_bytes()) if (output / f"{p}_progress.json").exists() else None for p in ("cds", "ads", "cmems")}}
    atomic_json(output / "catalogue_harvest_summary.json", info)
    lines = ["# Catalogue metadata harvest", "", "Baseline is the previous STAC inventory, not a claim about the current catalogue. CMS Toolbox parsing uses cached STAC item metadata, not independent authenticated dataset access. ECMWF collection API calls use authenticated credentials. The pilot separately tests live Marine describe. No data downloads were performed.", "", "| Provider | Baseline datasets | Status counts | Field presence before → after |", "|---|---:|---|---:|"]
    for p,s in summaries.items(): lines.append(f"| {p} | {s['datasets']} | {s['statuses']} | {s['baseline_presence_percent']}% → {s['after_presence_percent']}% |")
    lines += ["", "The before/after denominator includes only datasets whose enrichment succeeded; the all-baseline figure and assessed dataset count are in the JSON summary. Variable-scoped claims are counted separately and are not promoted to whole-dataset coverage. Unknown, incomplete, inaccessible and outdated records remain distinguishable in provider JSONL files. Field presence is not scientific validity or verified data availability. See current_inventory.json for catalogue additions and absences, when available. API retry and cache status are recorded in the JSONL and progress files."]
    (output / "catalogue_harvest_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("reports/stac_metadata_assessment.json"))
    parser.add_argument("--audit", type=Path, default=Path("reports/audit/dataset_audit.parquet"))
    parser.add_argument("--output", type=Path, default=Path("reports/catalogue_harvest"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/provider_api"))
    parser.add_argument("--interval", type=float, default=0.25)
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--refresh", action="store_true", help="Reprocess all records (API cache still follows its TTL)")
    parser.add_argument("--plan", type=Path, help="Optional incremental enrichment plan")
    args = parser.parse_args()
    if args.interval < 0: parser.error("--interval must be non-negative")
    args.output.mkdir(parents=True, exist_ok=True)
    datasets = json.loads(args.baseline.read_bytes())["datasets"]
    if not args.report_only:
        # Separate processes keep credential-safe logging controls isolated.
        context = multiprocessing.get_context("spawn")
        wanted = None
        if args.plan:
            wanted = {(row["provider"], row["dataset_id"]) for row in json.loads(args.plan.read_bytes())["datasets"]}
            known = {(d["service"], d["identifier"]) for d in datasets}
            print(f"Incremental plan entries not present in the baseline inventory: {len(wanted - known)}")
        processes = [context.Process(target=worker, args=(provider, [d for d in datasets if d["service"] == provider and (wanted is None or (provider, d["identifier"]) in wanted)], str(args.output), str(args.cache), args.interval, args.refresh)) for provider in ("cds", "ads", "cmems")]
        for process in processes: process.start()
        for process in processes: process.join()
        if any(process.exitcode != 0 for process in processes): print("A provider worker stopped; rerun to resume.")
    result = report(args.baseline, args.audit, args.output)
    for p, s in result["providers"].items(): print(f"{p}: {s['datasets']} datasets, statuses {s['statuses']}")


if __name__ == "__main__": main()
