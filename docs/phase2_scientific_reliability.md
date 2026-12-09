# Phase II scientific metadata reliability

The diagnostics from the independent experiment were reproduced against both the original and the previously reconciled 2,024-record snapshots. Both produced identical counts. The same 12 queries, cohort and result definitions were then applied to a separate, loss-aware reinterpretation of the reconciled snapshot. They are declared-metadata assessments, not checks that data can be downloaded.

| SST criteria | Before confirmed / possible / unknown / excluded | After confirmed / possible / unknown / excluded |
| --- | --- | --- |
| Variable | 57 / 0 / 1,967 / 0 | 57 / 0 / 1,967 / 0 |
| Variable and geography | 0 / 19 / 2,005 / 0 | 0 / 30 / 1,994 / 0 |
| Variable, geography and time | 0 / 16 / 2,008 / 0 | 0 / 26 / 1,998 / 0 |
| Variable, geography, time and hourly resolution | 0 / 0 / 2,024 / 0 | 0 / 0 / 2,024 / 0 |

All eight original multidimensional diagnostics retained their previous counts: seven returned 2,024 unknowns and satellite chlorophyll returned 16 possible and 2,008 unknown. This is a material limitation. Selectable request times do not establish continuous, variable-specific sampling; the change does not convert them into a verified hourly match. Classification alias `profile` now means the existing `vertical_profile` label, but cannot create missing source evidence.

## Normalization and request constraints

