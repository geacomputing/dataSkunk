# Data Skunk
<p align="center">
  <img src="icon/skunk.png" alt="Data Skunk Logo" width="250">
</p>

**Right data, right place, right time. Data discovery stinks. Skunk does it for you.**

Data Skunk is an open-source, metadata-first framework designed to simplify environmental and climate-data discovery, exploration, and acquisition.

It aims to unify heterogeneous data catalogues, identify spatial, temporal, and vertical data availability, and streamline data retrieval through a modular, extensible, and reproducible architecture.

Less time searching for data. More time doing science.



## Environment

```bash
conda env create -f environment.yml
conda run -n dataskunk python requirements-import-check.py
```

The Conda environment intentionally contains no Deck.gl or MapLibre packages; those future frontend dependencies will be managed with JavaScript tooling.

## Catalogue assessment

```bash
conda run -n dataskunk python stac_explorer.py --max-datasets 10 --refresh
```

This uses the official CDS and ADS STAC API `/collections` endpoints and CMEMS's static STAC root. It follows only catalogue JSON, collection forms, and CMEMS dataset metadata documents—never asset, subset, or download links. Results are schema-validated JSON in `reports/stac_metadata_assessment.json`; responses are cached under `.cache/stac` for 24 hours.

Run all catalogues without a sample limit once the initial review is ready:

```bash
conda run -n dataskunk python stac_explorer.py --refresh
```

Useful controls: `--concurrency 8`, `--timeout-seconds 30`, `--retries 3`, `--cache-ttl-hours 24`, and `--skip-forms`.

## Offline metadata audit

```bash
conda run -n dataskunk python metadata_audit.py
```

The audit reads the existing assessment inventory and URL-hashed JSON cache only. It writes field-level provenance to `reports/audit/dataset_audit.parquet`, completeness and validity summaries, gap details, and JSON and Markdown reports. Missing cache documents are undetermined, not missing metadata. Percentages, validation limitations, input SHA-256 checksums, and consistency checks are documented in the outputs. Results describe the cached inventory, not necessarily every dataset currently published by the providers. PyArrow is required to write Parquet.

## Metadata enrichment pilot

```bash
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.enrichment.pilot
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.enrichment.pilot --offline
```

The first command reads the existing audit and STAC cache and retrieves missing complementary metadata into `.cache/enrichment/`; the second uses cached responses only. It retrieves request forms and constraints, product metadata, CF names and consolidated Zarr metadata, never scientific data or Zarr chunks. Reports in `reports/enrichment/` preserve scoped claims, conflicts, checksums and retrieval times; legacy cache entries have unknown retrieval times.

## Extended pilot and common model

The fixed 30-dataset selection is in `config/pilot30.json`; requirements are in `docs/metadata_specification.md`, and architecture decisions are in `docs/architecture.md`. Enrich the manifest, then generate the reports, offline replay, normalized records and JSON Schema with:

```bash
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.enrichment.pilot --manifest config/pilot30.json --output reports/extended_pilot
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.normalization.extended
```

Outputs are in `reports/extended_pilot/`. They assess metadata presence separately from validity and do not claim independent data availability. For local manual claims, pass `--registry` to the pilot; entries are JSON objects with `provider`, `dataset_id`, `field`, `value`, and `source` plus optional `method`, `origin`, and `scope`.

## Provider API metadata

Place private JSON files at `credentials/cds/config.json`, `credentials/ads/config.json`, and `credentials/cmems/config.json`, using the corresponding examples under `config/credentials/`. Set each file to mode `600` and directories to mode `700`. Never put credentials in the examples or send them in chat. The root credentials directory is Git-ignored. Alternatively set `DATA_SKUNK_CDS_KEY`, `DATA_SKUNK_ADS_KEY`, `DATA_SKUNK_CMEMS_USERNAME` and `DATA_SKUNK_CMEMS_PASSWORD`; `CDSAPI_KEY` is accepted for CDS and standard `COPERNICUSMARINE_SERVICE_USERNAME`/`COPERNICUSMARINE_SERVICE_PASSWORD` for Marine. Paths can be changed with `DATA_SKUNK_CDS_CREDENTIALS`, `DATA_SKUNK_ADS_CREDENTIALS`, `DATA_SKUNK_CMEMS_CREDENTIALS`, or the corresponding `--cds-credentials`, `--ads-credentials`, `--cmems-credentials` flags. Environment credentials take precedence. Keys are never included in diagnostic messages.

```bash
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.providers.api_pilot --check-only
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.providers.api_pilot
```

The first command checks connections; the second processes the fixed STAC-discovered 30-dataset inventory. The ECMWF datastore client is the default; `--client cdsapi` selects its modern `cdsapi` wrapper. `--offline` replays cached metadata for the same credentials, without validating them online; `--cache-ttl-hours 0` refreshes successful results. Metadata cache files are private, account-separated, and sanitized; the cache contains no credentials. See `reports/provider_api/provider_api_report.md` for the three-stage comparison and known API limitations. Missing credentials leave the authenticated stage unassessed. Marine's `describe` catalogue is public; credential checking is a separate operation. Neither operation downloads scientific data.

Native credential files are also supported at `credentials/cds/.cdsapirc`, `credentials/ads/.cdsapirc`, and `credentials/cmems/.copernicusmarine-credentials`; the Marine file uses the official Toolbox format. Keep each file at mode `600`.

To compare the original inventory with live STAC listing, resume the metadata-only full harvest, normalize it, and produce the technical report:

```bash
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.harvesting.catalogue_inventory
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.harvesting.catalogue_harvest
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.normalization.catalogue
PYTHONPATH=src conda run -n dataskunk python -m dataskunk.explorer.harvesting.technical_report
```

The full harvest uses separate provider workers and resumable, checksummed checkpoints. Marine's catalogue-wide results use the official Toolbox parser on cached STAC documents; this is not a live authenticated dataset query. See `reports/catalogue_harvest/technical_report.md` for the exact coverage and limitations.

Explorer Core query, scientific validation and synchronization documentation is in `docs/explorer_core.md`. The local snapshot store and generated reports are intentionally Git-ignored.

## Architecture

`src/dataskunk/core` is reserved for shared foundations. `src/dataskunk/explorer` contains independent provider extraction, harvesting, audit and normalization boundaries. Downloader and Web are future independent branches that will depend on core; they are not implemented yet. Root scripts are compatibility entry points. Configuration belongs in `config/`, documentation in `docs/`, local cached metadata in `.cache/`, and generated results in `reports/`. The frontend's JavaScript dependencies will be managed separately.

## Tests

```bash
conda run -n dataskunk python -m pytest -q
```
