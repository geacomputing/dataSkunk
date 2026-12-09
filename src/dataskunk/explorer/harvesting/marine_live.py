"""Bounded, resumable public Marine Toolbox catalogue verification."""
from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.providers.api_base import quiet_client, scrub

_LOCK = _NEXT = _COUNT = None
_INTERVAL = 0.2


def init_worker(lock, next_request, counter, interval):
    global _LOCK, _NEXT, _COUNT, _INTERVAL
    _LOCK, _NEXT, _COUNT, _INTERVAL = lock, next_request, counter, interval


def query_product(args):
    product, directory, refresh = args
    target = Path(directory) / (digest(product.encode()) + ".json")
    if target.exists() and not refresh:
        try:
            record = json.loads(target.read_bytes())
            age = time.time() - target.stat().st_mtime
            if record.get("product_id") == product and record.get("status") in {"ok", "not_in_toolbox"} and 0 <= age < 86400: return product, "cached"
        except (ValueError, OSError): pass
    import requests
    from urllib3.util.retry import Retry
    import copernicusmarine
    from unittest.mock import patch
    original = requests.Session.send
    def send(session, request, **kwargs):
        with _LOCK:
            delay = _NEXT.value - time.monotonic()
            if delay > 0: time.sleep(delay)
            _NEXT.value = time.monotonic() + _INTERVAL
            _COUNT.value += 1
        if kwargs.get("verify") is False: raise ValueError("TLS verification is required")
        session.get_adapter(request.url).max_retries = Retry(total=0)
        return original(session, request, **kwargs)
    status, payload, failure_kind = "error", None, None
    for attempt in range(3):
        try:
            with quiet_client(), patch.object(requests.Session, "send", send):
                result = copernicusmarine.describe(product_id=product, show_all_versions=True, max_concurrent_requests=1, disable_progress_bar=True, raise_on_error=True)
                payload = scrub(result.model_dump(mode="json"), ())
            status = "ok"
            break
        except (Exception, SystemExit) as error:
            failure_kind = type(error).__name__
            if failure_kind in {"ProductNotFound", "DatasetNotFound"}:
                status = "not_in_toolbox"
                break
            code = getattr(getattr(error, "response", None), "status_code", None)
            if code is not None and code not in {408, 429, 500, 502, 503, 504}: break
            if attempt < 2: time.sleep(0.5 * (2 ** attempt))
    record = {"product_id": product, "status": status, "failure_kind": failure_kind, "retrieved_at": datetime.now(timezone.utc).isoformat(), "payload": payload}
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".marine-", dir=target.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as handle: json.dump(record, handle, ensure_ascii=False)
    Path(temporary).replace(target)
    return product, status


