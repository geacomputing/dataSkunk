"""Metadata-only cache and common enrichment primitives."""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from dataskunk.explorer.audit.engine import validate


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MetadataCache:
    """Fetch only explicitly selected metadata URLs, never data chunks or files."""

    def __init__(self, path: Path, stac: Path, offline: bool = False):
        self.path, self.stac, self.offline = path, stac, offline
        self.requests = 0
        self.sources = {}
        self.errors = []

    def read(self, url: str, *, fetch: bool = False) -> bytes | None:
        parsed_url = urlparse(url)
        if parsed_url.username or parsed_url.password or parsed_url.query or parsed_url.fragment:
            self.errors.append({"url": "[redacted URL]", "error": "URLs containing userinfo, query strings or fragments are not cached or fetched"})
            return None
        key = digest(url.encode())
        target = self.path / (key + ".json")
        if target.exists():
            record = json.loads(target.read_text(encoding="utf-8"))
            raw = bytes.fromhex(record["body_hex"])
            if digest(raw) != record["sha256"] or record["url"] != url:
                raise ValueError(f"Invalid cache entry: {target}")
            self.sources[url] = {k: record[k] for k in ("sha256", "retrieved_at", "byte_count")}
            return raw
        original = self.stac / (key + ".json")
        if original.exists():
            raw = original.read_bytes()
            self.sources[url] = {"sha256": digest(raw), "retrieved_at": None, "byte_count": len(raw), "note": "legacy cache did not store retrieval time"}
            return raw
        if self.offline or not fetch:
            self.errors.append({"url": url, "error": "not cached"})
            return None
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("Only HTTPS metadata endpoints are permitted")
        # A caller opts into a known form, constraints, CF table, or Zarr metadata object.
        try:
            for attempt in range(3):
                try:
                    self.requests += 1
                    with httpx.stream("GET", url, follow_redirects=True, timeout=30, headers={"User-Agent": "DataSkunk-enrichment/0.1"}) as response:
                        response.raise_for_status()
                        chunks, size = [], 0
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > 20_000_000: raise ValueError("Metadata response exceeds 20 MB")
                            chunks.append(chunk)
                    raw = b"".join(chunks)
                    break
                except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as error:
                    if isinstance(error, httpx.HTTPStatusError) and error.response.status_code not in (408, 429, 500, 502, 503, 504): raise
                    if attempt == 2: raise
                    time.sleep(0.5 * (2 ** attempt))
            record = {"url": url, "retrieved_at": now(), "sha256": digest(raw), "byte_count": len(raw), "body_hex": raw.hex()}
            self.path.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(record), encoding="utf-8")
            self.sources[url] = {k: record[k] for k in ("sha256", "retrieved_at", "byte_count")}
            return raw
        except (httpx.HTTPError, ValueError) as error:
            self.errors.append({"url": url, "error": str(error)})
            return None

    def json(self, url: str, *, fetch: bool = False):
        raw = self.read(url, fetch=fetch)
        if raw is None: return None
        try: return json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            self.errors.append({"url": url, "error": str(error)})
            return None


def candidate(field, value, url, method, kind="explicit", *, scope="dataset", validation=None):
    status, reason = validate(field, [(method, value)])
    return {"field": field, "value": value, "source_endpoint": url, "extraction_method": method,
            "value_origin": kind, "scope": scope, "validation_status": validation or status, "validation_detail": reason}
