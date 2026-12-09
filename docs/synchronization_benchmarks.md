# Synchronization and discovery benchmark

Measurements use the existing host, `dataskunk` environment and a cached inventory of 2,024 datasets. They are metadata-only, single-host observations, not availability checks or performance guarantees. Inventory SHA-256: `24598f6c2e522d43ebb4948539f968bbe797bcec9dc05a13dba0fd351ee04473`.

| Operation | Time | Outcome |
| --- | ---: | --- |
| Fresh local snapshot | 19.262 s | 2,024 additions; 547,028,992-byte store |
| Unchanged snapshot replay, before Marine retry | 29.746 s | No changes; all 1,852 unfinished tasks retained; 708,833,280-byte store |
| Offline retry of 86 affected Marine records | 0.553 s | 86 cache misses; all pending; zero requests |
| Live retry of affected Marine records | 117.551 s | 71 completed, 15 pending; 386 requests |
| Live retry of remaining 15 | 23.081 s | 15 exact identity mismatches, still pending; 77 requests |

The initial offline enrichment run finished 172 records and left 1,852 pending. It exposed a URL parsing error on 86 records; subsequent offline and live retries used the corrected sanitizer. Cache misses mean metadata have not been obtained, not that data are unavailable. A missing Toolbox identity can have several causes and is not sufficient to declare retirement or service failure. After the live retry, 1,781 tasks remained pending across the catalogue. The store was 763,719,680 bytes and provider cache 39,517,079 bytes after the two retries. The full view contains 2,024 records, including 243 applied enrichments and zero stale results; its SHA-256 is `5763119a9b731cb199df7bc3f3c8911687f462afe00f0b27a6f7008a217ae8e2`.

A checked compact projection of that view contained 2,024 records and occupied 161,764,728 bytes. Complete source and projection result objects matched for all seven benchmark queries. Both files are hashed before each projected query. The projection is a linear scan, not an index; retaining both views adds storage and the benchmarks do not test concurrent production workloads.

In 21 warm runs (seven queries, three repetitions each), the nearest-rank p95 was **1.620 s**, with a range of 1.418–1.780 s. This meets the two-second target for this small host-specific sample only. The previous full-record baseline was 4.28–5.07 s per query, using an earlier snapshot and workload, so this is not a controlled apples-to-apples speedup.

To reproduce with the local cache and snapshot:

```sh
conda run -n dataskunk python -m dataskunk.explorer.discovery.verify_projection reports/consolidation_catalogue/enriched_view_after86.jsonl .cache/consolidation/catalogue_enriched_after86_projection.jsonl reports/consolidation_catalogue/projection_verification_after86.json
conda run -n dataskunk python -m dataskunk.explorer.discovery.benchmark --catalogue .cache/consolidation/catalogue_enriched_after86_projection.jsonl --source reports/consolidation_catalogue/enriched_view_after86.jsonl --repeats 3 --output reports/consolidation_catalogue/benchmark_after86
```

The paths above are local generated artifacts, intentionally Git-ignored. Portable fixtures and the reference comparison are described in `reference_validation.md`. Timing should be repeated on the target deployment host, with larger query mixes and realistic concurrency. The local queue crash recovery is covered by tests, but a real interrupted multi-host synchronization has not been demonstrated.
