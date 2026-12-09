# Explorer Core

## Metadata discovery

The engine searches the normalized JSONL catalogue and returns confirmed metadata matches, possible matches and unknowns. A record is excluded only when a supported criterion is definitely incompatible with the available metadata. A metadata match does not establish that the data can currently be retrieved. Bbox-only geometry and incomplete variable-specific coverage are deliberately treated as possible. An antimeridian bbox is represented by west > east; ambiguous polygons spanning the antimeridian remain unknown.

```python
from pathlib import Path
from dataskunk.explorer.discovery.query import Query, search

catalogue = Path("reports/catalogue_harvest/normalized_catalogue.jsonl")
query = Query(
    variable="sea_water_temperature",
    bbox=(-6, 30, 36, 46),
    temporal=("2020-01-01", "2020-12-31"),
    vertical=("pressure", 500, 1000, "hPa"),
)
for result in search(catalogue, query):
    print(result["dataset_id"], result["match"], result["criteria"])
```

Other filters: `geometry` (GeoJSON), `spatial_resolution=(min,max,unit)`, `temporal_resolution=(min,max,unit)`, `classification`, `lifecycle` (`listed`, `not_listed`, `retired`, `not_retired`) and `access_method`. Range units must be compatible with published metadata. Variable names and CF names are matched exactly, with aliases from the checksum-verified cached CF v95 table when available. Unknown, incomplete or unparseable metadata does not become a negative match. No inference is made from dataset titles.

## Classification and validation

The classifier reads explicit `featureType`, `cf_role`, grid metadata and source attributes, with conservative possible labels for non-definitive evidence. CF discrete sampling geometry distinguishes points, time series, trajectories, profiles and combinations; a time series alone is not proof of a monitoring station. Explicit horizontal steps are evidence for a possible regular grid, not proof of topology. A dataset can have several classifications or none.

CF tables 93 and 95 are retained separately; historical and full-catalogue comparison scopes are reported separately. UDUNITS dimensional compatibility is evaluated using `cf-units`; missing units, unparseable units, flag context and unhandled `cell_methods` are unknown. Depth, altitude, height, pressure and model levels remain distinct, with name-only hints marked possible. Both original values and conflicting claims remain available; equivalent units do not establish equal values.

References: [CF discrete sampling geometries](https://cfconventions.org/Data/cf-conventions/cf-conventions-1.7/build/ch09.html), [CF name table](https://cfconventions.org/Data/cf-standard-names/95/build/cf-standard-name-table.html), [CF conformance](https://cfconventions.org/Data/cf-documents/requirements-recommendations/conformance-1.13.html).

## Snapshots and incremental work

`python -m dataskunk.explorer.sync.workflow` creates transactional, content-addressed SQLite snapshots under `.cache/explorer_catalogue`. Original claim provenance is retained; source changes and normalized changes are reported separately. Missing datasets are removed only when their provider snapshot is explicitly complete. Revisited content creates a new history event; unchanged snapshots are reused. The enrichment plan includes added and source-changed records. The sync workflow ingests newly discovered records from cached or allowlisted provider STAC endpoints, queues them for enrichment, and marks a provider snapshot incomplete if a new record cannot be ingested. It never follows redirects for these requests. `python -m dataskunk.explorer.sync.enrichment_worker --limit 10` leases queued records, checks their cached STAC source against the snapshot, fetches provider metadata, and atomically stores a normalized candidate plus the previous normalized record before acknowledging the task. Use `--offline` for cached replay or `--refresh` for fresh provider metadata. API claim-cache hashes are recorded separately; raw provider-response checksums are unavailable and are not fabricated. A completed task means the candidate was persisted. `python -m dataskunk.explorer.sync.reconcile --store <store> --output <view.jsonl>` creates a separate reconciled view: it preserves old and new claims, marks unresolved differences, skips stale results, and writes a checksum manifest. Rebuild and verify a query projection from that view before searching it. The original snapshots remain immutable; model changes requeue reconciliation and may reuse cached provider claims. The old `catalogue_harvest --plan` remains baseline-specific.

Queries scan JSONL rather than an index, so timings scale linearly. Spatial bounds are WGS84 and variable-level intersections remain conservative. Unit equivalence requiring CF `cell_methods`, semantic matching across different vocabularies, actual data availability and complete network service health remain unresolved.

Offline cache misses and exact provider identity mismatches are recorded as distinct pending attempts, not successful enrichments or proof that data are unavailable. To target a retry, pass `--ids-file` with a JSON array of dataset identifiers. For the offline source-evidence comparison and local synchronization timings, see `reference_validation.md` and `synchronization_benchmarks.md`.

## Future database considerations

Model immutable provider snapshots and identifiers separately from mutable dataset versions; retain source hash, retrieval time, original metadata, claim scope and conflict lineage. Store product and variable characteristics separately, with many-to-many links to axes, temporal intervals, spatial geometries, services and constraints. Use explicit unknown, declared and verified status rather than nullable booleans. Index geographic and temporal search while preserving original antimeridian geometry and CRS. Treat normalized resolutions as derived with original units and conversion provenance. Database implementation is intentionally deferred.
