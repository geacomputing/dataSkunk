import json

import pandas as pd
import pytest
from pydantic import ValidationError

from dataskunk.core.models.metadata import Availability, CatalogueStatus, Claim, Dataset, MetadataStatus, Provider
from dataskunk.explorer.audit.engine import COMMON
from dataskunk.explorer.enrichment.base import digest
from dataskunk.explorer.enrichment.pilot import run
from dataskunk.explorer.normalization.common import normalize


def test_unknown_availability_and_valid_claim_invariants():
    dataset = Dataset(identifier="x", provider=Provider(identifier="example"))
    assert dataset.availability == Availability.UNKNOWN
    assert dataset.service_availability == Availability.UNKNOWN
    assert dataset.catalogue_status == CatalogueStatus.UNKNOWN
    assert Availability.CONFIRMED_UNAVAILABLE != Availability.UNKNOWN
    with pytest.raises(ValidationError):
        Claim(status=MetadataStatus.VALID)
    assert "availability" in Dataset.model_json_schema()["properties"]


def test_variable_dimensions_are_specific_and_product_claims_not_promoted():
    url = "https://example.test/item"
    doc = {"collection": "product", "properties": {"cube:dimensions": {"depth": {"type": "spatial", "axis": "z", "values": [0, 10]}, "time": {"type": "temporal", "step": "P1D"}}, "cube:variables": {"surface": {"dimensions": ["time"]}, "volume": {"dimensions": ["time", "depth"]}}}}
    entry = {"identifier": "d", "provider": "example", "source_url": url, "baseline": {}, "candidates": [{"field": "grid_type", "value": "regular", "source_endpoint": url, "extraction_method": "product.grid", "retrieval_timestamp": None, "value_origin": "inherited", "scope": "product", "validation_status": "explicit_valid", "validation_detail": "", "conflict": False}]}
    result = normalize(entry, doc, {url: {"sha256": "abc"}})
    assert not result.spatial.grid_types
    assert result.product.claims["grid_type"][0].value == "regular"
    assert not result.variables[0].vertical
    assert result.variables[1].vertical[0].values == [0, 10]
    assert result.variables[1].availability == Availability.UNKNOWN


def test_variable_scoped_claims_do_not_leak_between_variables():
    url = "https://example.test/item"
    doc = {"properties": {"cube:variables": {"temperature": {"dimensions": []}, "velocity": {"dimensions": []}}}}
    def candidate(scope, unit):
        return {"field": "variable_units", "value": unit, "source_endpoint": url, "extraction_method": "service.variables.units", "retrieval_timestamp": None, "value_origin": "explicit", "scope": scope, "validation_status": "explicit_valid", "validation_detail": "", "conflict": False}
    entry = {"identifier": "d", "provider": "cmems", "source_url": url, "baseline": {}, "candidates": [candidate("variable:temperature", "K"), candidate("variable:velocity", "m s-1")]}
    model = normalize(entry, doc, {url: {"sha256": "abc"}})
    assert [c.value for c in model.variables[0].units] == ["K"]
    assert [c.value for c in model.variables[1].units] == ["m s-1"]


def test_offline_pilot_integration_with_30_cached_records(tmp_path, monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "stream", lambda *a, **k: pytest.fail("network used during offline replay"))
    cache = tmp_path / "stac"; cache.mkdir()
    datasets, rows, selection = [], [], []
    for provider in ("cds", "ads", "cmems"):
        for index in range(10):
            identifier = f"{provider}-{index}"; url = f"https://example.test/{identifier}"
            selection.append((provider, identifier))
            datasets.append({"service": provider, "identifier": identifier, "source_url": url})
            (cache / (digest(url.encode()) + ".json")).write_text(json.dumps({"id": identifier, "properties": {}, "links": []}))
            for field in COMMON:
                rows.append({"provider": provider, "dataset_id": identifier, "field": field, "status": "missing", "reason": "fixture", "provenance": "[]"})
    report = tmp_path / "inventory.json"; report.write_text(json.dumps({"datasets": datasets}))
    audit = tmp_path / "audit.parquet"; pd.DataFrame(rows).to_parquet(audit)
    result = run(report, audit, cache, tmp_path / "other", tmp_path / "out", offline=True, selection=selection)
    assert len(result["datasets"]) == 30
    assert result["api_requests"] == 0
    assert (tmp_path / "out/pilot_comparison.csv").exists()


def test_variable_provenance_preserves_actual_paths_and_scope():
    from dataskunk.explorer.normalization.common import normalize
    from dataskunk.explorer.providers.extraction import extract
    url = "https://example.test/metadata"
    doc = {"id": "x", "cube:variables": {"t": {"units": "K", "standard_name": "air_temperature", "description": "Air temperature", "dimensions": ["longitude"]}},
           "cube:dimensions": {"longitude": {"type": "spatial", "axis": "x", "unit": "degrees", "step": 1}}}
    model = normalize({"provider": "test", "identifier": "x", "source_url": url, "baseline": {}, "candidates": []}, doc, {url: {"sha256": "fixture"}})
    variable = model.variables[0]
    assert variable.identifier_provenance[0].scope == "variable:t"
    assert variable.units[0].provenance.path == "cube:variables.t.units"
    assert variable.standard_names[0].provenance.path == "cube:variables.t.standard_name"
    assert variable.descriptions[0].provenance.path == "cube:variables.t.description"
    assert variable.units[0].provenance.scope == "variable:t"
    assert variable.spatial.axes[0].provenance.path == "cube:dimensions.longitude"
    extracted = extract("test", doc)
    assert extracted["variable_units"][0][0] == "cube:variables.t.units"
    assert extracted["spatial_resolution"][0][0] == "cube:dimensions.longitude.step"