- Full 0–360° longitude envelopes are recognized before wrapping; antimeridian envelopes retain their direction. Equal endpoints, reversed 360° and malformed/mixed conventions remain ambiguous. The invalid original STAC claim remains intact; an independently traceable derived claim is added when appropriate. Valid bounding-box presence rose from 14 to 16 ADS datasets and 64 to 141 CDS datasets; CMEMS remained 1,843. Presence is not proof of actual coverage.
- Fixed ISO weeks and explicit provider strings such as `hour`, `daily`, `3-hour` and `15-minute` normalize to seconds. Calendar months and years and irregular sampling remain non-fixed. Scaled metre units such as `100 km` retain their scale.
- A dataset-only exact seven-day resolution query on the reinterpreted snapshot returned five confirmed metadata matches, 1,176 unknown and 843 excluded. This checks published nominal resolution, not scientific-data availability; it is not a variable-specific result.
- A missing angular unit is derived only for named latitude/longitude axes whose own CRS is EPSG:4326. On this snapshot, 2,834 dataset-level Marine axes gained stored derived-unit annotations; variable-level repetitions account for the larger 25,064 total annotations. Explicit values and source provenance are retained. Longitude-to-metre comparison uses WGS84 geodesics over the relevant latitude interval and direction; it is approximate, yields at most a possible match, and is not used to exclude on its own. No single global degree-to-kilometre constant is used.
- A negative `elevation` alone is not proof of depth. Explicit standard name and positive-direction contradictions remain unknown. Where a confirmed coordinate kind and units are available, query evidence distinguishes a published sampled level from an extent overlap and reports the nearest published level for point queries within that extent; neither establishes interpolation or access to data. Many Marine elevation axes still lack the vertical datum and CF direction needed to identify depth.
- `constraint_candidates` exposes exact conditional ECMWF request rows without joining rows or treating clock selections as availability. For ERA5 SST, cached constraints contain 81 reanalysis rows (78 with a uniform hourly selection) and 84 ensemble-member rows (81 with a uniform three-hour selection). The other rows do not establish a uniform complete-day selection. The official [ERA5 documentation](https://confluence.ecmwf.int/pages/viewpage.action?pageId=143037444) describes hourly reanalysis and three-hourly ensemble output; request constraints alone do not prove this cadence for every variable and date. The [CF coordinate conventions](https://cfconventions.org/Data/cf-conventions/cf-conventions-1.6/build/cf-conventions.pdf) support distinguishing named geographic axes from rotated/projected coordinates. Pressure, model and height request options are retained with each conditional row and their original provenance; generic pressure units and variable-level coverage are not fabricated.

Candidate ranking orders confirmed variable identity ahead of less substantiated candidates, then considers known criteria and available provenance without changing any match label. For the hourly SST query, 20 of the top 20 ranked results have a confirmed variable criterion, versus five of the first 20 in source order. All 20 remain unknown for the complete query. This measures a ranking signal, not independent relevance precision.

## Independent validation and limitations

The original frozen 60-dataset/50-query source oracle remains unchanged. An additional independent source-only oracle on the same 3,000 cases recognizes the explicit full-longitude pattern and named WGS84 axis steps; it promotes 79 previously unknown source expectations to **possible**, never to confirmed or excluded. It finds 145 source-supported possible cases, 2,747 unknown, 103 incompatible, and five supported confirmations. The engine produced five confirmed, 198 possible, 2,694 unknown and 103 excluded; 53 possible results remain unsupported by this oracle. No source-supported false exclusions, unverified exclusions or unsupported confirmations were observed. Five confirmations remain insufficient to establish the requested 95% population precision; the rules are machine-derived and do not replace independent expert review or verify availability. Evidence, inputs and hashes are in the generated matrix and manifests. The older v1 results remain available for comparison.

The reinterpretation retains 2,024 records and all reconciled claims, with source SHA-256 `5763119a9b731cb199df7bc3f3c8911687f462afe00f0b27a6f7008a217ae8e2` and output SHA-256 `0ddf6dff213788d48703e1e1064fc94a10753d7f4206e3999bfc38dcfc9f9f84`. Its compact projection is 165,490,862 bytes and reproduced the complete source results for seven benchmark queries. Snapshot and cache files are local and Git-ignored.

The reconciled input is 559,811,672 bytes and the reinterpreted output 563,706,130 bytes; the separate local synchronization store is 763,719,680 bytes. The paired 12-query diagnostic scans took 7.608 and 7.995 seconds before changes and 9.009 and 9.358 seconds afterwards; these timings combine all queries during one catalogue pass and are not directly comparable to individual-query latency.

A second reinterpretation of that output produced identical bytes and SHA-256, with zero new derived claims, confirming offline idempotence for this snapshot.

For 21 warm runs of these seven queries, including source and projection checksum verification, final nearest-rank p95 was **1.778 s**, with a range of 1.480–1.818 s on the existing host. An earlier Phase II sample was 1.713 s; the baseline p95 was 1.620 s on a smaller prior projection. These small host-specific samples are not a throughput or concurrency guarantee.

The full repository test run in `dataskunk` passed 143 tests in 157.10 seconds; collection included local catalogue-scanning experiments. The isolated `tests/` suite passed 143 tests in 6.71 seconds.

Remaining work: independently verify larger numbers of positive multidimensional cases; investigate provider-linked variable and product evidence, particularly pressure, vertical datums and sampling; handle more CRS forms and calendars; test representative hosts and workloads; and separately resolve the 1,781 pending enrichment tasks, including 15 Marine identity mismatches. No new scientific data was requested.

Reproduce using the existing `dataskunk` environment:

```sh
python scripts/phase2_diagnostics.py --catalogue reports/catalogue_harvest/normalized_catalogue.jsonl --catalogue reports/phase2/enriched_reinterpreted.jsonl --output reports/phase2/diagnostics_after.json
python -m dataskunk.explorer.normalization.phase2 reports/consolidation_catalogue/enriched_view_after86.jsonl reports/phase2/enriched_reinterpreted.jsonl
python -m dataskunk.explorer.audit.reference_matrix --version 2 --output reports/phase2/reference_v2
python scripts/phase2_quality.py reports/consolidation_catalogue/enriched_view_after86.jsonl reports/phase2/enriched_reinterpreted.jsonl --output reports/phase2/quality_comparison.json
```
