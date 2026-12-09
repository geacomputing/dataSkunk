"""Credential diagnostics deliberately never open or print credential content."""
from __future__ import annotations

import os
import stat
from pathlib import Path


def credential_file_status(provider: str, path: Path) -> dict:
    if provider not in {"cds", "ads", "cmems"}: raise ValueError("Unsupported provider")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"provider": provider, "file": "missing", "private": False}
    except OSError:
        return {"provider": provider, "file": "unreadable", "private": False}
    regular = stat.S_ISREG(info.st_mode)
    owned = not hasattr(os, "getuid") or info.st_uid == os.getuid()
    return {"provider": provider, "file": "regular" if regular else "unsupported", "private": bool(regular and owned and not (info.st_mode & 0o077))}
