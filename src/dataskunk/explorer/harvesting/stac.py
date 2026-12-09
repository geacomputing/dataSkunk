#!/usr/bin/env python3
"""Assess metadata published by the Copernicus CDS, ADS and CMEMS catalogues.

Only JSON catalogue metadata is requested.  Dataset assets and scientific data are
never followed or downloaded.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
import typer
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field
from rich.console import Console
from rich.table import Table
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

APP_NAME = "Data Skunk STAC explorer"
USER_AGENT = "data-skunk-stac-explorer/0.1 (+metadata-only)"


def diagnostic_url(url: str) -> str:
    """Keep userinfo, query strings and fragments out of diagnostics."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.port: host += f":{parts.port}"
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except ValueError:
        return "[redacted URL]"
METADATA_FIELDS = (
    "identifier",
    "title",
    "description",
    "provider",
    "keywords",
    "variables",
    "cf_standard_names",
    "units",
    "bounding_box",
    "footprint",
    "temporal_extent",
    "temporal_resolution",
    "spatial_resolution",
    "crs",
    "grid_type",
    "vertical_dimensions",
    "vertical_resolution",
    "data_type",
    "product_type",
)


@dataclass(frozen=True)
class ServiceEndpoint:
    """A verified public catalogue endpoint, not a data-download endpoint."""

    key: str
    label: str
    url: str
    kind: str  # ``stac-api`` or ``static-stac``


OFFICIAL_ENDPOINTS = {
    "cds": ServiceEndpoint(
        key="cds",
        label="Copernicus Climate Data Store (CDS)",
        url="https://cds.climate.copernicus.eu/api/catalogue/v1/collections",
        kind="stac-api",
    ),
    "ads": ServiceEndpoint(
        key="ads",
        label="Copernicus Atmosphere Data Store (ADS)",
        url="https://ads.atmosphere.copernicus.eu/api/catalogue/v1/collections",
        kind="stac-api",
    ),
    "cmems": ServiceEndpoint(
        key="cmems",
        label="Copernicus Marine Service (CMEMS)",
        url="https://stac.marine.copernicus.eu/metadata/catalog.stac.json",
        kind="static-stac",
    ),
}


class RetryableResponseError(RuntimeError):
    """An HTTP response that should be retried according to normal API etiquette."""


class FieldAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool
    evidence: list[str] = Field(default_factory=list)


class DatasetAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: str
    identifier: str
    source_url: str
    parent_identifier: str | None = None
    fields: dict[str, FieldAssessment]
    completeness_percent: float


class ServiceReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    endpoint: str
    catalog_kind: str
    endpoint_verified: bool
    discovered_datasets: int
    examined_datasets: int
    field_availability: dict[str, int]
    errors: list[str] = Field(default_factory=list)


class ExplorerReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    metadata_fields: list[str]
    endpoints: dict[str, str]
    services: dict[str, ServiceReport]
    datasets: list[DatasetAssessment]


class DiskCache:
    """A small, dependency-free cache for metadata responses."""

    def __init__(self, directory: Path, ttl: timedelta, refresh: bool) -> None:
        self.directory = directory
        self.ttl = ttl
        self.refresh = refresh

    def _path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.directory / f"{digest}.json"

    def get(self, url: str) -> Any | None:
        path = self._path(url)
        if self.refresh or not path.is_file():
            return None
        modified = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        if datetime.now(UTC) - modified > self.ttl:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def put(self, url: str, payload: Any) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        destination = self._path(url)
        temporary = destination.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        temporary.replace(destination)


