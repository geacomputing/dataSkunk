"""Build a portable local query projection from a normalized JSONL snapshot.

This is a lossless projection for the current query implementation, not a
replacement for the source catalogue and not a spatial index.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


DATASET_KEYS = ("identifier", "provider", "spatial", "temporal", "vertical", "access_methods", "catalogue_status", "classifications")
VARIABLE_KEYS = ("identifier", "identifier_provenance", "standard_names", "spatial", "temporal", "vertical")
PROJECTION_VERSION = 3


def project(record):
    result = {key: record[key] for key in DATASET_KEYS if key in record}
    result["variables"] = []
    for value in record.get("variables", []):
        projected = {key: value[key] for key in VARIABLE_KEYS if key in value}
        aliases = (value.get("extensions") or {}).get("semantic_aliases")
        if aliases is not None: projected["extensions"] = {"semantic_aliases": aliases}
        result["variables"].append(projected)
    result["claims"] = {key: value for key, value in (record.get("claims") or {}).items() if key in {"temporal_start", "temporal_end"}}
    extensions = record.get("extensions") or {}
    properties = extensions.get("provider_properties") or {}
    result["extensions"] = {"provider_properties": {"admp_retired_date": properties.get("admp_retired_date")}}
    if "variable_inventory_complete" in extensions:
        result["extensions"]["variable_inventory_complete"] = extensions["variable_inventory_complete"]
    return result


def build(source: Path, target: Path):
    if source.resolve() == target.resolve():
        raise ValueError("Projection must not overwrite the source")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    checksum = hashlib.sha256(); count = 0
    try:
        with source.open("rb") as src, temp.open("w", encoding="utf-8") as out:
            for line in src:
                checksum.update(line)
                if not line.strip(): continue
                out.write(json.dumps(project(json.loads(line)), ensure_ascii=False, separators=(",", ":")) + "\n")
                count += 1
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    result = {"projection_version": PROJECTION_VERSION, "source_sha256": checksum.hexdigest(), "records": count, "projection_bytes": target.stat().st_size,
              "projection_sha256": file_hash(target)}
    manifest = target.with_suffix(target.suffix + ".manifest.json")
    temporary_manifest = manifest.with_suffix(manifest.suffix + ".tmp")
    temporary_manifest.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    temporary_manifest.replace(manifest)
    return result


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_fresh(source: Path, target: Path):
    """Verify source and projection bytes before using a persisted projection."""
    try:
        manifest = json.loads(target.with_suffix(target.suffix + ".manifest.json").read_text(encoding="utf-8"))
        return (manifest.get("projection_version") == PROJECTION_VERSION and manifest["source_sha256"] == file_hash(source)
                and manifest["projection_sha256"] == file_hash(target))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.target)))


if __name__ == "__main__":
    main()
