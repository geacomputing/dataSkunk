"""Fail if any runtime dependency cannot be imported."""

from __future__ import annotations

import importlib
import sys

MODULES = (
    "cdsapi",
    "ecmwf.datastores",
    "copernicusmarine",
    "pystac",
    "pystac_client",
    "httpx",
    "aiohttp",
    "tenacity",
    "pydantic",
    "jsonschema",
    "geopandas",
    "shapely",
    "pyproj",
    "psycopg",
    "sqlalchemy",
    "geoalchemy2",
    "alembic",
    "xarray",
    "numpy",
    "pandas",
    "zarr",
    "netCDF4",
    "cf_units",
    "fastapi",
    "uvicorn",
    "rich",
    "typer",
    "pydeck",
    "plotly",
    "pytest",
    "pytest_asyncio",
)


def main() -> int:
    failed = []
    for module in MODULES:
        try:
            importlib.import_module(module)
        except Exception as error:  # pragma: no cover - intended diagnostic output
            failed.append(f"{module}: {error}")
    if failed:
        print("Import check failed:\n" + "\n".join(failed), file=sys.stderr)
        return 1
    print(f"Imported {len(MODULES)} required modules successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
