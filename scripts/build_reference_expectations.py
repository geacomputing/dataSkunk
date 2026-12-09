"""Generate source-only reference expectations without the discovery engine."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from dataskunk.explorer.audit.reference_oracle import source_expectation

FIXTURE = Path("tests/fixtures/reference60_stac.jsonl")
CF = Path("tests/fixtures/cf95_reference_subset.json")
QUERIES = Path("config/reference_queries_v1.json")
OUTPUT = Path("tests/fixtures/reference_expectations.jsonl")
ORACLE = Path("src/dataskunk/explorer/audit/reference_oracle.py")


def digest(value): return hashlib.sha256(value).hexdigest()


def main():
    cf = json.loads(CF.read_bytes())
    queries = json.loads(QUERIES.read_bytes())["queries"]
    counts = Counter(); records = 0
    with OUTPUT.open("w", encoding="utf-8") as target:
        for line in FIXTURE.read_text(encoding="utf-8").splitlines():
            item = json.loads(line); document = item["document"]
            raw = json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
            if digest(raw) != item["fixture_sha256"] or document.get("id") != item["dataset_id"]:
                raise ValueError("Invalid source fixture checksum or identity")
            for query in queries:
                result = source_expectation(document, query, cf)
                counts[result["expectation"]] += 1
                row = {"provider": item["provider"], "dataset_id": item["dataset_id"], "source_sha256": item["source_sha256"],
                       "fixture_sha256": item["fixture_sha256"], "query_id": query["id"], **result}
                target.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                records += 1
    manifest = {"method": "independent source-evidence oracle; not independently verified data availability",
                "fixtures_sha256": digest(FIXTURE.read_bytes()), "cf_subset_sha256": digest(CF.read_bytes()),
                "oracle_sha256": digest(ORACLE.read_bytes()),
                "cf_table_sha256": cf["source_sha256"], "queries_sha256": digest(QUERIES.read_bytes()),
                "expectations_sha256": digest(OUTPUT.read_bytes()), "records": records, "expectations": dict(counts)}
    OUTPUT.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__": main()
