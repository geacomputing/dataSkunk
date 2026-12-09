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
3. Independent reference benchmark: 60 portable unreviewed candidates selected (all 16 ADS); scientific review and at least 20 independent gold queries remain open.
4. Targeted enrichment: explicit Celsius spellings repaired and full offline scientific audit rerun; provider extraction and regeneration of normalized claims remain open.
5. Incremental synchronization: transactional durable queue, leases, stale-worker protection and per-source checksum detection implemented and tested; automatic ingestion and harvester queue integration remain open.
6. Reproducibility/performance: portable candidate manifest, comparable cohort metrics and compact query projection implemented; projection 0.92–1.20 s across seven samples with matching results. A platform-specific SHA-256 Conda lock was captured; an offline dry-run succeeded against the local package cache. Cross-platform locks, clean-environment installation, robust p95 and snapshot storage improvements remain open.

## Resume procedure

Read this file and `git status`, then run `conda run -n dataskunk python -m pytest -q -p no:cacheprovider` before continuing. Update this checkpoint with completed tests, commits, limitations and the next action. Do not mark reference evidence independently reviewed unless an actual review was performed.

## Latest checkpoint

- Baseline committed as `0d10d91`; baseline tests: 42 passed.
- Variable-bound query regressions and full suite: 45 passed.
- Benchmark command needs `PYTHONPATH=src` unless the package is installed.
- Next: independently test the query changes; review incomplete variable-list exclusion and conflict handling; complete provider isolation and remaining phases.

## Consolidation checkpoint after partial implementation

- Full offline suite: 50 passed. Details and benchmark limits: `docs/consolidation_technical_report.md`.
- New durable queue is not wired to the harvesting worker: do not mark queued tasks complete without processing and recording success. On upgrading an older snapshot store, existing observed records are conservatively queued once.
- Reference candidates are **not** reviewed ground truth. Do not report precision or false-exclusion acceptance results from them.
- Resume with provider isolation and actual independent reference review; then connect queue to complete ingestion, lock dependencies, regenerate the normalized scientific audit, benchmark repeatedly and issue a final report.

## Latest continuation

- Added 20 explicitly unreviewed query designs and broadened the reference candidates towards drifter, Argo, glider and profile products; no expected answers or scientific classifications are inferred from names.
- Added unique lease tokens to prevent stale completion when a worker name is reused; concurrent worker and recovery regressions pass.
- Captured `config/locks/linux-64.explicit.txt` (361 conda packages, SHA-256 hashes, no pip-only packages); local offline dry-run succeeded.
- Full offline suite: 54 passed. The core acceptance criteria and provider isolation remain open.

## Latest offline fixture and benchmark checkpoint

- Added sanitized cached STAC fixtures for all 60 candidates. Original and sanitized hashes are separately recorded, and an offline integration test normalizes all 60. These fixtures are provider evidence, not reviewed query answers.
- Verified projection queries now check source and projection checksums first. A 21-sample warm run (7 queries × 3) had nearest-rank p95 1.550 s, including hash checks; full result equality was verified separately for the seven queries.
- Full offline suite: 58 passed. Provider client isolation, independent scientific ground truth, complete synchronization and remaining limitations are still open.

## Cached Marine parser isolation

- Removed process-wide logging/output suppression from the public cached-STAC parsing path; a real sanitized Marine fixture produced 66 claims and the full suite passed 59 tests. Authenticated/live client paths still use global suppression/interception and remain a security priority.

## New-record synchronization checkpoint

- The sync workflow now ingests newly listed STAC records from cache or allowlisted official catalogue URLs, with bounded metadata requests, no redirects and sanitized cache writes. Missing/invalid new records mark the provider snapshot incomplete.
- Newly ingested records enter the durable enrichment queue; removals cancel unfinished work and relisting requeues it. This is STAC-only ingestion: the baseline-specific provider harvester is not yet wired to lease and acknowledge new queue records.
- Offline integration tests cover insert, replay, removal and re-add; a fake online response tests secret scrubbing. A replay of the actual 2,024-record inventory found zero new IDs, preserved 2,024 pending tasks and took 30.679 seconds. Full suite: 64 passed.

