"""Read explicit, private credential files and environment variables."""
from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Credentials:
    key: str | None = field(default=None, repr=False)
    username: str | None = field(default=None, repr=False)
    password: str | None = field(default=None, repr=False)


def load(provider: str, path: Path | None = None) -> Credentials | None:
    if provider not in {"cds", "ads", "cmems"}: raise ValueError("Unsupported provider")
    prefix = f"DATA_SKUNK_{provider.upper()}"
    key = os.environ.get(prefix + "_KEY")
    username, password = os.environ.get(prefix + "_USERNAME"), os.environ.get(prefix + "_PASSWORD")
    if provider == "cds": key = key or os.environ.get("CDSAPI_KEY")
    if provider == "cmems":
        username = username or os.environ.get("COPERNICUSMARINE_SERVICE_USERNAME")
        password = password or os.environ.get("COPERNICUSMARINE_SERVICE_PASSWORD")
    if (provider != "cmems" and key) or (provider == "cmems" and username and password):
        return Credentials(key=key, username=username, password=password)
    if (provider == "cmems" and (username or password)):
        raise ValueError("Incomplete provider credentials")
    selected = path or Path(os.environ.get(prefix + "_CREDENTIALS", f"credentials/{provider}/config.json"))
    if not selected.exists(): return None
    try:
        details = selected.stat()
        if not stat.S_ISREG(details.st_mode) or details.st_mode & 0o077:
            raise ValueError("Credential file must be a private regular file (mode 600)")
        if hasattr(os, "getuid") and details.st_uid != os.getuid():
            raise ValueError("Credential file must be owned by the current user")
        with selected.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict): raise ValueError("Invalid credential file")
        result = Credentials(key=data.get("key"), username=data.get("username"), password=data.get("password"))
        values = (result.username, result.password) if provider == "cmems" else (result.key,)
        if not all(isinstance(value, str) and value.strip() for value in values):
            raise ValueError("Incomplete provider credentials")
        return result
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Cannot read credential file") from None
