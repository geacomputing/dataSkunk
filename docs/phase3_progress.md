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