## CF matching and partial source review

- A structurally valid but unrecognized or unvalidated CF name cannot yield a confirmed scientific-variable match; unresolved CF conflicts also remain unknown. Variable IDs remain independently searchable with their evidence basis and provenance.
- Added 20 manually checked variable identity assertions from 10 Marine STAC documents. They verify published claims and offline behavior, not data availability, CF validity, or the required cross-provider multidimensional reference benchmark.
- Projection format was incremented to v2 to retain identifier provenance; full result equality was verified across the seven benchmark queries. Full suite: 67 passed.

## Provenance and full re-normalization

- Fixed variable claim/identifier provenance scope and source paths, including top-level cube metadata and alternate `units`, `standard_name` and `description` keys. Extraction-path-only corrections no longer count as provider source changes.
- Re-normalized all 2,024 cached datasets into a separate report location; no errors. Reran scientific audit and quality report; Marine variable checks now show 9,212 equivalent, 4,973 unknown and 15 incompatible.
- Conflicting spatial/temporal metadata no longer causes confirmed matches or definite exclusions. Full suite: 69 passed. Final checked-projection comparison and timings are being rerun after these changes.

## Final checked benchmark for this checkpoint

- On the separately re-normalized 2,024-record snapshot, complete results from the v2 projection matched the source for all seven benchmark queries. In 21 warm runs including verification of both SHA-256 checksums, nearest-rank p95 was 1.643 s (range 1.329–1.656 s). This is a local benchmark, not a guarantee for other workloads.
- 20 manually reviewed positive variable identity assertions cover 10 Marine datasets only. The 60-dataset cross-provider scientific ground truth and 20 multidimensional query answers remain incomplete.
- Next critical actions: isolate authenticated/live provider clients without global process mutation, connect durable queue tasks to provider enrichment and normalization, and complete independent cross-provider reference review.

## Resume: timestamp uncertainty

- Preserved the in-progress change: source timestamps without timezone offsets no longer become implicit UTC for temporal or lifecycle matching or quality reconciliation. The `dataskunk` offline suite passes 70 tests.

## ECMWF provider process isolation

- CDS and ADS official clients now run in private persistent child processes. Credentials travel through pipes rather than command-line arguments, SDK output remains in the child, and every actual request is paced by the parent shared limiter. Worker failure returns fixed statuses. Synthetic tests cover raw credential output, redaction, parent logging state, concurrent calls, worker death and request accounting.
- Live checks: datastores and cdsapi clients authenticated for both providers (2 metered requests each). ERA5 and CAMS metadata-only retrievals succeeded (9 and 10 claims; 7 requests each). No scientific data was requested.
- Full offline suite: 70 passed. Marine live client still uses global suppression/interception; independent scientific reference review remains incomplete. The child transport currently requires POSIX pipe selection.

## Cross-provider source assertions

- Added 20 manually specified spatial-temporal source checks across all 16 ADS collections and four CDS datasets. The independent expected outcomes come from stored provider bbox/interval evidence, not from discovery output. All 20 matched; malformed 0–360 bounds remain unknown.
- Together with the 20 Marine variable identity assertions this is partial source review, not a fully reviewed 60-dataset/20-multidimensional-query truth matrix; no global precision claim is made.

## Multidimensional and CF evidence checkpoint

- Added 20 manually specified variable-bound spatial, temporal, resolution and vertical assertions from ten Marine source records; all matched expected possible/unknown results. Nine further source assertions cover missing pressure, altitude, model-level and observation-feature evidence without relying on titles.
- Added two independently extracted CF v95 aliases, linked to the official table checksum, and verified them against a published Marine variable. Across these and earlier assertions, 39 of the 60 candidates have at least one source-reviewed check (16 ADS, 9 CDS, 14 CMEMS). This is not a full 60-by-20 ground-truth matrix; no global precision claim is made.
- Current warm benchmark after timezone handling: 21 checked queries, nearest-rank p95 1.601 s (range 1.338–1.638 s); a quality report ran concurrently near the start. Full offline suite: 74 passed. Marine live process isolation and durable queue worker integration remain open.