class JsonHarvester:
    """Concurrent JSON fetcher with bounded concurrency, retries and disk caching."""

    def __init__(
        self,
        *,
        cache: DiskCache,
        concurrency: int,
        timeout_seconds: float,
        retries: int,
        request_interval: float = 0.0,
    ) -> None:
        self.cache = cache
        self.semaphore = asyncio.Semaphore(concurrency)
        self.timeout = httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0))
        self.retries = retries
        self.request_interval = request_interval
        self._rate_lock = asyncio.Lock()
        self._next_request = 0.0
        self.client = httpx.AsyncClient(
            follow_redirects=True,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            timeout=self.timeout,
        )

    async def __aenter__(self) -> "JsonHarvester":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.client.aclose()

    async def get_json(self, url: str) -> Any:
        cached = self.cache.get(url)
        if cached is not None:
            return cached

        async with self.semaphore:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self.retries + 1),
                wait=wait_exponential_jitter(multiplier=0.5, max=12),
                retry=retry_if_exception_type((httpx.HTTPError, RetryableResponseError)),
                reraise=True,
            ):
                with attempt:
                    async with self._rate_lock:
                        delay = self._next_request - time.monotonic()
                        if delay > 0:
                            await asyncio.sleep(delay)
                        self._next_request = time.monotonic() + self.request_interval
                    response = await self.client.get(url)
                    if response.status_code in {408, 425, 429, 500, 502, 503, 504}:
                        raise RetryableResponseError(f"{response.status_code} from {url}")
                    response.raise_for_status()
                    payload = response.json()
                    if not isinstance(payload, (dict, list)):
                        raise ValueError(f"Expected JSON object or array from {url}")
                    self.cache.put(url, payload)
                    return payload
        raise AssertionError("tenacity should return or raise")  # pragma: no cover

    async def get_many(self, urls: list[str]) -> list[tuple[str, Any | None, str | None]]:
        async def one(url: str) -> tuple[str, Any | None, str | None]:
            try:
                return url, await self.get_json(url), None
            except Exception as error:  # Keep scanning after one catalogue record fails.
                return url, None, f"{diagnostic_url(url)}: {type(error).__name__}"

        return list(await asyncio.gather(*(one(url) for url in urls)))


def _links(document: dict[str, Any], relation: str, base_url: str) -> list[str]:
    result: list[str] = []
    for link in document.get("links", []):
        if not isinstance(link, dict) or link.get("rel") != relation:
            continue
        href = link.get("href")
        if isinstance(href, str) and href:
            result.append(urljoin(base_url, href))
    return result


def _first_link(document: dict[str, Any], relation: str, base_url: str) -> str | None:
    links = _links(document, relation, base_url)
    return links[0] if links else None


def _text_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (int, float, bool)):
        return [str(value)]
    if isinstance(value, dict):
        for key in ("en", "name", "title", "label", "description"):
            if isinstance(value.get(key), str) and value[key].strip():
                return [value[key]]
        return []
    if isinstance(value, list):
        return [item for entry in value for item in _text_values(entry)]
    return []


def _brief(values: list[str], limit: int = 4) -> list[str]:
    unique = list(dict.fromkeys(value for value in values if value))
    if not unique:
        return []
    if len(unique) <= limit:
        return unique
    return [*unique[:limit], f"… and {len(unique) - limit} more"]


def _properties(document: dict[str, Any]) -> dict[str, Any]:
    properties = document.get("properties")
    return properties if isinstance(properties, dict) else {}


