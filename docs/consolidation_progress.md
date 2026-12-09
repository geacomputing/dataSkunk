# Explorer Core consolidation progress

This file is the durable checkpoint for the consolidation requested on 2026-12-09.
Scientific data downloads, PostgreSQL, NCAR, downloader and web work are out of scope.

## Baseline

- Existing working tree contained the prior Explorer Core consolidation; it was retained.
- Offline suite before changes: 42 passed in the `dataskunk` environment.
- Previous benchmark: seven warm local JSONL queries took 4.28–5.07 s each; the snapshot store occupied 1.51 GB. These are historical observations, not current guarantees.
- Existing reports and metadata caches are ignored by Git; do not assume they are portable.
- Previously exposed Marine credential must be rotated if this has not already happened; never inspect or print credentials.

## Phases

1. Architecture/security: pending.
2. Query correctness: pending.
3. Independent reference benchmark: pending.
4. Targeted enrichment: pending.
5. Incremental synchronization: pending.
6. Reproducibility/performance: pending.

## Resume procedure

Read this file and `git status`, then run `conda run -n dataskunk python -m pytest -q -p no:cacheprovider` before continuing. Update this checkpoint with completed tests, commits, limitations and the next action. Do not mark reference evidence independently reviewed unless an actual review was performed.
