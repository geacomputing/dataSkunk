"""Reproducible, offline field-level audit of the cached catalogue inventory."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pandas as pd
from pyproj import CRS
from rich.console import Console
from rich.table import Table
from shapely.geometry import shape, box

from dataskunk.explorer.providers.extraction import COMMON, extract

VERSION = "1.0.0"
CATEGORIES = {
    "identification": ["identifier", "title", "description", "provider", "keywords"],
    "spatial": ["bounding_box", "geometry", "crs", "spatial_resolution", "grid_type"],
    "temporal": ["temporal_extent", "temporal_start", "temporal_end", "temporal_resolution"],
    "vertical": ["vertical_dimensions", "vertical_coordinates", "vertical_units", "vertical_resolution"],
    "scientific": ["variables", "variable_descriptions", "variable_units", "cf_standard_names"],
    "access": ["product_type", "data_type", "access_methods", "endpoints", "formats"],
    "governance": ["license", "version", "updated"],
}
FIELD_CATEGORY = {field: category for category, fields in CATEGORIES.items() for field in fields}
RULES = {
    "classification": "explicit_valid: all present values pass the field's structural check; explicit_invalid: any fails; missing: no value in inspected document; undetermined: source or required auxiliary document unavailable, or test cannot establish validity; derived and not_applicable require affirmative evidence and are not assumed.",
    "completeness": "(explicit_valid + explicit_invalid + derived) / (all - not_applicable - undetermined); presence is independent of validity. Null means no assessable records.",
    "validity": "explicit_valid / (explicit_valid + explicit_invalid); null means no definitively validated values. Structural validity is not semantic correctness.",
    "consistency": "Independent geometry/bbox containment, temporal order, and duplicate provider/identifier checks; each is pass, fail, or undetermined. Consistency percentage is pass / (pass + fail).",
    "field_checks": "Nonempty values are structurally valid except: bbox requires four finite WGS84 coordinates and ordered latitude; geometry must be a valid nonempty GeoJSON geometry; CRS must parse with pyproj; temporal and updated values must parse as ISO dates; endpoints must use HTTP(S); resolution must be positive when numeric. CF names and units are checked only as nonempty strings, not against vocabularies. Open temporal bounds are allowed.",
    "coverage": "A field is marked undetermined for partial variable-unit or CF-name coverage. Explicit null and empty arrays are missing. No information is inferred from filenames, retrieval success, or product-level fields.",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cache_read(cache: Path, url: str, checksums: dict) -> tuple[object | None, str]:
    path = cache / (sha(url.encode()) + ".json")
    if not path.is_file(): return None, str(path)
    data = path.read_bytes()
    checksums[str(path)] = sha(data)
    try: return json.loads(data), str(path)
    except (ValueError, UnicodeDecodeError): return None, str(path)


def flatten(value):
    if isinstance(value, list):
        return [v for item in value for v in flatten(item)]
    return [value]


def bbox_value(value):
    values = flatten(value)
    if len(values) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
        raise ValueError("bbox must contain four finite numbers")
    west, south, east, north = values
    if not (-180 <= west <= 180 and -180 <= east <= 180 and -90 <= south <= north <= 90):
        raise ValueError("bbox coordinates are outside WGS84 bounds or latitude order")
    return values


def parsedate(value):
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def validate(field: str, evidence: list[tuple[str, object]]) -> tuple[str, str]:
    if not evidence: return "missing", "No value in inspected metadata"
    try:
        for path, value in evidence:
            if field == "bounding_box": bbox_value(value)
            elif field == "geometry":
                geom = shape(value)
                if geom.is_empty or not geom.is_valid: raise ValueError("empty or invalid geometry")
            elif field == "crs": CRS.from_user_input(value)
            elif field in {"updated", "temporal_start", "temporal_end"}: parsedate(value)
            elif field == "temporal_extent":
                for date in flatten(value):
                    if date is not None: parsedate(date)
            elif field == "endpoints":
                parsed = urlparse(str(value))
                if parsed.scheme not in {"http", "https"} or not parsed.netloc: raise ValueError("not an HTTP(S) URL")
            elif field in {"spatial_resolution", "vertical_resolution"} and isinstance(value, (int, float)):
                if not math.isfinite(value) or value <= 0: raise ValueError("resolution must be positive")
            elif field in {"identifier", "title", "description", "license", "version", "variable_units", "cf_standard_names"}:
                if not isinstance(value, str) or not value.strip(): raise ValueError("expected a nonempty string")
        return "explicit_valid", "Structural check passed"
    except Exception as error:
        return "explicit_invalid", str(error)


def consistency(doc, evidence):
    checks = {}
    try:
        bounds = bbox_value(evidence["bounding_box"][0][1])
        geom = shape(evidence["geometry"][0][1])
        if bounds[0] > bounds[2]: raise ValueError("antimeridian bbox")
        checks["geometry_within_bbox"] = "pass" if box(*bounds).buffer(1e-8).covers(geom) else "fail"
    except Exception: checks["geometry_within_bbox"] = "undetermined"
    try:
        props = doc.get("properties") or {}
        if props.get("start_datetime") is not None or props.get("end_datetime") is not None:
            start, end = props.get("start_datetime"), props.get("end_datetime")
        else:
            values = flatten(evidence["temporal_extent"][0][1]); start, end = values[0], values[1]
        if start is None or end is None: raise ValueError("open interval")
        checks["temporal_order"] = "pass" if parsedate(start) <= parsedate(end) else "fail"
    except Exception: checks["temporal_order"] = "undetermined"
    return checks


def percent(numerator, denominator):
    return round(100 * numerator / denominator, 2) if denominator else None


def run(report_path: Path, cache: Path, output: Path) -> dict:
    raw = report_path.read_bytes()
    report = json.loads(raw)
    checksums = {str(report_path): sha(raw)}
    for code_path in (Path(__file__), Path(__file__).parents[1] / "providers" / "extraction.py"):
        checksums[str(code_path)] = sha(code_path.read_bytes())
    rows, checks = [], []
    inventory = report.get("datasets", [])
    identifiers = Counter((d.get("service"), d.get("identifier")) for d in inventory)
    missing_sources = 0
    for dataset in inventory:
        provider, identifier, url = dataset["service"], dataset["identifier"], dataset["source_url"]
        doc, path = cache_read(cache, url, checksums)
        found = isinstance(doc, dict)
        if not found: missing_sources += 1; doc = {}
        form, form_path, form_missing = None, None, False
        for link in doc.get("links", []):
            if isinstance(link, dict) and link.get("rel") == "form" and link.get("href"):
                form, form_path = cache_read(cache, urljoin(url, link["href"]), checksums)
                form_missing = form is None
                break
        evidence = extract(provider, doc, form)
        variable_count = len((doc.get("properties") or {}).get("cube:variables", {}) or {})
        for field in COMMON:
            values = evidence[field]
            status, reason = validate(field, values)
            if not found:
                status, reason = "undetermined", "Source document missing or unreadable in cache"
            elif field in {"variables", "variable_descriptions", "formats"} and not values and form_missing:
                status, reason = "undetermined", "Linked form is missing or unreadable in cache"
            elif field in {"variable_descriptions", "variable_units", "cf_standard_names"} and provider == "cmems" and values and variable_count and len(values) < variable_count:
                status, reason = "undetermined", f"Partial variable coverage: {len(values)}/{variable_count}"
            provenance = [{"path": p, "value": v, "source": form_path if p.startswith("form[") else path} for p, v in values]
            rows.append({"provider": provider, "dataset_id": identifier, "source_url": url, "category": FIELD_CATEGORY[field], "field": field, "status": status, "reason": reason, "provenance": json.dumps(provenance, ensure_ascii=False, sort_keys=True)})
        dataset_checks = consistency(doc, evidence) if found else {"geometry_within_bbox": "undetermined", "temporal_order": "undetermined"}
        dataset_checks["unique_identifier"] = "pass" if identifiers[(provider, identifier)] == 1 else "fail"
        checks.extend({"provider": provider, "dataset_id": identifier, "check": key, "result": value} for key, value in dataset_checks.items())
    df = pd.DataFrame(rows)
    if df.empty: raise ValueError("Inventory contains no datasets")
    output.mkdir(parents=True, exist_ok=True)
    df.to_parquet(output / "dataset_audit.parquet", index=False)
    df[df.status.isin(["missing", "undetermined", "explicit_invalid"])].to_csv(output / "metadata_gaps.csv", index=False)
    summaries = []
    for keys, group in df.groupby(["provider", "category", "field"], sort=True):
        counts = group.status.value_counts().to_dict()
        present_count = sum(counts.get(k, 0) for k in ("explicit_valid", "explicit_invalid", "derived"))
        assessable = len(group) - counts.get("undetermined", 0) - counts.get("not_applicable", 0)
        valid = counts.get("explicit_valid", 0); invalid = counts.get("explicit_invalid", 0)
        summaries.append({"provider": keys[0], "category": keys[1], "field": keys[2], "total": len(group), **{key: counts.get(key, 0) for key in ("explicit_valid", "explicit_invalid", "derived", "missing", "not_applicable", "undetermined")}, "completeness_percent": percent(present_count, assessable), "validity_percent": percent(valid, valid + invalid)})
    summary = pd.DataFrame(summaries)
    summary.drop(columns="validity_percent").to_csv(output / "metadata_completeness.csv", index=False)
    summary.drop(columns="completeness_percent").to_csv(output / "metadata_validity.csv", index=False)
    check_frame = pd.DataFrame(checks)
    consistency_summary = []
    for (provider, check), group in check_frame.groupby(["provider", "check"], sort=True):
        counts = group.result.value_counts().to_dict(); passed = counts.get("pass", 0); failed = counts.get("fail", 0)
        consistency_summary.append({"provider": provider, "check": check, "pass": passed, "fail": failed, "undetermined": counts.get("undetermined", 0), "consistency_percent": percent(passed, passed + failed)})
    category_summary = []
    table = Table(title="Metadata completeness by provider and category")
    table.add_column("Provider"); table.add_column("Category"); table.add_column("Completeness", justify="right")
    for (provider, category), group in df.groupby(["provider", "category"], sort=True):
        counts = group.status.value_counts(); denom = len(group) - counts.get("undetermined", 0) - counts.get("not_applicable", 0)
        score = percent(sum(counts.get(k, 0) for k in ("explicit_valid", "explicit_invalid", "derived")), denom)
        category_summary.append({"provider": provider, "category": category, "completeness_percent": score, "assessable_fields": int(denom), "undetermined_fields": int(counts.get("undetermined", 0))})
        table.add_row(provider.upper(), category, f"{score:.2f}%" if score is not None else "n/a")
    Console().print(table)
    result = {"audit_version": VERSION, "executed_at_utc": datetime.now(timezone.utc).isoformat(), "inputs_sha256": dict(sorted(checksums.items())), "validation_rules": RULES, "dataset_counts": dict(sorted(Counter(d["service"] for d in inventory).items())), "missing_or_unreadable_source_documents": missing_sources, "source_report_counts": {k: {"examined": v.get("examined_datasets"), "errors": len(v.get("errors", []))} for k, v in report.get("services", {}).items()}, "category_completeness": category_summary, "field_results": summaries, "consistency_summary": consistency_summary, "consistency_checks": checks}
    (output / "metadata_audit.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# Offline metadata audit", "", f"Audit {VERSION}; executed {result['executed_at_utc']}", "", f"Dataset counts: {result['dataset_counts']}. Missing or unreadable source documents: {missing_sources}.", "", "## Completeness", "", "| Provider | Category | Completeness | Assessable fields | Undetermined |", "|---|---|---:|---:|---:|"]
    lines += [f"| {r['provider']} | {r['category']} | {r['completeness_percent']}% | {r['assessable_fields']} | {r['undetermined_fields']} |" for r in category_summary]
    lines += ["", "## Consistency", "", "| Provider | Check | Pass | Fail | Undetermined |", "|---|---|---:|---:|---:|"]
    lines += [f"| {r['provider']} | {r['check']} | {r['pass']} | {r['fail']} | {r['undetermined']} |" for r in consistency_summary]
    lines += ["", "## Most frequent observed gaps", "", "Counts refer to inspected dataset records; undetermined cases are shown separately in the CSV.", "", "| Provider | Field | Missing | Invalid | Undetermined |", "|---|---|---:|---:|---:|"]
    for provider in sorted(df.provider.unique()):
        provider_rows = [r for r in summaries if r["provider"] == provider]
        for r in sorted(provider_rows, key=lambda x: (-x["missing"], x["field"]))[:5]:
            lines.append(f"| {provider} | {r['field']} | {r['missing']} | {r['explicit_invalid']} | {r['undetermined']} |")
    lines += ["", "## Interpretation and normalization", "", "CDS and ADS expose collection metadata and separate request forms; form variable labels are not necessarily CF names or units. CMEMS exposes product collections and dataset items with cube dimensions, variables and assets; product and dataset identifiers have different scopes. This audit does not propagate product-level descriptions or licences to dataset items. Coordinate axes, variable names, access methods, formats and version identifiers require provider-aware normalization. An item's geometry can be a bounding polygon rather than an actual footprint. Empty fields can reflect metadata published elsewhere, and the cache represents only the existing inventory.", "", "Percentages reflect field presence, not correctness. Validity checks are structural, not CF-vocabulary or physical-unit verification. Derived and not-applicable states are reserved for affirmative evidence and are not inferred. Checksums, detailed rules, field counts and individual consistency results are in metadata_audit.json; provenance and reasons are in dataset_audit.parquet and metadata_gaps.csv."]
    (output / "metadata_audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result