def _item_variables(document: dict[str, Any], form: Any | None) -> list[dict[str, str]]:
    properties = _properties(document)
    candidates = [
        document.get("cube:variables"),
        properties.get("cube:variables"),
        document.get("variables"),
        properties.get("variables"),
        document.get("summaries", {}).get("variables") if isinstance(document.get("summaries"), dict) else None,
    ]
    variables: list[dict[str, str]] = []

    for candidate in candidates:
        if isinstance(candidate, dict):
            for identifier, value in candidate.items():
                detail = value if isinstance(value, dict) else {}
                name = _text_values(detail.get("name") or detail.get("description"))
                variables.append(
                    {
                        "id": str(detail.get("id") or identifier),
                        "description": name[0] if name else "",
                        "standard_name": str(detail.get("standard_name") or detail.get("standardName") or ""),
                        "unit": str(detail.get("unit") or detail.get("units") or ""),
                    }
                )
        elif isinstance(candidate, list):
            for value in candidate:
                if isinstance(value, dict):
                    identifier = str(value.get("id") or value.get("name") or value.get("label") or "")
                    description = _text_values(value.get("description") or value.get("title"))
                    variables.append(
                        {
                            "id": identifier,
                            "description": description[0] if description else "",
                            "standard_name": str(value.get("standard_name") or value.get("standardName") or ""),
                            "unit": str(value.get("unit") or value.get("units") or ""),
                        }
                    )
                elif isinstance(value, str):
                    variables.append({"id": value, "description": "", "standard_name": "", "unit": ""})

    form_entries = form if isinstance(form, list) else form.get("fields", []) if isinstance(form, dict) else []
    for entry in form_entries:
        if not isinstance(entry, dict) or str(entry.get("name", "")).lower() not in {"variable", "variables"}:
            continue
        details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
        labels = details.get("labels") if isinstance(details.get("labels"), dict) else {}
        values = details.get("values", [])
        if isinstance(values, dict):
            values = list(values)
        if isinstance(values, list):
            for value in values:
                identifier = str(value)
                variables.append(
                    {
                        "id": identifier,
                        "description": str(labels.get(identifier, "")),
                        "standard_name": "",
                        "unit": "",
                    }
                )

    unique: dict[str, dict[str, str]] = {}
    for variable in variables:
        identifier = variable["id"].strip()
        if not identifier:
            continue
        current = unique.setdefault(identifier, {"id": identifier, "description": "", "standard_name": "", "unit": ""})
        for key in ("description", "standard_name", "unit"):
            if not current[key] and variable[key]:
                current[key] = variable[key]
    return list(unique.values())


def _field(available: bool, evidence: list[str] | None = None) -> FieldAssessment:
    return FieldAssessment(available=available, evidence=_brief(evidence or []))


