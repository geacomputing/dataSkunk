"""Reproducible, metadata-only Phase II discovery diagnostics."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import Counter
from pathlib import Path

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.discovery.query import Query, evaluate, load_aliases
from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.normalization.science_audit import CF95

MED = (20, 30, 37, 37)
QUERIES = {
    "hourly_sst": Query(variable="sea_surface_temperature", bbox=MED, temporal_resolution=(0.5, 1, "h"), temporal=("2020-01-01", "2020-12-31")),
    "temperature_850_hpa": Query(variable="air_temperature", vertical=("pressure", 850, 850, "hPa")),
    "currents_10m": Query(variable="eastward_sea_water_velocity", bbox=MED, vertical=("depth", 10, 10, "m")),
    "high_resolution_precipitation": Query(variable="precipitation_flux", spatial_resolution=(0, 10, "km")),
    "in_situ_salinity": Query(variable="sea_water_salinity", classification="in_situ_measurement"),
    "historical_wind_10m": Query(variable="eastward_wind", vertical=("height", 10, 10, "m"), temporal=("1985-01-01", "2020-12-31")),
    "satellite_chlorophyll": Query(variable="mass_concentration_of_chlorophyll_a_in_sea_water", classification="satellite_observation"),
    "ocean_temperature_profiles": Query(variable="sea_water_temperature", classification="profile", bbox=MED),
    "sst_variable": Query(variable="sea_surface_temperature"),
    "sst_geography": Query(variable="sea_surface_temperature", bbox=MED),
    "sst_geography_time": Query(variable="sea_surface_temperature", bbox=MED, temporal=("2020-01-01", "2020-12-31")),
    "sst_geography_time_hourly": Query(variable="sea_surface_temperature", bbox=MED, temporal=("2020-01-01", "2020-12-31"), temporal_resolution=(0.5, 1, "h")),
}

def run(path):
    started = time.perf_counter(); counters = {name: Counter() for name in QUERIES}; checksum = hashlib.sha256(); count = 0
    cf_path = Path('.cache/enrichment') / (digest(CF95.encode()) + '.json')
    aliases = load_aliases(cf_path) if cf_path.exists() else {}
    with path.open('rb') as handle:
        for line in handle:
            checksum.update(line)
            if not line.strip(): continue
            dataset = Dataset.model_validate_json(line); count += 1
            for name, query in QUERIES.items():
                result = evaluate(dataset, query, aliases)
                counters[name][result['match'] if result else 'excluded'] += 1
    return {'path': str(path), 'sha256': checksum.hexdigest(), 'datasets': count, 'seconds': round(time.perf_counter()-started, 3), 'counts': {name: {status: counts[status] for status in ('confirmed', 'possible', 'unknown', 'excluded')} for name, counts in counters.items()}}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalogue', action='append', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'queries': {name: vars(query) for name, query in QUERIES.items()}, 'catalogues': [run(path) for path in args.catalogue]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result['catalogues'], indent=2))

if __name__ == '__main__': main()
