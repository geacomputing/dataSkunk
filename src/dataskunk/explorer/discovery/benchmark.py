"""Run reproducible, metadata-only discovery benchmarks."""
from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter
from pathlib import Path

from dataskunk.explorer.discovery.query import Query, search, search_projected


def benchmark_queries():
    return {
        "variable": Query(variable="sea_water_temperature"),
        "mediterranean_time": Query(bbox=(-6, 30, 36, 46), temporal=("2020-01-01", "2020-12-31")),
        "vertical_pressure": Query(vertical=("pressure", 500, 1000, "hPa")),
        "classification": Query(classification="trajectory"),
        "hourly_resolution": Query(temporal_resolution=(0, 1, "hours")),
        "geometry": Query(geometry={"type": "Polygon", "coordinates": [[[10, 34], [20, 34], [20, 40], [10, 40], [10, 34]]]}),
        "access_method": Query(access_method="timeChunked"),
    }


def run(path, output, source=None, repeats=1):
    if repeats < 1:
        raise ValueError("repeats must be positive")
    results = {}
    for label, query in benchmark_queries().items():
        timings, expected_counts = [], None
        for _ in range(repeats):
            start = time.perf_counter()
            results_iterator = search_projected(source, path, query) if source else search(path, query)
            counts = Counter(result["match"] for result in results_iterator)
            timings.append(round(time.perf_counter() - start, 3))
            if expected_counts is not None and counts != expected_counts:
                raise RuntimeError("Query results changed across benchmark repetitions")
            expected_counts = counts
        ordered = sorted(timings)
        results[label] = {"seconds": timings[-1], "timings_seconds": timings, "p95_seconds": ordered[math.ceil(0.95 * len(ordered)) - 1], "matches": dict(counts), "returned": sum(counts.values())}
    output.mkdir(parents=True, exist_ok=True)
    (output / "query_benchmark.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue", type=Path, default=Path("reports/catalogue_harvest/normalized_catalogue.jsonl"))
    parser.add_argument("--source", type=Path, help="Verify the projection against this normalized source on every query")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output", type=Path, default=Path("reports/explorer_core"))
    args = parser.parse_args()
    print(json.dumps(run(args.catalogue, args.output, args.source, args.repeats), indent=2))


if __name__ == "__main__": main()
