"""Compare STAC, existing enrichment, and official-client metadata stages."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
import pandas as pd

from dataskunk.explorer.enrichment.base import digest, now
from dataskunk.explorer.enrichment.pilot import scalar_conflict, variable_conflict
from dataskunk.explorer.providers.ads_api import ADSAdapter
from dataskunk.explorer.providers.api_base import ApiCache, RateLimiter, scrub, secret_variants
from dataskunk.explorer.providers.cds_api import CDSAdapter
from dataskunk.explorer.providers.cmems_api import MarineAdapter
from dataskunk.explorer.providers.credentials import load


def run(manifest_path, enrichment_path, fields_path, output, cache_path, *, offline=False, client="datastores", credential_paths=None, check_only=False, cache_ttl_hours=24.0):
    manifest_raw = manifest_path.read_bytes()
    selection = json.loads(manifest_raw)["datasets"]
    enriched_raw = enrichment_path.read_bytes()
    enriched = json.loads(enriched_raw)
    datasets = {(d["provider"], d["identifier"]): d for d in enriched["datasets"]}
    fields = pd.read_csv(fields_path, keep_default_na=False)
    output.mkdir(parents=True, exist_ok=True)
    records, provider_status = [], {}
    for provider, identifiers in selection.items():
        limiter = RateLimiter(interval=0.25)
        try:
            credentials = load(provider, (credential_paths or {}).get(provider))
        except ValueError:
            credentials = None
            auth_status = "credential_configuration_error"
        else:
            auth_status = "credentials_unavailable" if credentials is None else "not_checked"
        secrets = tuple(v for v in ((credentials.key, credentials.username, credentials.password) if credentials else ()) if v)
        cache = ApiCache(cache_path, ttl_seconds=cache_ttl_hours * 3600, secrets=secrets) if credentials else None
        adapter = None
        if credentials and not offline:
            adapter = {"cds": CDSAdapter, "ads": ADSAdapter, "cmems": MarineAdapter}[provider](credentials, limiter, client) if provider != "cmems" else MarineAdapter(credentials, limiter)
            auth_status = adapter.connect()
        elif credentials and offline:
            auth_status = "not_checked_offline"
        provider_status[provider] = {"authentication": auth_status, "transport": "copernicusmarine" if provider == "cmems" else client}
        for identifier in identifiers:
            entry = datasets.get((provider, identifier))
            if entry is None: raise ValueError("Manifest dataset missing from existing STAC enrichment inventory")
            source_path = Path(".cache/stac") / (digest(entry["source_url"].encode()) + ".json") if entry.get("source_url") else None
            try: document = json.loads(source_path.read_text(encoding="utf-8")) if source_path else {}
            except (OSError, ValueError): document = {}
            result, cache_hit = None, False
            if not check_only and cache and (auth_status == "authenticated" or offline):
                result = cache.get(provider, identifier, offline=offline)
                cache_hit = result is not None
            status = "not_assessed"
            claims = []
            if result:
                claims, status = result["claims"], "cached_metadata" if offline else result.get("status", "ok")
            elif not check_only and adapter and auth_status == "authenticated":
                if provider == "cmems":
                    # Product and version are read from the STAC item and Toolbox parser.
                    product = document.get("collection")
                    raw_claims, status = adapter.harvest(identifier, product, entry["source_url"])
                else:
                    raw_claims, status = adapter.harvest(identifier)
                if status in {"ok", "ok_partial"}:
                    result = cache.put(provider, identifier, raw_claims, secrets, metadata_status=status)
                    claims = result["claims"]
            if result:
                for claim in claims:
                    cube = (document.get("properties") or {}).get("cube:variables") or {}
                    conflict = scalar_conflict(claim, entry["baseline"]) or variable_conflict(claim, cube)
                    if not conflict and claim.get("scope", "").startswith("variable:"):
                        for existing in entry.get("candidates", []):
                            value = existing.get("value")
                            if existing.get("field") == claim["field"] and existing.get("scope") == claim["scope"] and isinstance(value, str) and isinstance(claim["value"], str) and value != claim["value"]:
                                conflict = {"original": value, "candidate": claim["value"], "note": "Text differs; semantic equivalence not assessed"}
                                break
                    claim["conflict"] = bool(conflict)
                    claim["conflict_detail"] = conflict
                    claim["retrieval_timestamp"] = result["retrieved_at"]
                # Scrub again after adding comparisons against prior evidence.
                claims = scrub(claims, secret_variants(secrets))
            records.append({"provider": provider, "dataset_id": identifier, "api_status": status, "authentication": auth_status, "cache_hit": cache_hit, "retrieved_at": result.get("retrieved_at") if result else None, "claims": claims})
        provider_status[provider]["http_requests"] = limiter.requests

    rows = []
    for record in records:
        subset = fields[(fields.provider == record["provider"]) & (fields.dataset_id == record["dataset_id"])]
        if subset.empty: raise ValueError("Existing field audit is missing a pilot dataset")
        assessed = record["api_status"] in {"ok", "ok_partial", "cached_metadata"}
        for row in subset.to_dict("records"):
            candidates = [c for c in record["claims"] if c["field"] == row["field"] and c["scope"] == "dataset" and c["validation_status"] == "explicit_valid" and not c.get("conflict")]
            rows.append({"provider": record["provider"], "dataset_id": record["dataset_id"], "field": row["field"], "priority": row["priority"], "comparable": row["comparable"], "stac_present": row["before_present"], "existing_enrichment_present": row["after_present"], "api_enrichment_present": bool(row["after_present"] or candidates) if assessed else None, "api_status": record["api_status"]})
    frame = pd.DataFrame(rows)
    frame.to_csv(output / "three_stage_comparison.csv", index=False)
    summaries = {}
    for provider, group in frame.groupby("provider"):
        eligible = group[group.comparable]
        assessed = eligible[eligible.api_enrichment_present.notna()]
        summaries[provider] = {"datasets": len(selection[provider]), "stac_only_percent": round(100 * eligible.stac_present.sum() / len(eligible), 2) if len(eligible) else None, "existing_enrichment_percent": round(100 * eligible.existing_enrichment_present.sum() / len(eligible), 2) if len(eligible) else None, "api_enrichment_percent": round(100 * assessed.api_enrichment_present.astype(bool).sum() / len(assessed), 2) if len(assessed) else None, "api_assessed_datasets": len({r["dataset_id"] for r in records if r["provider"] == provider and r["api_status"] in {"ok", "ok_partial", "cached_metadata"}}), "remaining_gaps_stac": {k: int(v) for k, v in eligible[~eligible.stac_present].field.value_counts().items()}, "remaining_gaps_existing": {k: int(v) for k, v in eligible[~eligible.existing_enrichment_present].field.value_counts().items()}, "remaining_gaps_api": {k: int(v) for k, v in assessed[~assessed.api_enrichment_present.astype(bool)].field.value_counts().items()} if len(assessed) else None}
    result = {"executed_at_utc": now(), "mode": "offline" if offline else "online", "manifest_sha256": digest(manifest_raw), "existing_enrichment_sha256": digest(enriched_raw), "provider_status": provider_status, "summaries": summaries, "datasets": records}
    (output / "provider_api_results.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# Official provider API pilot", "", "| Provider | STAC | Existing enrichment | API stage | Assessed datasets | Authentication |", "|---|---:|---:|---:|---:|---|"]
    for provider, s in summaries.items():
        api = f"{s['api_enrichment_percent']}%" if s["api_enrichment_percent"] is not None else "not assessed"
        lines.append(f"| {provider} | {s['stac_only_percent']}% | {s['existing_enrichment_percent']}% | {api} | {s['api_assessed_datasets']}/{s['datasets']} | {provider_status[provider]['authentication']} |")
    lines += ["", "## Remaining gaps", ""]
    for provider, s in summaries.items():
        gaps = ", ".join(f"{field} ({count})" for field, count in sorted(s["remaining_gaps_existing"].items(), key=lambda x: (-x[1], x[0]))) or "none"
        lines.append(f"- {provider.upper()} after existing enrichment: {gaps}. After API enrichment: {'not assessed' if s['remaining_gaps_api'] is None else str(s['remaining_gaps_api'])}.")
    lines += ["", "The first two columns use the existing field audit's presence method; the third is calculated only for datasets with an API result. Missing credentials, failed checks and uncached offline data remain unassessed, never zero or unchanged. Availability is not independently verified by catalogue metadata. Authenticated access may require accepted licences.", "", "ECMWF's datastore client exposes collection metadata, forms and static constraints; its request-dependent constraint evaluator requires a user-supplied request. The cdsapi legacy wrapper delegates to the same client when supported. Neither client exposes scientific units, CRS or resolution when the provider catalogue omits them. Marine Toolbox `describe` reads public catalogue metadata and does not authenticate the describe call; a separate official credential validity check is used. It supplies variable names, units, coordinates and service metadata when published. No scientific data requests are submitted. Version and part must match the STAC item; cache is separated by credential identity.", "", "Compare scope and provenance before resolving conflicting claims. A valid credential does not establish that a dataset can be downloaded or that an individual request is valid. Full field-level results and unassessed cases are in three_stage_comparison.csv and provider_api_results.json."]
    (output / "provider_api_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("config/pilot30.json"))
    parser.add_argument("--enrichment", type=Path, default=Path("reports/extended_pilot/enriched_metadata.json"))
    parser.add_argument("--fields", type=Path, default=Path("reports/extended_pilot/field_audit.csv"))
    parser.add_argument("--output", type=Path, default=Path("reports/provider_api"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/provider_api"))
    parser.add_argument("--cache-ttl-hours", type=float, default=24.0, help="Use 0 to refresh metadata")
    parser.add_argument("--client", choices=["datastores", "cdsapi"], default="datastores")
    parser.add_argument("--cds-credentials", type=Path)
    parser.add_argument("--ads-credentials", type=Path)
    parser.add_argument("--cmems-credentials", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    if args.cache_ttl_hours < 0: parser.error("--cache-ttl-hours must be non-negative")
    result = run(args.manifest, args.enrichment, args.fields, args.output, args.cache, offline=args.offline, client=args.client, check_only=args.check_only, cache_ttl_hours=args.cache_ttl_hours, credential_paths={k:v for k,v in {"cds": args.cds_credentials, "ads": args.ads_credentials, "cmems": args.cmems_credentials}.items() if v})
    for provider, status in result["provider_status"].items(): print(f"{provider.upper()}: {status['authentication']}, requests: {status['http_requests']}")
    print(f"Report: {args.output / 'provider_api_report.md'}")


if __name__ == "__main__": main()
