"""Compare complete query results between a snapshot and its projection."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from dataskunk.explorer.discovery.benchmark import benchmark_queries
from dataskunk.explorer.discovery.projection import verify_fresh
from dataskunk.explorer.discovery.query import search


def verify(source, projection):
    if not verify_fresh(source, projection):
        raise ValueError("Missing, stale or corrupt projection manifest")
    report = {}
    for name, query in benchmark_queries().items():
        start = time.perf_counter()
        original = list(search(source, query))
        source_seconds = time.perf_counter() - start
        start = time.perf_counter()
        projected = list(search(projection, query))
        projection_seconds = time.perf_counter() - start
        report[name] = {"identical": original == projected, "results": len(original),
                        "source_seconds": round(source_seconds, 3), "projection_seconds": round(projection_seconds, 3)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("projection", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = verify(args.source, args.projection)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if not all(row["identical"] for row in result.values()):
        raise SystemExit(1)


if __name__ == "__main__": main()
