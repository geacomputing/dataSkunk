# DataSkunk

![Animated DataSkunk mascot](icon/skunk.png)

A metadata-only catalogue for CDS, ADS and Copernicus Marine, backed by PostgreSQL/PostGIS. It never follows scientific data assets. Provider STAC JSON is stored in PostgreSQL; search does not contact providers or return raw documents.

## Setup

Install Docker Compose and Python 3.12+, then:

```sh
cp .env.example .env  # set a strong POSTGRES_PASSWORD
chmod 600 .env
python -m pip install -e '.[test]'
docker compose up -d operational-database
```

Set `DATABASE_URL` to `postgresql+psycopg://dataskunk:PASSWORD@127.0.0.1:5434/dataskunk` and run `alembic upgrade head`. Set `PG_DSN` to a psycopg connection string, for example `host=127.0.0.1 port=5434 dbname=dataskunk user=dataskunk password=PASSWORD`. Avoid putting credentials in shell history or version control.

Run `dataskunk-sync` for all providers or `dataskunk-sync --provider cmems`. Each complete provider crawl is committed atomically, guarded by a provider advisory lock. Incomplete crawls leave existing records intact. Metadata hashes identify changes and previous distinct documents are retained as revisions. Missing records are marked inactive only after a successful complete crawl. Each run fetches the complete provider catalogue: the providers' incremental change feeds are not implemented. A failed run can be retried, but fetch progress is not checkpointed.

## Query

```python
import os
from dataskunk.catalogue.query import search, lookup

result = search(os.environ['PG_DSN'], bbox=[20, 30, 37, 37], provider='cmems',
                temporal_resolution='daily', variable='thetao', limit=50)
record = lookup(os.environ['PG_DSN'], 'cmems', 'dataset-id')
```

`search` combines optional `bbox`, `provider`, `start`, `end`, `temporal_resolution`, `spatial_resolution`, `variable`, `data_type`, `product_type` and `vertical_dimension`. Spatial resolution is a maximum step in degrees, only when declared in a WGS84 spatial dimension. Variable and vertical dimension names match exactly; classification and time-resolution values are lowercase. `data_type` filters the evidence-backed `satellite`, `model` or `in_situ` source labels. `contains=True` requests containment instead of intersection. `include_unknown=True` includes missing values for each supplied filter; the default excludes them. Pagination uses `limit` (1–500) and `offset`; `geojson=True` returns a FeatureCollection. The result count and page are read from one database snapshot. `lookup` explicitly returns raw metadata.

Source labels use narrow deterministic rules over declared metadata; `discovery.source_evidence` records the source field, text and whether the label was declared or derived. A dataset can have multiple source labels; missing direct evidence remains unknown. Evidence from a linked parent product is separately stored as `source_candidates`, not counted as a confirmed item classification. Other fields and a few deterministic time-step aliases are indexed. Unknown fields stay unknown; CDS and ADS STAC listings currently expose few of the requested discovery fields. Coverage geometries are derived from published bounding boxes, not precise footprints. Multiple disjoint temporal intervals are not indexed. Classification is not inferred from titles or descriptions. Source JSON and units remain available in `lookup`.

See [experiments/](experiments/) for a configurable standalone catalogue search.

## Backup and restore

Run `scripts/backup.sh /secure/path/catalogue.dump` to create a private PostgreSQL custom-format dump. Store a copy outside the host and test restoration regularly. To restore **into a new empty database**:

```sh
docker compose exec -T operational-database createdb -U dataskunk dataskunk_restore
docker compose exec -T operational-database pg_restore -U dataskunk -d dataskunk_restore < /secure/path/catalogue.dump
```

A dump and restore were tested on 9 December 2026; provider counts and the aggregate of metadata hashes matched. The backup retained on this machine is `/home/user/Documents/Gea/dataskunk-archive/catalogue-full-2026-12-09.dump`; it is not an off-host backup. PostgreSQL's Docker volume is the operational catalogue; the backup is not a second live catalogue.

## Tests and measurements

Run `pytest -q`. Database integration tests run when `TEST_DATABASE_DSN` points to a separate migrated test database; never point it at production. Run `python scripts/benchmark_operational_catalogue.py` with `PG_DSN` set for timing and `EXPLAIN ANALYZE`.

On 9 December 2026, 2,388 live records were indexed (146 CDS, 16 ADS, 2,226 CMEMS collections and items). With a warm database, bbox and combined-filter p95 were 23.45 and 24.35 ms; lookup p95 was 9.35 ms; an eight-worker bbox run was 39.84 ms p95. The bbox plan used the GiST index and executed in 2.56 ms; a 50-record response was 26,103 bytes and serialized in 0.38 ms p95. The first connection was 24.53 ms, but this was not a controlled cold-cache test. Update-under-load and true cold-cache benchmarks remain outstanding; results are not directly comparable to the old experimental query.

The legacy implementation is recoverable from Git tag `baseline-pre-catalogue-simplification`. Before cleanup, ignored caches, reports and experiments were archived and verified at `/home/user/Documents/Gea/dataskunk-archive/artifacts-2026-12-09.tar`. Repository disk use fell from approximately 18 GB to 26 MB; the external archive occupies approximately 18 GB on the same filesystem. Historical scientific workflows and old tests were removed from the active tree.

## Branding

The original skunk artwork and animated fart effect are preserved in `icon/`. To regenerate the PNG, animated GIF and favicon, install `pip install -e '.[branding]'` and run `MPLBACKEND=Agg python icon/skunk_complete.py`.
