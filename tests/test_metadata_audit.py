import json
from pathlib import Path

import pandas as pd

from dataskunk.explorer.audit.engine import run, sha, validate
from dataskunk.explorer.providers.extraction import extract


def test_invalid_bbox_and_missing_are_distinct():
    assert validate("bounding_box", [("bbox", [0, -91, 20, 10])])[0] == "explicit_invalid"
    assert validate("bounding_box", [])[0] == "missing"
    assert validate("bounding_box", [("bbox", [170, -10, -170, 10])])[0] == "explicit_valid"


def test_cmems_cube_and_thumbnail_extraction():
    doc = {"assets": {"preview": {"roles": ["thumbnail"], "href": "https://example.test/preview"}}, "properties": {"cube:dimensions": {"depth": {"axis": "z", "values": [0, 10], "unit": "m"}}, "cube:variables": {"t": {"unit": "K", "standardName": "sea_water_temperature"}}}}
    values = extract("cmems", doc)
    assert values["vertical_coordinates"]
    assert values["variable_units"][0][1] == "K"
    assert not values["endpoints"]


def test_offline_audit_marks_missing_source_undetermined_and_keeps_provenance(tmp_path: Path):
    cache = tmp_path / "cache"; cache.mkdir()
    url = "https://example.test/one"
    doc = {"id": "one", "bbox": [0, 90, 10, 100], "properties": {}}
    (cache / (sha(url.encode()) + ".json")).write_text(json.dumps(doc))
    report = {"datasets": [{"service": "cds", "identifier": "one", "source_url": url}, {"service": "ads", "identifier": "two", "source_url": "https://example.test/missing"}], "services": {}}
    report_path = tmp_path / "report.json"; report_path.write_text(json.dumps(report))
    result = run(report_path, cache, tmp_path / "audit")
    records = pd.read_parquet(tmp_path / "audit/dataset_audit.parquet")
    bbox = records[(records.dataset_id == "one") & (records.field == "bounding_box")].iloc[0]
    assert bbox.status == "explicit_invalid"
    assert json.loads(bbox.provenance)[0]["path"] == "bbox"
    assert set(records[records.dataset_id == "two"].status) == {"undetermined"}
    assert result["missing_or_unreadable_source_documents"] == 1
    assert all((tmp_path / "audit" / name).is_file() for name in ["metadata_completeness.csv", "metadata_validity.csv", "metadata_gaps.csv", "metadata_audit.json", "metadata_audit.md"])
