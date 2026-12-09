# Explorer Core consolidation: intermediate technical report

This is a checkpoint, not a completion report. It describes the local 2,024-dataset snapshot used on 2026-12-09; results do not establish current service or scientific-data availability. Raw caches and generated reports are local and Git-ignored.

## Changes and measurements

- Variable-constrained searches evaluate spatial, temporal, resolution and vertical criteria on the same variable. Variable-scoped provenance is returned, and a partial variable inventory cannot justify an exclusion. The current semantics and remaining limitations are in `query_semantics.md`.
- An atomic local work queue persists unfinished enrichment across unchanged snapshots. Leases recover after interruption and revision tokens prevent stale workers from completing newer work. Source change detection includes source-scoped provenance checksums. The existing harvest runner is **not yet connected** to lease/acknowledgement operations and newly discovered IDs are not automatically ingested.
- Explicit `degree C` / `degrees C` are interpreted as Celsius; ambiguous bare `C` is unknown for temperature. In a full offline scientific audit, dimensional checks changed from 9,220 equivalent / 2,676 unknown / 29 incompatible to 9,232 / 2,678 / 15. This reflects interpretation of unit strings, not changes in source data. The original normalized catalogue's stored variable validation has not yet been regenerated; its readiness statistics remain stale.
- Before/after field presence now uses the same assessed dataset-field cohort. For CMEMS both denominators are 49,779 and both present counts are 31,179. Presence is not validity or operational usefulness.
- A compact query projection is 148,043,834 bytes for this snapshot. In one seven-query warm run, the full catalogue took 4.49–5.18 seconds per query and the projection 0.92–1.20 seconds. Complete result objects were identical for all seven queries. This is a small sample, not a statistically robust p95, and timing excludes source/projection checksum verification. The projection still scans linearly; callers must check `verify_fresh` against the original snapshot before relying on it.
- A fresh local snapshot took 17.01 seconds and 546,340,864 bytes. An unchanged replay took 27.97 seconds and retained all 2,024 unfinished queue entries. Snapshot storage duplication and repeat-ingest performance have not yet been reduced.
- The current `dataskunk` offline suite passes 59 tests. Synthetic cache tests include plain, URL-encoded and base64 credential canaries; this is not a comprehensive credential-security audit.

## Reference set and outstanding acceptance criteria

`config/reference60_candidates.json` contains portable source excerpts, URLs and checksums for 16 ADS, 22 CDS and 22 CMEMS candidates. `tests/fixtures/reference60_stac.jsonl` holds sanitized source documents; an offline integration test validates the fixture hashes and normalizes all 60. Original source checksums are recorded separately from sanitized fixture checksums. These are **unreviewed candidates**, not independent reference answers. The separate `config/reference_query_candidates.json` contains 20 unreviewed query designs. Neither file establishes independently reviewed expected answers, precision or zero false exclusions. Manual scientific review against provider evidence is still required.

The following remain open: isolate official clients without global process-wide monkeypatching or logging suppression while retaining request-level pacing; finish query semantics and independent validation, especially conflicting dataset/variable metadata and calendars; connect the durable queue to ingestion and workers; handle newly discovered datasets end to end; complete provider-specific extraction; regenerate normalized variable validation; validate installation of the Linux dependency lock on a clean environment and create locks for other platforms; and measure repeated warm performance including integrity checks. Real provider limitations and unknowns must remain explicit.

A previous diagnostic exposed an encoded Marine credential. Rotate it if not already done. No scientific data was downloaded for this checkpoint.

The captured Linux Conda explicit lock includes SHA-256 hashes for 361 packages; an offline dry-run succeeded using the local package cache. It is not a clean-install or cross-platform verification. The queue now uses a fresh random token for each lease, including when a worker identity is reused.

A later warm run executed each of the seven queries three times using `search_projected`, which verifies both source and projection SHA-256 checksums before each query. Across 21 measurements, nearest-rank p95 was 1.550 s (range 1.266–1.631 s) on the existing host. This meets the stated latency target for this small benchmark only; results and performance on other workloads or hosts are not established. The seven query outputs were compared in full with the original catalogue separately.

Public cached Marine STAC parsing no longer alters global logging or output streams; authenticated/live provider operations still need isolation. An offline Marine fixture parsed successfully into 66 metadata claims.