def assess_metadata(
    service: str,
    source_url: str,
    document: dict[str, Any],
    *,
    parent_identifier: str | None = None,
    form: Any | None = None,
) -> DatasetAssessment:
    """Map native STAC/CMEMS fields to Data Skunk's common metadata checklist."""

    properties = _properties(document)
    extent = document.get("extent") if isinstance(document.get("extent"), dict) else {}
    spatial = extent.get("spatial") if isinstance(extent.get("spatial"), dict) else {}
    temporal = extent.get("temporal") if isinstance(extent.get("temporal"), dict) else {}
    dimensions = properties.get("cube:dimensions") or document.get("cube:dimensions") or {}
    dimensions = dimensions if isinstance(dimensions, dict) else {}
    variables = _item_variables(document, form)

    identifier = str(document.get("id") or "")
    title = _text_values(document.get("title") or properties.get("title"))
    description = _text_values(document.get("description") or properties.get("description"))

    providers: list[str] = []
    for provider in document.get("providers", []):
        if isinstance(provider, dict):
            providers.extend(_text_values(provider.get("name") or provider.get("description")))
    providers.extend(_text_values(properties.get("provider") or properties.get("producer") or properties.get("institution")))

    keywords = _text_values(document.get("keywords") or properties.get("keywords"))
    for key in ("areas", "mainVariables", "themes", "subjects"):
        keywords.extend(_text_values(properties.get(key)))

    bbox = _text_values(document.get("bbox"))
    if not bbox:
        bbox = _text_values(spatial.get("bbox"))
    geometry = document.get("geometry") or properties.get("geometry") or document.get("proj:geometry")

    temporal_values = _text_values(
        [properties.get("start_datetime"), properties.get("end_datetime"), properties.get("datetime")]
    )
    if not temporal_values:
        temporal_values = _text_values(temporal.get("interval"))

    time_steps: list[str] = []
    vertical_names: list[str] = []
    vertical_steps: list[str] = []
    spatial_steps: list[str] = []
    crs_values: list[str] = _text_values(document.get("proj:epsg") or properties.get("proj:epsg"))
    for name, dimension in dimensions.items():
        if not isinstance(dimension, dict):
            continue
        axis = str(dimension.get("axis", "")).lower()
        kind = str(dimension.get("type", "")).lower()
        step = _text_values(dimension.get("step"))
        if axis == "t" or kind == "temporal" or name.lower() == "time":
            time_steps.extend(step)
        if axis in {"x", "y"} or name.lower() in {"longitude", "latitude", "lon", "lat", "x", "y"}:
            spatial_steps.extend(step)
        if axis == "z" or name.lower() in {"depth", "elevation", "altitude", "pressure", "level", "lev", "z"}:
            vertical_names.append(name)
            vertical_steps.extend(step)
            values = dimension.get("values")
            if isinstance(values, list) and values:
                vertical_steps.append(f"{len(values)} explicit levels")
        crs_values.extend(_text_values(dimension.get("reference_system")))

    temporal_resolution = time_steps + _text_values(
        properties.get("temporal_resolution") or properties.get("temporalResolution") or properties.get("tempResolutions")
    )
    spatial_resolution = spatial_steps + _text_values(
        properties.get("spatial_resolution") or properties.get("spatialResolution") or properties.get("geoResolution")
    )
    grid_type = _text_values(
        properties.get("grid_type") or properties.get("gridType") or properties.get("grid_mapping")
    )
    data_type = _text_values(
        properties.get("data_type")
        or properties.get("dataType")
        or properties.get("featureType")
        or properties.get("featureTypes")
    )
    product_type = _text_values(
        properties.get("product_type")
        or properties.get("productType")
        or properties.get("processingLevel")
    )
    product_type.extend([keyword for keyword in keywords if keyword.lower().startswith("product type:")])

    fields = {
        "identifier": _field(bool(identifier), [identifier]),
        "title": _field(bool(title), title),
        "description": _field(bool(description), description),
        "provider": _field(bool(providers), providers),
        "keywords": _field(bool(keywords), keywords),
        "variables": _field(bool(variables), [f"{item['id']}: {item['description']}" for item in variables]),
        "cf_standard_names": _field(
            any(item["standard_name"] for item in variables),
            [item["standard_name"] for item in variables if item["standard_name"]],
        ),
        "units": _field(any(item["unit"] for item in variables), [item["unit"] for item in variables if item["unit"]]),
        "bounding_box": _field(bool(bbox), bbox),
        "footprint": _field(bool(geometry), [str(geometry.get("type", "geometry"))] if isinstance(geometry, dict) else []),
        "temporal_extent": _field(bool(temporal_values), temporal_values),
        "temporal_resolution": _field(bool(temporal_resolution), temporal_resolution),
        "spatial_resolution": _field(bool(spatial_resolution), spatial_resolution),
        "crs": _field(bool(crs_values), crs_values),
        "grid_type": _field(bool(grid_type), grid_type),
        "vertical_dimensions": _field(bool(vertical_names), vertical_names),
        "vertical_resolution": _field(bool(vertical_steps), vertical_steps),
        "data_type": _field(bool(data_type), data_type),
        "product_type": _field(bool(product_type), product_type),
    }
    completeness = 100 * sum(field.available for field in fields.values()) / len(METADATA_FIELDS)
    return DatasetAssessment(
        service=service,
        identifier=identifier or source_url,
        source_url=source_url,
        parent_identifier=parent_identifier or document.get("collection"),
        fields=fields,
        completeness_percent=round(completeness, 1),
    )


async def _fetch_forms(
    harvester: JsonHarvester, documents: list[tuple[str, dict[str, Any]]]
) -> tuple[dict[str, Any], list[str]]:
    targets: dict[str, str] = {}
    for source_url, document in documents:
        form_url = _first_link(document, "form", source_url)
        if form_url:
            targets[source_url] = form_url
    responses = await harvester.get_many(list(dict.fromkeys(targets.values())))
    by_url = {url: payload for url, payload, error in responses if payload is not None}
    errors = [error for _, _, error in responses if error]
    return {source: by_url[url] for source, url in targets.items() if url in by_url}, [error for error in errors if error]


