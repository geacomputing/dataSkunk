"""Combine authenticated pilot and full-catalogue evidence in one report."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def build(pilot_path, inventory_path, harvest_path, normalization_path, output, test_count=None):
    pilot = json.loads(pilot_path.read_bytes())
    inventory = json.loads(inventory_path.read_bytes())
    harvest = json.loads(harvest_path.read_bytes())
    normalization = json.loads(normalization_path.read_bytes())
    lines = ["# Authenticated metadata harvesting technical report", "", f"Generated: {datetime.now(timezone.utc).isoformat()}.", "", "## Authentication and 30-dataset pilot", "", "The official ECMWF datastore clients and the modern cdsapi wrappers authenticated for CDS and ADS. The official Copernicus Marine credential check also succeeded. Toolbox `describe` accesses public catalogue metadata: successful authentication does not turn its catalogue response into an authenticated availability check.", "", "| Provider | STAC-only | Existing enrichment | API stage | Successful pilot records |", "|---|---:|---:|---:|---:|"]
    for provider, summary in sorted(pilot["summaries"].items()):
        value = summary["api_enrichment_percent"]
        lines.append(f"| {provider} | {summary['stac_only_percent']}% | {summary['existing_enrichment_percent']}% | {str(value) + '%' if value is not None else 'unassessed'} | {summary['api_assessed_datasets']}/{summary['datasets']} |")
    lines += ["", "The API stage adds no dataset-wide presence beyond the existing enrichment in this pilot; this does not mean that no new scoped claims were collected. The baseline was not assessed for request constraints in the original audit, so the apparent gain from that field should not be read as proof it was absent in STAC. Presence percentages include structurally invalid present fields, exclude undetermined and non-applicable fields, and are not availability verification.", "", "| Provider | Authentication | HTTP requests | API claim count | Dataset statuses |", "|---|---|---:|---:|---|"]
    for provider, status in sorted(pilot["provider_status"].items()):
        entries = [r for r in pilot["datasets"] if r["provider"] == provider]
        lines.append(f"| {provider} | {status['authentication']} | {status['http_requests']} | {sum(len(r['claims']) for r in entries)} | {dict(Counter(r['api_status'] for r in entries))} |")
    conflicts = sum(bool(c.get("conflict")) for r in pilot["datasets"] for c in r["claims"])
    lines += ["", f"Pilot comparable text conflicts flagged: {conflicts}. ECMWF exposes collection metadata, grouped variable request options, forms and constraints; the request-specific evaluator is supported separately. The Marine Toolbox exposes variables, units, CF names, coordinates and service details, scoped per variable. Neither form options nor metadata prove a request can be fulfilled."]
    for record in pilot["datasets"]:
        for claim in record["claims"]:
            if claim.get("conflict"):
                lines.append(f"- {record['provider']} / {record['dataset_id']} / {claim['field']}: {claim.get('conflict_detail')}; values remain separate.")
    lines += ["", "## Catalogue changes and full harvest", "", "| Provider | Prior IDs | Current IDs | Added | Not listed | Snapshot complete |", "|---|---:|---:|---:|---:|---|"]
    for p, r in sorted(inventory["providers"].items()):
        lines.append(f"| {p} | {r['baseline_count']} | {r['current_count']} | {len(r['added'])} | {len(r['missing_from_current'])} | {r['complete']} |")
    lines += ["", "| Provider | Records | Processing status | Baseline → after presence (assessed cohort) |", "|---|---:|---|---:|"]
    for p, r in sorted(harvest["providers"].items()):
        lines.append(f"| {p} | {r['datasets']} | {r['statuses']} | {r['baseline_presence_percent']}% → {r['after_presence_percent']}% |")
    lines += ["", f"Full-catalogue comparable text differences: {harvest.get('conflict_count', 0)}; details are retained in catalogue_conflicts.jsonl and require semantic review.", "", "CDS and ADS were queried through authenticated official collection APIs. One CDS record exposes its collection but returns 404 for both form and constraints, and is retained as a partial result. For catalogue-wide Marine processing the official Toolbox's cached-STAC item parser was used after a successful credential check; it is not an independent live `describe` query for every dataset. The 175 no-active-services results are not interpreted as confirmed data unavailability.", ""]
    marine = harvest["providers"]["cmems"]
    lines.append(f"Toolbox no-active-services reasons from the cached metadata: {marine.get('toolbox_inactive_reasons', {})}. Retirement dates are declarations about catalogue versions, not independent data-availability checks.")
    lines.append(f"Marine variable-scoped metadata coverage (distinct dataset-variable pairs): {marine.get('variable_scoped_claim_counts', {})}.")
    cf = marine.get("cf_standard_name_results", {})
    lines.append(f"CF table membership checks: {cf.get('statuses', {})}; table checksum: {cf.get('table_sha256')}; unit dimensional equivalence was not checked. An unrecognized name is not automatically invalid against another table version.")
    lines += ["", f"Normalized records: {normalization['dataset_counts']}; errors: {len(normalization['errors'])}. Dataset and variable availability remain unknown without independent verification. `catalogue_status` records listing status separately.", "", "## Execution, reproducibility and remaining work", "", "The live inventory used bounded concurrency, request pacing, retries and a separate metadata cache. The full pass used one isolated worker per provider, per-provider pacing, sanitized account-separated API caches, checksummed source snapshots and append-only per-provider checkpoints. A repeated run resumes successful unchanged records and retries failures. Current progress-file metrics reflect the latest run; earlier completed-run counts were overwritten before history retention was added. The 30-dataset pilot request counts above reflect the recorded live pass.", "", f"Automated tests: {str(test_count) + ' passed' if test_count is not None else 'not recorded in this report'}; the test suite runs with `conda run -n dataskunk python -m pytest -q`.", "", "CMEMS live API access across all records, UDUNITS-based unit equivalence, deeper CF validation, exact availability verification, and independently accessible NetCDF/GRIB metadata remain open. No scientific data was downloaded. Treat the 30-record pilot as targeted rather than representative. Generated reports and caches are Git-ignored and must be retained separately to reproduce this specific run.", "", "See `catalogue_field_audit.csv`, provider JSONL checkpoints, `normalized_catalogue.jsonl`, `catalogue_model.schema.json`, `normalization_summary.json`, and the pilot comparison for dataset-level evidence. `reports/catalogue/current_inventory.json` records additions, absences and source hashes."]
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, default=Path("reports/provider_api_authenticated/provider_api_results.json"))
    parser.add_argument("--inventory", type=Path, default=Path("reports/catalogue/current_inventory.json"))
    parser.add_argument("--harvest", type=Path, default=Path("reports/catalogue_harvest/catalogue_harvest_summary.json"))
    parser.add_argument("--normalization", type=Path, default=Path("reports/catalogue_harvest/normalization_summary.json"))
    parser.add_argument("--output", type=Path, default=Path("reports/catalogue_harvest/technical_report.md"))
    parser.add_argument("--test-count", type=int, help="Number of tests verified in the current run")
    args = parser.parse_args()
    build(args.pilot, args.inventory, args.harvest, args.normalization, args.output, args.test_count)
    print(f"Technical report: {args.output}")


if __name__ == "__main__": main()
