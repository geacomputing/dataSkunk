"""Optional, local, manually curated claims; entries never overwrite sources."""
import json
from pathlib import Path
from dataskunk.explorer.enrichment.base import candidate, digest


def load_registry(path: Path):
    raw = path.read_bytes()
    records = json.loads(raw)
    if not isinstance(records, list): raise ValueError("Registry must be a JSON array")
    for item in records:
        if not isinstance(item, dict) or not all(k in item for k in ("provider", "dataset_id", "field", "value", "source")):
            raise ValueError("Registry entries require provider, dataset_id, field, value and source")
    return records, digest(raw)


def claims(records, provider, dataset_id):
    return [candidate(item["field"], item["value"], item["source"], item.get("method", "manual registry"), item.get("origin", "explicit"), scope=item.get("scope", "dataset")) for item in records if item["provider"] == provider and item["dataset_id"] == dataset_id]
