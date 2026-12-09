# Scientific reference validation

This portable offline benchmark compares 50 scientific queries against 60 cached provider STAC records (16 ADS, 22 CDS and 22 CMEMS), yielding 3,000 cases. Queries cover CF aliases, coverage, resolutions, vertical coordinates, classifications and combined constraints. Inputs, original and sanitized fixture checksums, the CF v95 table checksum and oracle checksum are recorded in `tests/fixtures/reference_expectations.manifest.json`.

The source-evidence oracle operates directly on provider records and a pinned CF subset; it does not import the discovery engine or normalizer. Golden outcomes are frozen before running the engine. A separate set of manually specified assertions covers 39 of the 60 datasets. The matrix is machine-derived and conservatively checks published metadata, not expert validation of every cell or verification of actual data availability. Spatial comparisons share Shapely with the implementation, so they are not independent at the geometry-library level.

| Measure | Result |
| --- | ---: |
| Source evidence unknown | 2,826 / 3,000 |
| Source-supported confirmed results | 5 / 5 engine confirmations |
| Source-supported false exclusions | 0 |
| Exclusions without source support | 0 |
| Engine possible matches not established by oracle | 51 |

Five confirmations are far too few to substantiate the 95% population precision target. The high unknown count and 51 unverified possible matches require targeted provider evidence and independent scientific review; they must not be reclassified just to improve scores. Absence of known false exclusions in this sparse evidence is not proof of zero false exclusions.

The matrix exposed nine exclusions based on a zero-width source bounding box. Such a degenerate envelope is now treated as unknown unless a useful footprint supports a decision. A regression test preserves this behavior.

Reproduce, offline, from the repository root:

```sh
conda run -n dataskunk python -m dataskunk.explorer.audit.reference_matrix --output reports/reference_validation
conda run -n dataskunk python -m pytest tests/test_reference_offline.py tests/test_reference_matrix.py -q
```

The generated CSV contains each query, source evidence, expected state and engine outcome; the JSON includes provider/query counts, timestamps and input checksums. The full official CF table is not bundled: the portable subset identifies its original checksum, while regenerating the subset requires that table in the local cache.
