#!/usr/bin/env python3
"""Compatibility entry point for the catalogue explorer."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from dataskunk.explorer.harvesting import stac as _implementation
from dataskunk.explorer.harvesting.stac import *  # noqa: F403 - preserve existing public imports


def __getattr__(name):
    return getattr(_implementation, name)


if __name__ == "__main__":
    _implementation.app()