async def crawl_stac_api(
    endpoint: ServiceEndpoint, harvester: JsonHarvester, max_datasets: int | None
) -> tuple[list[tuple[str, dict[str, Any]]], bool, list[str]]:
    """Read a STAC API /collections endpoint, following API pagination."""

    errors: list[str] = []
    url: str | None = endpoint.url
    seen_pages: set[str] = set()
    listed: list[tuple[str, dict[str, Any]]] = []
    verified = False
    while url and url not in seen_pages:
        seen_pages.add(url)
        try:
            page = await harvester.get_json(url)
        except Exception as error:
            errors.append(f"{diagnostic_url(url)}: {type(error).__name__}")
            break
        if not isinstance(page, dict) or not isinstance(page.get("collections"), list):
            errors.append(f"{diagnostic_url(url)}: response is not a STAC API collections document")
            break
        verified = True
        for collection in page["collections"]:
            if isinstance(collection, dict):
                self_url = _first_link(collection, "self", url)
                if self_url is None and isinstance(collection.get("id"), str):
                    self_url = f"{endpoint.url.rstrip('/')}/{collection['id']}"
                if self_url:
                    listed.append((self_url, collection))
        url = _first_link(page, "next", url)

    deduplicated: dict[str, dict[str, Any]] = {}
    for source_url, document in listed:
        deduplicated.setdefault(source_url, document)
    targets = list(deduplicated)
    if max_datasets is not None:
        targets = targets[:max_datasets]
    fetched = await harvester.get_many(targets)
    documents: list[tuple[str, dict[str, Any]]] = []
    for source_url, payload, error in fetched:
        if isinstance(payload, dict):
            documents.append((source_url, payload))
        else:
            errors.append(error or f"{diagnostic_url(source_url)}: collection document was not an object")
            documents.append((source_url, deduplicated[source_url]))
    return documents, verified, errors


async def crawl_static_stac(
    endpoint: ServiceEndpoint, harvester: JsonHarvester, max_datasets: int | None
) -> tuple[list[tuple[str, dict[str, Any]]], bool, list[str]]:
    """Traverse CMEMS product collections and their metadata-only dataset items."""

    errors: list[str] = []
    try:
        root = await harvester.get_json(endpoint.url)
    except Exception as error:
        return [], False, [f"{diagnostic_url(endpoint.url)}: {type(error).__name__}"]
    if not isinstance(root, dict) or root.get("type") not in {"Catalog", "Collection"}:
        return [], False, [f"{endpoint.url}: response is not a static STAC catalog"]

    # CMEMS root has product collections as child links.  Supporting nested children
    # keeps this correct if the service later adds intermediate catalogues.
    pending = _links(root, "child", endpoint.url)
    visited: set[str] = {endpoint.url}
    collections: list[tuple[str, dict[str, Any]]] = []
    while pending:
        batch = [url for url in dict.fromkeys(pending) if url not in visited]
        pending = []
        visited.update(batch)
        for source_url, payload, error in await harvester.get_many(batch):
            if not isinstance(payload, dict):
                errors.append(error or f"{diagnostic_url(source_url)}: catalog node was not an object")
                continue
            node_type = payload.get("type")
            if node_type == "Collection":
                collections.append((source_url, payload))
            pending.extend(_links(payload, "child", source_url))

    dataset_targets: list[tuple[str, str | None]] = []
    for source_url, collection in collections:
        parent = str(collection.get("id") or "") or None
        dataset_targets.extend((url, parent) for url in _links(collection, "item", source_url))
    unique_targets: dict[str, str | None] = {}
    for source_url, parent in dataset_targets:
        unique_targets.setdefault(source_url, parent)
    targets = list(unique_targets)
    if max_datasets is not None:
        targets = targets[:max_datasets]

    documents: list[tuple[str, dict[str, Any]]] = []
    for source_url, payload, error in await harvester.get_many(targets):
        if isinstance(payload, dict):
            payload.setdefault("collection", unique_targets[source_url])
            documents.append((source_url, payload))
        else:
            errors.append(error or f"{diagnostic_url(source_url)}: dataset metadata was not an object")
    return documents, True, errors


