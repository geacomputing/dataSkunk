"""Portable source-fixture checks; these are not reviewed query ground truth."""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from dataskunk.explorer.normalization.common import normalize


def test_all_reference_documents_normalize_offline_with_fixture_provenance():
    fixture = Path("tests/fixtures/reference60_stac.jsonl")
    manifest = json.loads(Path("config/reference60_candidates.json").read_text())
    expected = {(p, item["dataset_id"]): item for p, rows in manifest["providers"].items() for item in rows}
    seen = set()
    for line in fixture.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        key = item["provider"], item["dataset_id"]
        assert key not in seen and key in expected
        seen.add(key)
        payload = json.dumps(item["document"], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        checksum = hashlib.sha256(payload).hexdigest()
        assert checksum == item["fixture_sha256"] == expected[key]["fixture_sha256"]
        assert item["source_sha256"] == expected[key]["source_sha256"]
        parts = urlsplit(item["source_url"])
        assert parts.scheme == "https" and not (parts.username or parts.password or parts.query or parts.fragment)
        assert item["document"]["id"] == item["dataset_id"]
        entry = {"provider": item["provider"], "identifier": item["dataset_id"], "source_url": item["source_url"], "baseline": {}, "candidates": []}
        model = normalize(entry, item["document"], {item["source_url"]: {"sha256": checksum}})
        assert model.identifier == item["dataset_id"] and model.provider.identifier == item["provider"]
        for variable in model.variables:
            assert all(p.checksum == checksum for p in variable.identifier_provenance)
    assert seen == set(expected) and len(seen) == 60


def test_fixture_sanitizer_removes_synthetic_secrets():
    from scripts.build_reference_candidates import sanitize
    source = {"authorization": "SYNTHETIC-secret", "nested": [{"token": "SYNTHETIC-secret"}, "https://synthetic-user:SYNTHETIC-secret@example.test/data?token=SYNTHETIC-secret#private"]}
    cleaned = json.dumps(sanitize(source))
    assert "SYNTHETIC-secret" not in cleaned and "synthetic-user" not in cleaned
    assert "[redacted]" in cleaned


def test_manually_reviewed_source_variable_assertions():
    from dataskunk.explorer.discovery.query import Query, evaluate
    from dataskunk.explorer.sync.discovery import normalize_discovered
    assertions = json.loads(Path("config/reference_variable_assertions.json").read_text())
    fixtures = {item["dataset_id"]: item for item in (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())}
    models = {}
    assert assertions["status"] == "partial_source_review" and len(assertions["checks"]) == 20
    for assertion in assertions["checks"]:
        item = fixtures[assertion["dataset_id"]]
        assert item["source_sha256"] == assertion["source_sha256"]
        source = item["document"]["properties"]["cube:variables"][assertion["variable_id"]]
        assert source["standardName"] == assertion["published_standard_name"]
        if item["dataset_id"] not in models:
            from dataskunk.core.models.metadata import Dataset
            row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], item["document"], inventory_path=Path("fixture"), inventory_hash="fixture", inventory_timestamp="2026-12-09T12:00:00Z")
            models[item["dataset_id"]] = Dataset.model_validate(row)
        model = models[item["dataset_id"]]
        assert evaluate(model, Query(variable=assertion["variable_id"]))["match"] == assertion["expected_identifier_match"]
        assert evaluate(model, Query(variable=assertion["published_standard_name"]))["match"] == assertion["expected_unvalidated_standard_name_match"]


def test_manually_reviewed_provider_coverage_assertions():
    from dataskunk.core.models.metadata import Dataset
    from dataskunk.explorer.discovery.query import Query, evaluate
    from dataskunk.explorer.sync.discovery import normalize_discovered
    assertions = json.loads(Path("config/reference_coverage_assertions.json").read_text())
    fixtures = {item["dataset_id"]: item for item in (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())}
    assert assertions["status"] == "partial_source_review" and len(assertions["checks"]) == 20
    for assertion in assertions["checks"]:
        item = fixtures[assertion["dataset_id"]]
        assert item["source_sha256"] == assertion["source_sha256"]
        extent = item["document"]["extent"]
        assert extent["spatial"]["bbox"][0] == assertion["published_bbox"]
        assert extent["temporal"]["interval"][0] == assertion["published_interval"]
        row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], item["document"], inventory_path=Path("fixture"), inventory_hash="fixture", inventory_timestamp="2026-12-09T12:00:00Z")
        result = evaluate(Dataset.model_validate(row), Query(**assertion["query"]))
        assert result is not None
        normalized_global = {"cams-global-greenhouse-gas-forecasts", "cams-solar-radiation-timeseries", "reanalysis-era5-single-levels", "reanalysis-oras5"}
        if assertion["dataset_id"] in normalized_global:
            assert assertion["expected_metadata_match"] == "unknown"  # historic v1 expectation
            assert assertion["published_bbox"] == [0.0, -89.0, 360.0, 89.0]
            assert result["criteria"]["spatial"] == "possible" and result["match"] == "possible"
        else:
            assert result["match"] == assertion["expected_metadata_match"]


