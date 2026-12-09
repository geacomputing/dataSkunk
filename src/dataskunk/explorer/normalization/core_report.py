"""Produce evidence-linked Explorer Core consolidation reports."""
from __future__ import annotations

import argparse
import json
import os
import platform
from datetime import datetime, timezone
from pathlib import Path

from dataskunk.explorer.enrichment.base import digest


def run(directory: Path, catalogue: Path, test_count: int | None = None):
    def read(name): return json.loads((directory / name).read_bytes())
    marine, science, quality = read("marine_verification_summary.json"), read("scientific_audit_summary.json"), read("quality_summary.json")
    query, sync = read("query_benchmark.json"), read("sync_benchmark.json")
    if science["catalogue_sha256"] != digest(catalogue.read_bytes()): raise ValueError("Scientific audit does not match normalized catalogue")
    historical = science.get("historical_marine_scope", {})
    lines = ["# Scientific metadata quality report", "", f"Generated: {datetime.now(timezone.utc).isoformat()}.", "", f"Normalized catalogue: {science['dataset_count']} datasets and {science['variable_count']} variable entries; SHA-256 `{science['catalogue_sha256']}`.", "", "## Historic Marine CF names", "", f"The exact earlier scope contains {historical.get('claim_count', 0)} distinct dataset-variable-name claims. CF v93: {historical.get('cf93', {})}; CF v95: {historical.get('cf95', {})}; transitions: {historical.get('transitions', [])}. The change in vocabulary version explains only the names newly accepted in v95. Other names require source-specific review and are not automatically corrected.", "", "Most common unrecognized names:"]
    lines += [f"- `{name}`: {count} claims" for name,count in historical.get("unrecognized_names", [])[:12]]
    lines += ["", "Syntactically invalid name strings (all preserved for review):"]
    lines += [f"- `{name}`: {count} claims" for name,count in historical.get("invalid_syntax_names", [])] or ["- None found."]
    lines += ["", "## Units and classifications", "", f"All-catalogue distinct CF claims: v93 {science['cf93']}, v95 {science['cf95']}. UDUNITS checks for source-matched variable name/unit pairs: {science['unit_checks']}. Unknown includes unparseable units and unhandled modifier or cell-method context. Incompatible means dimensional mismatch under the selected CF table, not a proven error in the scientific data.", "", f"Evidence-based dataset classifications: {science['classifications']}. Labels marked possible are not ground truth; absent labels mean unknown. CF discrete sampling geometry is based on explicit feature types or roles, not titles.", "", "## Independent quality measures", "", f"Dataset field presence: {quality['dataset_field_presence']}", "", f"Claim structural validity: {quality['claim_validity']}", "", f"Semantic review of text differences: {quality['semantic_conflicts']}", "", f"Metadata search readiness: {quality['dataset_metadata_readiness']}", "", f"Variable-level metadata: {quality['variable_metadata']}", "", quality["definition"], "", "All original claims, per-variable checks and provenance remain in the normalized catalogue and scientific_variable_audit.jsonl. Some comparisons remain unknown; conflicts are not silently resolved."]
    lines += ["", "## Unit mismatches requiring review", ""]
    lines += [f"- `{row['standard_name']}`: `{row['observed_unit']}` versus `{row['canonical_unit']}` ({row['count']} claims)" for row in science.get("unit_mismatches", [])] or ["- None found."]
    (directory / "scientific_metadata_quality.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    limitations = ["# Provider-specific limitations", "", f"Marine: {marine['products']} product IDs; live Toolbox status {marine['product_query_status']}; dataset results {marine['dataset_query_status']}. Published service metadata: {marine['service_metadata']}. The catalogue declares {marine['retired_in_past']} past retirements; {marine['possible_successors_for_retired']} have possible later same-product/base/part successors with service metadata. These are candidates, not verified equivalences. Actual data availability is unknown.", "", "CDS and ADS: request forms and constraints describe possible selections, not independently verified data access. Many scientific units, CF names, CRS and spatial/temporal resolutions are not published in the interrogated collection metadata. Authentication was tested previously, but this consolidation did not retrieve scientific data.", "", "Marine Toolbox uses public metadata, not authenticated verification of data access. ProductNotFound is recorded as not-in-Toolbox rather than treating it as evidence that the underlying dataset is unavailable. GRIB and NetCDF file headers were not downloaded. Provider versions, grid topology and feature types often lack explicit sufficient evidence."]
    (directory / "provider_limitations.md").write_text("\n".join(limitations) + "\n", encoding="utf-8")
    benchmarks = ["# Explorer Core benchmarks", "", f"Host: {platform.system()} {platform.machine()}, Python {platform.python_version()}, reported logical CPUs {os.cpu_count()}. Local JSONL scans; results depend on CPU load and filesystem cache.", "", "| Query | Seconds | Returned | Match categories |", "|---|---:|---:|---|"]
    for name,value in query.items(): benchmarks.append(f"| {name} | {value['seconds']} | {value['returned']} | {value['matches']} |")
    benchmarks += ["", f"Latest snapshot operation: {sync['seconds']} seconds, {sync['store_bytes']} bytes, created={sync['created']}, changes={sync['changes']}. Previous runs: {sync.get('previous_runs', [])}.", "", "`modified` includes changes to normalized schema or enrichment, not necessarily provider metadata; source changes are reported separately and drive the incremental enrichment plan. Snapshot benchmarks include JSON parsing, hashing and local SQLite I/O; queries scan the entire normalized JSONL without a spatial index. Timings are not guarantees for larger catalogues.", "", f"Automated tests: {str(test_count) + ' passed' if test_count is not None else 'not recorded'}. Benchmark and quality inputs are local metadata only."]
    (directory / "benchmarks.md").write_text("\n".join(benchmarks) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("reports/explorer_core"))
    parser.add_argument("--catalogue", type=Path, default=Path("reports/catalogue_harvest/normalized_catalogue.jsonl"))
    parser.add_argument("--test-count", type=int)
    args = parser.parse_args()
    run(args.directory, args.catalogue, args.test_count)
    print(f"Explorer Core reports: {args.directory}")


if __name__ == "__main__": main()
