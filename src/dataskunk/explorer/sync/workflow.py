"""Create a local versioned snapshot and incremental enrichment plan."""
from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path

from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.sync.store import SnapshotStore
from dataskunk.explorer.sync.discovery import prepare_new


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("reports/catalogue_harvest/normalized_catalogue.jsonl"))
    parser.add_argument("--inventory", type=Path, default=Path("reports/catalogue/current_inventory.json"))
    parser.add_argument("--store", type=Path, default=Path(".cache/explorer_catalogue/snapshots.sqlite3"))
    parser.add_argument("--output", type=Path, default=Path("reports/explorer_core"))
    parser.add_argument("--stac-cache", type=Path, default=Path(".cache/stac"))
    parser.add_argument("--offline", action="store_true", help="Use cached metadata only")
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--interval", type=float, default=0.25)
    args = parser.parse_args()
    start = time.perf_counter()
    inventory_bytes = args.inventory.read_bytes()
    snapshot_info = json.loads(inventory_bytes)
    completeness = {p: v["complete"] for p, v in snapshot_info["providers"].items()}
    listed = {p: {r["identifier"] for r in v.get("current", [])} for p, v in snapshot_info["providers"].items()}
    known = set()
    with args.input.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            known.add((row["provider"]["identifier"], row["identifier"]))
    new_records, discovery_errors = asyncio.run(prepare_new(snapshot_info, known, args.stac_cache,
        inventory_path=args.inventory, inventory_hash=digest(inventory_bytes), offline=args.offline,
        concurrency=args.concurrency, interval=args.interval))
    for error in discovery_errors:
        completeness[error["provider"]] = False
    def records():
        with args.input.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                provider, identifier = row["provider"]["identifier"], row["identifier"]
                if completeness.get(provider):
                    status = "listed" if identifier in listed[provider] else "not_listed"
                    if row.get("catalogue_status") != status:
                        row["catalogue_status"] = status
                        row["catalogue_status_evidence"] = [{"value": status, "status": "valid", "provenance": {
                            "source": str(args.inventory), "checksum": digest(inventory_bytes),
                            "retrieved_at": snapshot_info.get("generated_at"), "method": "identifier comparison against refreshed STAC inventory", "origin": "derived"}}]
                yield row
        yield from new_records
    store = SnapshotStore(args.store)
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
    result = {"snapshot_id": snapshot, "created": created, "changes": dict(Counter(c[2] for c in changes)), "enrichment_candidates": len(plan), "new_stac_records": len(new_records), "discovery_errors": discovery_errors, "seconds": round(time.perf_counter() - start, 3), "store_bytes": args.store.stat().st_size, "inventory_sha256": digest(inventory_bytes), "providers_complete": completeness, "previous_runs": history}
    benchmark_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__": main()
