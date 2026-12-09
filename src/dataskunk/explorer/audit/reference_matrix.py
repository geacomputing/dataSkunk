"""Evaluate frozen independent source expectations against discovery behavior."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from dataskunk.core.models.metadata import CatalogueStatus, Dataset
from dataskunk.explorer.discovery.query import Query, evaluate
from dataskunk.explorer.sync.discovery import normalize_discovered

FIXTURE = Path("tests/fixtures/reference60_stac.jsonl")
CF = Path("tests/fixtures/cf95_reference_subset.json")
QUERIES = Path("config/reference_queries_v1.json")
EXPECTATIONS = Path("tests/fixtures/reference_expectations.jsonl")
MANIFEST = Path("tests/fixtures/reference_expectations.manifest.json")
ORACLE = Path("src/dataskunk/explorer/audit/reference_oracle.py")


def digest(value): return hashlib.sha256(value).hexdigest()


def run(output: Path, *, version=1):
    if version not in {1, 2}: raise ValueError("Unsupported reference version")
    expected_path = EXPECTATIONS if version == 1 else Path("tests/fixtures/reference_expectations_v2.jsonl")
    manifest_path = MANIFEST if version == 1 else Path("tests/fixtures/reference_expectations_v2.manifest.json")
    oracle_path = ORACLE if version == 1 else Path("src/dataskunk/explorer/audit/reference_oracle_v2.py")
    manifest = json.loads(manifest_path.read_bytes())
    inputs = {"fixtures_sha256": digest(FIXTURE.read_bytes()), "cf_subset_sha256": digest(CF.read_bytes()),
              "queries_sha256": digest(QUERIES.read_bytes()), "expectations_sha256": digest(expected_path.read_bytes()),
              "oracle_sha256": digest(oracle_path.read_bytes())}
    if version == 2:
        inputs["v1_oracle_sha256"] = digest(ORACLE.read_bytes())
    if any(manifest.get(key) != value for key, value in inputs.items()):
        raise ValueError("Reference input checksum mismatch")
    cf = json.loads(CF.read_bytes())
    if cf["source_sha256"] != manifest["cf_table_sha256"]: raise ValueError("CF reference checksum mismatch")
    queries = {item["id"]: Query(**{key: value for key, value in item.items() if key != "id"}) for item in json.loads(QUERIES.read_bytes())["queries"]}
    fixtures = {(item["provider"], item["dataset_id"]): item for item in (json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines())}
    models = {}
    for key, item in fixtures.items():
        row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], item["document"],
            inventory_path=FIXTURE, inventory_hash=inputs["fixtures_sha256"], inventory_timestamp=None,
            cf_table=cf["valid_units"], cf_checksum=cf["source_sha256"], cf_table_url=cf["source_url"])
        models[key] = Dataset.model_validate(row)
        # A portable historical fixture does not establish current listing.
        models[key].catalogue_status = CatalogueStatus.UNKNOWN
        models[key].catalogue_status_evidence = []
    rows = []; totals = Counter(); by_provider = defaultdict(Counter); by_query = defaultdict(Counter)
    for line in expected_path.read_text(encoding="utf-8").splitlines():
        expected = json.loads(line); key = (expected["provider"], expected["dataset_id"]); item = fixtures[key]
        if expected["source_sha256"] != item["source_sha256"] or expected["fixture_sha256"] != item["fixture_sha256"]:
            raise ValueError("Reference dataset checksum mismatch")
        actual = evaluate(models[key], queries[expected["query_id"]], cf["aliases"])
        match = actual["match"] if actual else "excluded"
        state = expected["expectation"]
        categories = ["cases", "expected_" + state, "actual_" + match]
        if state.startswith("supported_") and match == "excluded": categories.append("known_false_exclusion")
        if match == "confirmed":
            if state == "supported_confirmed": categories.append("confirmed_supported")
            elif state in {"supported_possible", "incompatible"}: categories.append("confirmed_overstated")
            else: categories.append("confirmed_unverified")
        if match == "possible" and state == "unknown": categories.append("possible_unverified")
        if match == "excluded" and state == "unknown": categories.append("exclusion_unverified")
        for category in categories:
            totals[category] += 1
            by_provider[key[0]][category] += 1
            by_query[expected["query_id"]][category] += 1
        rows.append({"provider": key[0], "dataset_id": key[1], "query_id": expected["query_id"], "source_sha256": item["source_sha256"],
                     "expectation": state, "evidence": json.dumps(expected["evidence"], ensure_ascii=False), "actual": match,
                     "criteria": json.dumps(actual["criteria"] if actual else {}, ensure_ascii=False), "review": ",".join(categories[3:])})
    if len(rows) != len(fixtures) * len(queries) or len(rows) != manifest["records"]:
        raise ValueError("Incomplete reference matrix")
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "reference_matrix.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    confirmed = totals["actual_confirmed"]
    lock = Path("config/locks/linux-64.explicit.txt")
    summary = {"audit_version": f"source-reference-{version}.0", "generated_at_utc": datetime.now(timezone.utc).isoformat(), "datasets": len(fixtures), "queries": len(queries),
               "totals": dict(totals), "providers": {key: dict(value) for key, value in by_provider.items()},
               "queries_detail": {key: dict(value) for key, value in by_query.items()},
               "confirmed_precision_conservative": round(totals["confirmed_supported"] / confirmed, 4) if confirmed else None,
               "inputs": {**inputs, "cf_table_sha256": cf["source_sha256"], "linux_lock_sha256": digest(lock.read_bytes())}, "matrix_sha256": digest(csv_path.read_bytes()),
               "limitation": "Independent source-evidence rules are conservative and machine-derived; unknowns are not negatives, and metadata does not verify scientific-data availability. Geometry uses the same Shapely library as discovery. Sparse manually reviewed cases do not constitute expert review of every matrix cell; five confirmed cases are too few for a robust population precision estimate."}
    (output / "reference_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    lines = ["# Independent source-evidence reference validation", "", f"Datasets: {len(fixtures)}; queries: {len(queries)}; cases: {len(rows)}.",
             f"Known source-supported false exclusions: {totals['known_false_exclusion']}; confirmed supported: {totals['confirmed_supported']}; confirmed overstated: {totals['confirmed_overstated']}; confirmed unverified: {totals['confirmed_unverified']}; possible unverified: {totals['possible_unverified']}.",
             f"Conservative confirmed precision: {summary['confirmed_precision_conservative']}; unverified confirmations are counted against this bound.", "",
             "This is a deterministic comparison against independent rules applied directly to cached provider metadata and a pinned CF subset. Only five cases are confirmed, so this is not a robust population precision estimate. Geometry uses the same Shapely library as discovery. The comparison does not prove availability or replace expert review of every cell. Unknown evidence remains unknown. See the CSV and JSON for source checksums, criterion outcomes and limitations."]
    (output / "reference_validation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("reports/reference_validation"))
    parser.add_argument("--version", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    summary = run(args.output, version=args.version)
    print(json.dumps({key: summary[key] for key in ("datasets", "queries", "totals", "confirmed_precision_conservative", "matrix_sha256")}, indent=2))


if __name__ == "__main__": main()
