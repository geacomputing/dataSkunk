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

1. Architecture/security: diagnosed; **open**. Marine Toolbox has no public per-request session injection hook; removing its global interceptor without a replacement would drop request-level pacing. Process-wide output/logging controls also need isolated-client redesign. Do not mark complete.
2. Query correctness: in progress. Variable-bound candidate evaluation and scoped evidence added; synthetic regression suite passes. Independent reference evidence, conflict/partial-list semantics and performance remain open. See `docs/query_semantics.md`.
3. Independent reference benchmark: pending.
4. Targeted enrichment: pending.
5. Incremental synchronization: pending.
6. Reproducibility/performance: pending.

## Resume procedure

Read this file and `git status`, then run `conda run -n dataskunk python -m pytest -q -p no:cacheprovider` before continuing. Update this checkpoint with completed tests, commits, limitations and the next action. Do not mark reference evidence independently reviewed unless an actual review was performed.

## Latest checkpoint

- Baseline committed as `0d10d91`; baseline tests: 42 passed.
- Variable-bound query regressions and full suite: 45 passed.
- Benchmark command needs `PYTHONPATH=src` unless the package is installed.
- Next: independently test the query changes; review incomplete variable-list exclusion and conflict handling; complete provider isolation and remaining phases.
