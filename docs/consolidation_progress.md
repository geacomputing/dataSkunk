# Explorer Core consolidation progress

This file is the durable checkpoint for the consolidation requested on 2026-12-09.
Scientific data downloads, PostgreSQL, NCAR, downloader and web work are out of scope.

## Baseline

- Existing working tree contained the prior Explorer Core consolidation; it was retained.
- Offline suite before changes: 42 passed in the `dataskunk` environment.
- Previous benchmark: seven warm local JSONL queries took 4.28–5.07 s each; the snapshot store occupied 1.51 GB. These are historical observations, not current guarantees.
- Existing reports and metadata caches are ignored by Git; do not assume they are portable.
- Previously exposed Marine credential must be rotated if this has not already happened; never inspect or print credentials.

## Phases (current status)

1. Architecture/security: provider clients are isolated or use explicit rate-limited metadata transports; no production global Requests monkeypatching or logging suppression remains. POSIX portability, independent security review and pinned private Marine parser compatibility remain open.
2. Query correctness: variable-bound evaluation, conflict handling and timezone uncertainty are implemented; independent coverage is partial and non-Gregorian calendars remain open.
3. Independent reference benchmark: 60 portable datasets including all ADS and 50 queries have a frozen, source-derived 3,000-case comparison. Source assertions cover 39 datasets; full expert review remains open and five confirmed cases are insufficient for a population precision claim.
4. Targeted enrichment: Celsius and variable provenance corrections were applied, all 2,024 records were re-normalized and scientific audits rerun; remaining provider-specific gaps need targeted investigation.
5. Incremental synchronization: durable leased queue, new STAC ingestion, lifecycle transitions, provider enrichment and a checksummed 2,024-record reconciled discovery view are implemented. Unfinished cache misses and identity mismatches remain pending. Additional live change and crash testing, conflict review and storage reduction remain open.
6. Reproducibility/performance: sanitized source fixtures, Linux SHA-256 lock and checksum-verified projection exist; see `synchronization_benchmarks.md` for current measurements. Cross-platform locks, a clean installation, broader benchmarks and snapshot storage improvements remain open.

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

## Marine client isolation and refreshed provider pilot

- Eliminated production Requests monkeypatching and process-wide logging suppression. Marine authentication runs in a private process using the official token/userinfo endpoints with parent-coordinated per-request pacing. Because Toolbox login has no session hook, this follows its pinned authentication flow rather than calling the high-level login method.
- Public Marine metadata now uses a JSON-only allowlisted connection and pinned Toolbox parser functions, with bounded retries, no redirects and no global state changes. The non-public parser dependency is version-sensitive. A live Mediterranean record matched all eight previously cached variable/service tuples; authentication and metadata retrieval succeeded (66 claims, seven metered requests).
- Refreshed 30-record pilot: CDS 10/10, ADS 10/10 and Marine 10/10; 52, 52 and 44 requests respectively. A real-credential variant scan of 34 pilot report/cache files found zero hits. One-product live verification used 57 requests; cached replay used zero. No scientific data was requested.
- Full offline suite: 81 passed. Independent reference assertions remain sparse (39 of 60 datasets); the provider enrichment queue is still not wired end to end. POSIX process pipes and pinned non-public Marine Toolbox APIs remain portability/maintenance limitations.

## Durable provider enrichment worker

- A leased worker verifies the source snapshot, retrieves or replays cached provider claims, preserves conflict details, and atomically stores both the previous normalized record and a new STAC-plus-provider candidate before acknowledging a task. Failures are recorded as fixed categories and remain pending. Original API response checksums are unavailable; sanitized extracted-claim hashes are recorded separately instead of assigning the STAC checksum to API claims.
- Live verification on one dataset per provider completed 3/3 with seven metadata requests per provider. Offline replay completed 3/3 with zero requests and identical candidate and prior normalized records; the replay took 0.666 s, used a 2,726,569-byte API cache and a 19,542,016-byte local store. One ADS conflict was retained. A six-file real-credential variant scan found zero hits.
- Full offline suite: 84 passed. The previous and new records are deliberately not silently merged; authoritative cross-source reconciliation and publishing to the query projection remain open, as does duplicate-storage reduction.

## Reconciled discovery publication

- Added a loss-aware reconciler that preserves previous and candidate claims and provider extensions, marks unresolved differences, retains conflicting availability as unknown, and publishes a deterministic checksummed view. A changed normalized record is requeued; stale results are not applied. Cache misses during offline runs remain pending and do not imply data unavailability.
- Published the three-provider worker sample: all three results applied, no stale results; two ADS temporal differences and one Marine temporal-resolution difference remain explicitly unresolved. A projection of the merged view matched complete results for all seven benchmark queries. The source snapshots and candidate records remain available.
- The full-catalogue view and loss-aware merge need broader independent review; API response bytes remain unavailable, and the worker stores prior and candidate records separately, increasing storage. Full suite: 90 passed.

## Current checkpoint: reference matrix and Marine retry

- The URL sanitizer now parses URLs embedded in prose without treating trailing prose as part of the authority; malformed URLs fail closed. Regression tests cover malformed URLs, unclosed brackets and credential-bearing URLs. Cache lookup occurs before parsing the source on offline tasks.
- All 86 affected Marine STAC documents sanitized; an offline retry returned 86 cache misses and left all 86 pending. A live retry completed 71; a further retry established that the remaining 15 could not match the exact requested identifier/version in the Toolbox result. They remain pending, without claiming the dataset is unavailable. Two live runs made 386 and 77 metadata requests; no scientific data was requested.
- The reconciled snapshot contains 2,024 records, with 243 provider results applied and none stale. A complete-result comparison matched source and projection for seven queries. See `synchronization_benchmarks.md`.
- The portable 60-by-50 source-evidence matrix compares frozen independent source expectations against the engine. Five confirmed results were supported, no source-supported match was excluded, and 51 possible results could not be verified by the oracle. Most source expectations (2,826/3,000) are unknown. This does not constitute expert review of every case or establish scientific-data availability; see `reference_validation.md`.
- A zero-width published bounding box no longer establishes spatial exclusion. A bounded scan of 257 cache/report files detected no configured credential variants. This does not replace independent security review.
- The updated checked projection's 21-sample warm p95 was 1.620 s (range 1.418–1.780 s). The full repository test run in `dataskunk` passed 97 tests in 50.94 s. Independent expert review and broader host/workload tests remain open.

## Phase II scientific interpretation checkpoint

- Reproduced all 12 diagnostics on the original and reconciled 2,024-record catalogues. After loss-aware reinterpretation, the SST variable/geography query has 30 possible rather than 19; the full hourly SST query still has 2,024 unknowns. Known variable identity is now usable to rank unresolved candidates without promoting their match status.
- Added preserved 0–360 longitude normalization, fixed-duration vocabulary, CRS-supported angular units, latitude-dependent geodesic resolution estimates, explicit sampled-level versus extent evidence, and conditional request-row interpretation. Original source claims and frozen v1 reference outcomes remain intact.
- A same-cohort v2 source oracle independently recognizes two additional evidence patterns: 79 former unknown expectations become supported possible; five confirmations remain too few for a reliable precision estimate. See `phase2_scientific_reliability.md` for measured outcomes and unresolved scientific gaps.
- Seven full versus projected query comparisons matched. The final checked warm-query p95 across 21 runs was 1.778 s (1.480–1.818 s), on the existing host. These small samples do not establish production throughput.
- Full repository test run: 143 passed in 157.10 s, including collection of local catalogue-scanning experiments. The `tests/` suite separately passed 143 in 6.71 s. See the Phase II report for unresolved evidence and precision limits.
