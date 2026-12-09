"""Create a local versioned snapshot and incremental enrichment plan."""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path

from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.sync.store import SnapshotStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("reports/catalogue_harvest/normalized_catalogue.jsonl"))
    parser.add_argument("--inventory", type=Path, default=Path("reports/catalogue/current_inventory.json"))
    parser.add_argument("--store", type=Path, default=Path(".cache/explorer_catalogue/snapshots.sqlite3"))
    parser.add_argument("--output", type=Path, default=Path("reports/explorer_core"))
    args = parser.parse_args()
    snapshot_info = json.loads(args.inventory.read_bytes())
    completeness = {p: v["complete"] for p, v in snapshot_info["providers"].items()}
    def records():
        with args.input.open(encoding="utf-8") as handle:
            for line in handle: yield json.loads(line)
    start = time.perf_counter(); store = SnapshotStore(args.store)
    try:
        snapshot, changes, created = store.ingest(records(), completeness)
        # Queue is authoritative across snapshots and repeated runs. Never
        # replace unfinished work with an empty plan on an unchanged ingest.
        plan = store.pending_enrichment()
    finally: store.close()
    args.output.mkdir(parents=True, exist_ok=True)
    benchmark_path = args.output / "sync_benchmark.json"
    history = []
    if benchmark_path.exists():
        try:
            previous = json.loads(benchmark_path.read_bytes())
            history = previous.get("previous_runs", []) + [{key: previous.get(key) for key in ("snapshot_id", "created", "changes", "seconds", "store_bytes")}]
        except (OSError, ValueError): pass
    plan_path = args.output / "incremental_enrichment_plan.json"
    temporary = plan_path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"snapshot_id": snapshot, "datasets": plan}, indent=2) + "\n", encoding="utf-8")
    temporary.replace(plan_path)
    result = {"snapshot_id": snapshot, "created": created, "changes": dict(Counter(c[2] for c in changes)), "enrichment_candidates": len(plan), "seconds": round(time.perf_counter() - start, 3), "store_bytes": args.store.stat().st_size, "inventory_sha256": digest(args.inventory.read_bytes()), "providers_complete": completeness, "previous_runs": history}
    benchmark_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__": main()
