"""Shared controls for metadata-only authenticated provider operations."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from dataskunk.explorer.enrichment.base import digest, now


class RateLimiter:
    def __init__(self, interval=0.25):
        self.interval, self.next_request, self.requests = interval, 0.0, 0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            delay = self.next_request - time.monotonic()
            if delay > 0: time.sleep(delay)
            self.next_request = time.monotonic() + self.interval
            self.requests += 1


def secret_variants(secrets):
    originals = [secret for secret in secrets if isinstance(secret, str) and secret]
    variants = set(originals)
    for secret in originals:
        variants.add(quote(secret, safe=""))
        variants.add(base64.b64encode(secret.encode()).decode())
    if len(originals) >= 2:
        combined = f"{originals[-2]}:{originals[-1]}"
        variants.add(combined)
        variants.add(base64.b64encode(combined.encode()).decode())
    return tuple(variants)


def scrub(value, secrets):
    """Fail closed on secret-bearing keys, URL query strings and known values."""
    if isinstance(value, dict):
        return {str(k): scrub(v, secrets) for k, v in value.items() if not re.search(r"(?i)(password|token|secret|credential|authorization|api.?key|signature|cookie)", str(k)) and not any(secret and secret in str(k) for secret in secrets)}
    if isinstance(value, list): return [scrub(v, secrets) for v in value]
    if isinstance(value, str):
        if any(secret and secret in value for secret in secrets): return "[redacted]"
        def clean_url(match):
            token = match.group(0)
            # Preserve prose punctuation without letting it enter the URL parser.
            url = token.rstrip(".,;!?)")
            suffix = token[len(url):]
            try:
                parts = urlsplit(url)
                if not parts.hostname or parts.username or parts.password: return "[redacted]" + suffix
                return urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")) + suffix
            except ValueError:
                return "[redacted]" + suffix
        return re.sub(r"https?://[^\s<>\"']+", clean_url, value)
    if value is None or isinstance(value, (int, float, bool)): return value
    return None


def contains_redaction(value):
    if isinstance(value, dict): return any(contains_redaction(v) for v in value.values())
    if isinstance(value, list): return any(contains_redaction(v) for v in value)
    return isinstance(value, str) and "[redacted]" in value


class ApiCache:
    def __init__(self, path: Path, ttl_seconds=86400, secrets=()):
        self.path, self.ttl, self.secrets = path, ttl_seconds, tuple(secrets)

    def namespace(self):
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        salt_path = self.path / ".namespace_key"
        try:
            fd = os.open(salt_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            salt = salt_path.read_bytes()
        else:
            salt = os.urandom(32)
            with os.fdopen(fd, "wb") as handle: handle.write(salt)
        if len(salt) != 32: raise ValueError("Invalid metadata cache namespace")
        return hmac.new(salt, json.dumps(self.secrets).encode(), hashlib.sha256).hexdigest()

    def path_for(self, provider, dataset):
        return self.path / (digest(f"{self.namespace()}\0{provider}\0{dataset}".encode()) + ".json")

    def get(self, provider, dataset, *, offline=False):
        target = self.path_for(provider, dataset)
        if not target.is_file() or (not offline and time.time() - target.stat().st_mtime > self.ttl): return None
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if data["provider"] != provider or data["dataset_id"] != dataset: return None
            if data["sha256"] != digest(json.dumps(data["claims"], sort_keys=True, ensure_ascii=False).encode()): return None
            return data
        except (OSError, ValueError, KeyError, TypeError): return None

    def put(self, provider, dataset, claims, secrets, metadata_status="ok"):
        cleaned = scrub(claims, secret_variants(secrets))
        for claim in cleaned:
            if contains_redaction(claim.get("value")):
                claim["validation_status"] = "undetermined"
        record = {"provider": provider, "dataset_id": dataset, "retrieved_at": now(), "status": metadata_status, "claims": cleaned, "sha256": digest(json.dumps(cleaned, sort_keys=True, ensure_ascii=False).encode())}
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = self.path_for(provider, dataset)
        fd, temporary = tempfile.mkstemp(prefix=".metadata-", dir=self.path)
        with os.fdopen(fd, "w", encoding="utf-8") as handle: json.dump(record, handle, ensure_ascii=False)
        Path(temporary).replace(target)
        return record
