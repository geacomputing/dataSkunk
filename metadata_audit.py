#!/usr/bin/env python3
"""Run the Data Skunk metadata audit using local files only."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from dataskunk.explorer.audit.engine import run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=Path("reports/stac_metadata_assessment.json"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/stac"))
    parser.add_argument("--output", type=Path, default=Path("reports/audit"))
    args = parser.parse_args()
    run(args.report, args.cache, args.output)