async def explore(
    services: list[ServiceEndpoint],
    *,
    cache_directory: Path,
    cache_ttl_hours: float,
    concurrency: int,
    timeout_seconds: float,
    retries: int,
    max_datasets: int | None,
    refresh: bool,
    fetch_forms: bool,
) -> ExplorerReport:
    """Harvest selected official catalogues and build a schema-validated report."""

    cache = DiskCache(cache_directory, timedelta(hours=cache_ttl_hours), refresh)
    service_reports: dict[str, ServiceReport] = {}
    assessments: list[DatasetAssessment] = []
    async with JsonHarvester(
        cache=cache,
        concurrency=concurrency,
        timeout_seconds=timeout_seconds,
        retries=retries,
    ) as harvester:
        for endpoint in services:
            if endpoint.kind == "stac-api":
                documents, verified, errors = await crawl_stac_api(endpoint, harvester, max_datasets)
            else:
                documents, verified, errors = await crawl_static_stac(endpoint, harvester, max_datasets)
            forms: dict[str, Any] = {}
            if fetch_forms and documents:
                forms, form_errors = await _fetch_forms(harvester, documents)
                errors.extend(form_errors)
            service_assessments = [
                assess_metadata(endpoint.key, source_url, document, form=forms.get(source_url))
                for source_url, document in documents
            ]
            counter = Counter(
                field for assessment in service_assessments for field, result in assessment.fields.items() if result.available
            )
            service_reports[endpoint.key] = ServiceReport(
                label=endpoint.label,
                endpoint=endpoint.url,
                catalog_kind=endpoint.kind,
                endpoint_verified=verified,
                discovered_datasets=len(documents),
                examined_datasets=len(service_assessments),
                field_availability={field: counter[field] for field in METADATA_FIELDS},
                errors=errors,
            )
            assessments.extend(service_assessments)

    report = ExplorerReport(
        generated_at=datetime.now(UTC),
        metadata_fields=list(METADATA_FIELDS),
        endpoints={endpoint.key: endpoint.url for endpoint in services},
        services=service_reports,
        datasets=assessments,
    )
    validation_errors = sorted(Draft202012Validator(ExplorerReport.model_json_schema()).iter_errors(report.model_dump(mode="json")), key=str)
    if validation_errors:
        raise RuntimeError(f"Generated report violates its JSON Schema: {validation_errors[0].message}")
    return report


app = typer.Typer(add_completion=False, help=__doc__)
console = Console()


@app.command()
def main(
    service: list[str] = typer.Option([], "--service", "-s", help="cds, ads, or cmems; repeat to select multiple."),
    output: Path = typer.Option(Path("reports/stac_metadata_assessment.json"), "--output", "-o"),
    cache_directory: Path = typer.Option(Path(".cache/stac"), "--cache-directory"),
    cache_ttl_hours: float = typer.Option(24.0, min=0.0, help="Set 0 to avoid cache reuse."),
    concurrency: int = typer.Option(8, min=1, max=32),
    timeout_seconds: float = typer.Option(30.0, min=1.0),
    retries: int = typer.Option(3, min=0, max=10),
    max_datasets: int | None = typer.Option(None, min=1, help="Limit for a quick, metadata-only sample."),
    refresh: bool = typer.Option(False, "--refresh", help="Ignore cached responses."),
    fetch_forms: bool = typer.Option(True, "--fetch-forms/--skip-forms", help="Read CDS/ADS variable selection metadata."),
) -> None:
    """Discover and assess published metadata; never download dataset assets."""

    selected = [entry.lower() for entry in service] or list(OFFICIAL_ENDPOINTS)
    unknown = sorted(set(selected) - set(OFFICIAL_ENDPOINTS))
    if unknown:
        raise typer.BadParameter(f"Unknown service(s): {', '.join(unknown)}")
    report = asyncio.run(
        explore(
            [OFFICIAL_ENDPOINTS[key] for key in selected],
            cache_directory=cache_directory,
            cache_ttl_hours=cache_ttl_hours,
            concurrency=concurrency,
            timeout_seconds=timeout_seconds,
            retries=retries,
            max_datasets=max_datasets,
            refresh=refresh,
            fetch_forms=fetch_forms,
        )
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    table = Table(title="Data Skunk metadata assessment")
    table.add_column("Service")
    table.add_column("Datasets", justify="right")
    table.add_column("Verified")
    table.add_column("Errors", justify="right")
    for key, result in report.services.items():
        table.add_row(key.upper(), str(result.examined_datasets), "yes" if result.endpoint_verified else "no", str(len(result.errors)))
    console.print(table)
    console.print(f"Wrote {len(report.datasets)} dataset assessments to [bold]{output}[/bold]")


if __name__ == "__main__":
    app()