def summarize(baseline, directory, output, requests, elapsed):
    from copernicusmarine.catalogue_parser.models import get_version_and_part_from_full_dataset_id
    records = [d for d in json.loads(baseline.read_bytes())["datasets"] if d["service"] == "cmems"]
    by_product = defaultdict(list)
    for item in records: by_product[item.get("parent_identifier")].append(item)
    rows = []; product_states = Counter()
    for product, items in by_product.items():
        path = directory / (digest(product.encode()) + ".json") if product else None
        snapshot_raw = b""
        try:
            snapshot_raw = path.read_bytes() if path else b""
            live = json.loads(snapshot_raw) if snapshot_raw else {}
        except (OSError, ValueError): live = {}
        product_states[live.get("status", "unqueried")] += 1
        choices = defaultdict(list)
        if live.get("status") == "ok":
            for entry in (live.get("payload") or {}).get("products", []):
                if entry.get("product_id") != product: continue
                for dataset in entry.get("datasets", []):
                    for version in dataset.get("versions", []):
                        for part in version.get("parts", []):
                            choices[(dataset.get("dataset_id"), part.get("name"))].append({"version": str(version.get("label")), "service_count": len(part.get("services") or []), "part": part.get("name"), "released_date": part.get("released_date"), "retired_date": part.get("retired_date"), "url_metadata": part.get("url_metadata")})
        for item in items:
            try: base, version, part = get_version_and_part_from_full_dataset_id(item["identifier"])
            except Exception:
                rows.append({"dataset_id": item["identifier"], "product_id": product, "query_status": "identifier_error", "service_metadata": "unknown", "data_availability": "unknown", "successor": None}); continue
            options = choices.get((base, part), [])
            exact = next((v for v in options if v["version"] == version), None)
            source = Path(".cache/stac") / (digest(item["source_url"].encode()) + ".json")
            try: raw = json.loads(source.read_bytes()); retired = (raw.get("properties") or {}).get("admp_retired_date")
            except (OSError, ValueError): retired = None
            def not_future(value):
                if not value: return True
                try:
                    result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                    if result.tzinfo is None: result = result.replace(tzinfo=timezone.utc)
                    return result <= datetime.now(timezone.utc)
                except ValueError: return False
            candidates = [v for v in options if v["service_count"] and v["version"].isdigit() and version.isdigit() and int(v["version"]) > int(version) and not_future(v["released_date"])]
            successor = max(candidates, key=lambda x: int(x["version"])) if candidates else None
            successor_url = successor.get("url_metadata") if successor else None
            successor_id = unquote(urlsplit(successor_url).path.rstrip("/").split("/")[-2]) if successor_url and urlsplit(successor_url).path.endswith("/dataset.stac.json") else None
            rows.append({"dataset_id": item["identifier"], "product_id": product, "version": version, "part": part, "query_status": live.get("status", "unqueried"), "source_snapshot_sha256": digest(snapshot_raw) if snapshot_raw else None, "source_retrieved_at": live.get("retrieved_at"), "catalogue_retired_at": retired, "service_metadata": ("published" if exact and exact["service_count"] else "not_published_in_response") if live.get("status") == "ok" else "unknown", "data_availability": "unknown", "successor": {"dataset_id": successor_id, "dataset_base": base, "version": successor["version"], "part": part, "source_url": successor_url, "released_date": successor["released_date"], "certainty": "possible", "basis": "same product, parsed dataset base and part; later Toolbox version with service metadata; equivalence not independently verified"} if successor else None})
    output.mkdir(parents=True, exist_ok=True)
    (output / "marine_verification.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    def retired_in_past(row):
        value = row.get("catalogue_retired_at")
        if not value: return False
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None: parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed <= datetime.now(timezone.utc)
        except ValueError: return False
    summary_path = output / "marine_verification_summary.json"
    history = []
    if summary_path.exists():
        try:
            old_summary = json.loads(summary_path.read_bytes())
            history = old_summary.get("previous_runs", []) + [{key: old_summary.get(key) for key in ("http_requests_this_run", "elapsed_seconds", "dataset_query_status")}]
        except (ValueError, OSError): pass
    summary = {"datasets": len(rows), "products": len(by_product), "product_query_status": dict(product_states), "dataset_query_status": dict(Counter(r["query_status"] for r in rows)), "retirement_dates_published": sum(bool(r.get("catalogue_retired_at")) for r in rows), "retired_in_past": sum(retired_in_past(r) for r in rows), "possible_successors_for_retired": sum(bool(retired_in_past(r) and r["successor"]) for r in rows), "service_metadata": dict(Counter(r["service_metadata"] for r in rows)), "data_availability": "unknown", "http_requests_this_run": requests, "elapsed_seconds": round(elapsed, 2), "previous_runs": history, "baseline_sha256": digest(baseline.read_bytes())}
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("reports/stac_metadata_assessment.json"))
    parser.add_argument("--cache", type=Path, default=Path(".cache/marine_live"))
    parser.add_argument("--output", type=Path, default=Path("reports/explorer_core"))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--interval", type=float, default=0.2)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    if args.workers < 1 or args.workers > 8 or args.interval < 0.1: parser.error("workers must be 1–8 and interval at least 0.1 seconds")
    items = json.loads(args.baseline.read_bytes())["datasets"]
    products = sorted({d["parent_identifier"] for d in items if d["service"] == "cmems" and d.get("parent_identifier")})
    ctx = multiprocessing.get_context("spawn"); lock = ctx.Lock(); next_time = ctx.Value("d", 0); counter = ctx.Value("i", 0)
    started = time.monotonic()
    with ctx.Pool(args.workers, initializer=init_worker, initargs=(lock, next_time, counter, args.interval)) as pool:
        for _ in pool.imap_unordered(query_product, ((p, str(args.cache), args.refresh) for p in products)): pass
    result = summarize(args.baseline, args.cache, args.output, counter.value, time.monotonic() - started)
    print(json.dumps(result, indent=2))


if __name__ == "__main__": main()
