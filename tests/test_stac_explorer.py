from stac_explorer import ExplorerReport, METADATA_FIELDS, assess_metadata
from dataskunk.explorer.harvesting.stac import diagnostic_url


def test_assesses_cube_metadata() -> None:
    document = {
        "id": "example",
        "type": "Feature",
        "bbox": [-1, -2, 3, 4],
        "geometry": {"type": "Polygon", "coordinates": []},
        "properties": {
            "title": "Example cube",
            "description": "A metadata-only test fixture.",
            "producer": "Example provider",
            "cube:dimensions": {
                "time": {"type": "temporal", "axis": "t", "step": "PT1H"},
                "latitude": {"type": "spatial", "axis": "y", "step": 0.25, "reference_system": 4326},
                "depth": {"type": "spatial", "axis": "z", "values": [0, 10], "unit": "m"},
            },
            "cube:variables": {
                "thetao": {"name": {"en": "Sea water temperature"}, "standardName": "sea_water_temperature", "unit": "K"}
            },
            "featureType": "Grid",
            "productType": "Reanalysis",
        },
    }

    result = assess_metadata("test", "https://example.test/dataset.json", document)

    assert result.completeness_percent > 60
    assert result.fields["variables"].available
    assert result.fields["cf_standard_names"].available
    assert result.fields["units"].available
    assert result.fields["crs"].available
    assert result.fields["vertical_dimensions"].available


def test_report_schema_accepts_serialised_assessment() -> None:
    document = {"id": "minimal", "type": "Feature", "properties": {}}
    assessment = assess_metadata("test", "https://example.test/minimal.json", document)
    report = ExplorerReport(
        generated_at="2026-01-01T00:00:00Z",
        metadata_fields=list(METADATA_FIELDS),
        endpoints={"test": "https://example.test"},
        services={
            "test": {
                "label": "Test",
                "endpoint": "https://example.test",
                "catalog_kind": "static-stac",
                "endpoint_verified": True,
                "discovered_datasets": 1,
                "examined_datasets": 1,
                "field_availability": {field: 0 for field in METADATA_FIELDS},
            }
        },
        datasets=[assessment],
    )

    assert report.datasets[0].identifier == "minimal"


def test_diagnostic_url_removes_sensitive_components() -> None:
    assert diagnostic_url("https://user:secret@example.test/path?token=secret#fragment") == "https://example.test/path"
