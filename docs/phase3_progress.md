# Scientific reliability checkpoint

Baseline: commit `fcc83af`; Phase II snapshot SHA-256 `0ddf6dff213788d48703e1e1064fc94a10753d7f4206e3999bfc38dcfc9f9f84`. Original experiments and outputs were retained; exact copies with only the catalogue path changed run from an archived immutable copy of that commit. The input scripts and replay hashes are recorded under `.cache/phase3/replay/manifest.json`. Logs are in `reports/phase3/`. The large full diagnostic is still running; the completeness replay finished.

## STAC and query checkpoint

Raw cached inventory: 146 CDS STAC 1.1 collections, 16 ADS STAC 1.1 collections and 1,862 Marine STAC 1.0 items, all linked to the Marine Datacube v2.1 extension. Core schema results: CDS 146/146 valid; ADS 16/16 valid; Marine 1,856/1,862 valid. All 1,862 Marine documents validate against their declared Datacube schema. The six Marine core failures concern `properties/platform` type. These are schema checks, not CF compliance, scientific quality or data availability; e.g. structurally valid coordinate numbers can still be geophysically invalid. Detailed paths and checksums are in `reports/phase3/stac_compliance.jsonl` and `stac_compliance.json`.

The schema validator uses the local PySTAC core and Datacube schemas, fetches only missing official STAC/PROJ schemas, records schema hashes and can replay offline. Initial network requests fetched five STAC core dependencies and one PROJ schema. Missing or unsupported schemas remain undetermined. Commands:

```sh
python -m dataskunk.explorer.audit.stac_compliance --fetch-schemas
python -m dataskunk.explorer.audit.stac_compliance
```

Malformed vertical query kinds, non-finite/reversed bounds, and physically incompatible coordinate units are now rejected at construction, including when a catalogue is empty. The query engine still distinguishes unknown metadata from exclusions.

A targeted live retry used an isolated copy of the durable queue, prioritizing the 12 pending Marine reference records: eight completed and four retained exact identity mismatches. It made 54 metadata requests; 1,773 tasks remain pending. No scientific data was requested and no successor was substituted.

Cached native Zarr metadata from the Mediterranean current product explicitly describes `elevation`, `positive=up`, metres; negative values alone cannot establish depth. One global current product's native metadata instead says `depth`, `positive=down` while its cached STAC elevation values are negative. These source representations must not be silently combined or sign-flipped. All 2,024 raw STAC records were checked for explicit ECMWF `paramId` on cube variables: none were found, so the existing parameter-ID adapter has no applicable direct bindings in this inventory.

## Provider evidence checkpoint

The archived Phase II full diagnostic completed 90 queries against the 2,024-record Phase II view in 534.54 seconds; it confirmed the original unresolved ERA5 SST and pressure/depth cases. The original completeness experiment also completed against that view. These are replay observations, not independently verified availability.

Every CDS/ADS request-form link except one CDS collection is present in the existing STAC cache. A reusable extractor now records scoped, checksummed request labels without treating them as scientific descriptions. The offline consolidation added 2,743 CDS label claims and 597 ADS label claims. An explicitly scoped, checksum-pinned ERA5 documentation table yielded 101 variable-specific ECMWF parameter aliases, 82 parseable unit claims and eight descriptions from separately cached parameter-database entries. The ERA5 time-series product guide supplied 15 unit claims and one explicitly documented nominal hourly SST claim; it also states that SST content updates daily. A conflicting 100 m/10 m table row is retained as a reported issue and not used. No generic air-temperature/2 m equivalence is inferred.

On the consolidated snapshot, `sst` now identifies the two documented ERA5 collections as well as its previous match. The ERA5 single-level **time-series** collection is a possible hourly SST candidate, based on the product guide and not proof of actual availability; the separate ERA5 single-level collection remains unknown for the full query. CF-name searches no longer confirm an unqualified quantity when the source variable identifier explicitly signals an unrequested anomaly, uncertainty, percentile or trend. This remains a conservative warning rather than a declaration that the source is wrong.

Four Marine MDT records previously labeled possible in-situ measurements because their *input sources* included in-situ data are now labeled as in-situ sources. The old classification is retained as superseded and no longer satisfies a product classification query. Cached native Zarr attributes were retained for 33 coordinate/variable associations without copying coordinate values or assuming depth.

The 2,024-record consolidated view contains 251 applied provider results and no stale results; its SHA-256 is `c528bb089881f6affe3cc0665b89151a9d0f609a43d011f98c8965389918fc0f`. It was produced with zero new metadata requests; source checksums and retained conflicts are in its manifest. The test suite under `tests/` passed 162 tests at this checkpoint.

## Conditional scientific evidence and independent cases

The current official ERA5 documentation explicitly links CDS variable names to GRIB parameter IDs and short names. An independently implemented raw-document/form join froze 101 exact identity cases across three ERA5 collections; all 101 were unknown in the Phase II snapshot and all 101 were confirmed as parameter identities in the enriched snapshot. This is a narrow positive-only identity corpus and does not establish general query precision or data availability. Nine separately specified multidimensional cases cover CDS ERA5/CERRA, ADS CAMS and Marine; all expectations are possible source-evidence matches, not verified data.

Official ecCodes GRIB1 rules were downloaded as metadata only at immutable commit `b56e4125428472d5aa77d1269a7e2bcf05d8c224` and checksummed. Exact parameter-ID/CF-name rule joins for four documented ERA5 pressure variables are stored as **conditional candidates**, because the actual GRIB encoding has not been inspected. The CF v95 vocabulary is separately checksummed. Documented hPa levels are linked to exact variable-specific request constraint rows, not asserted as independently verified sampled levels. Conditions retain source row references, product selection and calendar selections; incompatible years and combinations from different rows stay unknown.

The official ERA5 guidance says the reanalysis SST field is available at hourly output times but updated daily. That explicit note plus matching reanalysis request rows now supports a possible hourly SST result, not continuous or verified availability. An ADS case with two conflicting end dates now yields possible only when every valid source interval overlaps the requested interval; both conflicting claims remain untouched. Single or conflicting non-overlapping claims remain unknown.

A sub-nanodegree polar latitude overshoot may be normalized as numeric rounding while preserving the original invalid claim. Grossly invalid latitudes, reversed 360-to-0 bounds, zero geometries, point-observation ambiguities and datum conflicts remain unresolved. Source inputs such as numerical models or in-situ observations are tracked separately from the classification of the distributed product.
