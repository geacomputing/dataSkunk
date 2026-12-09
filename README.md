# Data Skunk

Metadata-first foundations for environmental and climate-data discovery.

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

## Tests

```bash
conda run -n dataskunk python -m pytest -q
```