def test_manually_reviewed_multidimensional_source_assertions():
    from dataskunk.core.models.metadata import Dataset
    from dataskunk.explorer.discovery.query import Query, evaluate
    from dataskunk.explorer.sync.discovery import normalize_discovered
    assertions = json.loads(Path("config/reference_multidimensional_assertions.json").read_text())
    fixtures = {item["dataset_id"]: item for item in (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())}
    assert assertions["status"] == "partial_source_review" and len(assertions["checks"]) == 20
    for assertion in assertions["checks"]:
        item = fixtures[assertion["dataset_id"]]
        assert item["source_sha256"] == assertion["source_sha256"]
        source = item["document"]["properties"]["cube:variables"][assertion["variable_id"]]
        assert source["standardName"] == assertion["published_variable"]["standardName"]
        assert source["dimensions"] == assertion["published_variable"]["dimensions"]
        assert item["document"]["bbox"] == assertion["published_bbox"]
        props = item["document"]["properties"]
        assert [props["start_datetime"], props["end_datetime"]] == assertion["published_interval"]
        for name, axis in assertion["published_dimensions"].items():
            original = props["cube:dimensions"][name]
            for key in ("axis", "unit", "step", "extent"):
                if key in axis: assert axis[key] == original[key]
            if "values" in axis:
                assert axis["values"] == original["values"][:1000]
                assert axis["values_count"] == len(original["values"])
        row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], item["document"], inventory_path=Path("fixture"), inventory_hash="fixture", inventory_timestamp="2026-12-09T12:00:00Z")
        result = evaluate(Dataset.model_validate(row), Query(**assertion["query"]))
        assert result is not None
        derived_axes = {("cmems_mod_glo_phy_anfc_0.083deg_P1D-m_202406", "siconc"), ("cmems_mod_med_phy-cur_anfc_4.2km-3D_PT1H-m_202611", "vo")}
        if (assertion["dataset_id"], assertion["variable_id"]) in derived_axes and "spatial_resolution" in assertion["query"]:
            assert assertion["expected_metadata_match"] == "unknown"  # historic v1 expectation
            for name in ("latitude", "longitude"):
                axis = props["cube:dimensions"][name]
                assert axis["reference_system"] == 4326 and "unit" not in axis and 0 < axis["step"] < 0.1
            assert result["criteria"]["spatial_resolution"] == "possible" and result["match"] == "possible"
        else:
            assert result["match"] == assertion["expected_metadata_match"], assertion["dataset_id"]


def test_manually_reviewed_unknown_vertical_and_observation_cases():
    from dataskunk.core.models.metadata import Dataset
    from dataskunk.explorer.discovery.query import Query, evaluate
    from dataskunk.explorer.sync.discovery import normalize_discovered
    assertions = json.loads(Path("config/reference_unknown_assertions.json").read_text())
    fixtures = {item["dataset_id"]: item for item in (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())}
    assert assertions["status"] == "partial_source_review" and len(assertions["checks"]) == 9
    for assertion in assertions["checks"]:
        item = fixtures[assertion["dataset_id"]]
        assert item["source_sha256"] == assertion["source_sha256"]
        document = item["document"]
        props = document.get("properties") or {}
        assert not any(props.get(key) for key in ("featureType", "feature_type", "featureTypes", "cf_role", "platform", "platform_type", "observation_type"))
        assert not document.get("cf_role")
        assert not any(isinstance(v, dict) and v.get("cf_role") for v in (props.get("cube:variables") or {}).values())
        row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], document, inventory_path=Path("fixture"), inventory_hash="fixture", inventory_timestamp="2026-12-09T12:00:00Z")
        result = evaluate(Dataset.model_validate(row), Query(**assertion["query"]))
        assert result is not None and result["match"] == assertion["expected_metadata_match"]


def test_official_cf_aliases_match_published_variable_without_data_claims():
    from dataskunk.core.models.metadata import Dataset
    from dataskunk.explorer.discovery.query import Query, evaluate
    from dataskunk.explorer.sync.discovery import normalize_discovered
    reference = json.loads(Path("config/reference_cf_aliases.json").read_text())
    fixtures = (json.loads(line) for line in Path("tests/fixtures/reference60_stac.jsonl").open())
    item = next(row for row in fixtures if row["dataset_id"] == "cmems_obs-sl_glo_phy-ssh_my_allsat-l4-duacs-0.125deg_P1D_202411")
    source = item["document"]["properties"]["cube:variables"]["adt"]
    assert source["standardName"] == reference["canonical_name"] and source["unit"] == reference["canonical_units"]
    row = normalize_discovered(item["provider"], item["dataset_id"], item["source_url"], item["document"], inventory_path=Path("fixture"), inventory_hash="fixture", inventory_timestamp="2026-12-09T12:00:00Z")
    model = Dataset.model_validate(row)
    variable = next(v for v in model.variables if v.identifier == "adt")
    variable.standard_names[0].semantic_validation = {"status": "valid", "table": reference["source_url"], "table_sha256": reference["source_sha256"]}
    aliases = {alias: reference["canonical_name"] for alias in reference["aliases"]}
    for alias in reference["aliases"]:
        result = evaluate(model, Query(variable=alias, bbox=(20, 33, 25, 40), temporal=("2020-06-01", "2020-06-02")), aliases)
        assert result is not None and result["match"] == "possible"
        assert result["criteria"]["variable"] == "confirmed"
