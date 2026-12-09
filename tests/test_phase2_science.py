import json
from pathlib import Path

import pytest

from dataskunk.core.models.metadata import Axis, Claim, Dataset, MetadataStatus, Provider, Spatial, Variable
from dataskunk.explorer.discovery.query import Query, evaluate, rank_candidate
from dataskunk.explorer.normalization.geography import normalize_bbox
from dataskunk.explorer.normalization.science import angular_linear_range, axis_resolution, resolution, vertical_kind
from dataskunk.explorer.sync.discovery import normalize_discovered


@pytest.mark.parametrize(('value', 'seconds'), [
    ('PT1H', 3600), ('PT10800S', 10800), ('PT21600S', 21600), ('P1D', 86400), ('PT900S', 900),
    ('P1W', 604800), ('hour', 3600), ('day', 86400), ('daily', 86400), ('3-hour', 10800),
    ('6-hour', 21600), ('7-day', 604800), ('15-minute', 900),
])
def test_temporal_formats(value, seconds):
    result = resolution(value)
    assert result['status'] == 'normalized' and result['unit'] == 's' and result['value'] == seconds


@pytest.mark.parametrize('value', ['P1M', 'P1Y', 'monthly', 'yearly', 'month', 'year', '3-month'])
def test_calendar_period_not_fabricated_as_fixed_seconds(value):
    assert resolution(value)['kind'] == 'calendar' and resolution(value)['status'] == 'unknown'


def test_irregular_sampling_is_unknown():
    assert resolution('irregular')['kind'] == 'irregular'


@pytest.mark.parametrize(('raw', 'expected'), [
    ([0, -89, 360, 89], [-180, -89, 180, 89]),
    ([170, -10, 190, 10], [170, -10, -170, 10]),
    ([200, -10, 350, 10], [-160, -10, -10, 10]),
    ([170, -10, -170, 10], [170, -10, -170, 10]),
    ([10, -10, 10, 10], None), ([360, -10, 0, 10], None),
    ([-10, -10, 350, 10], [-180, -10, 180, 10]),
    ([-20, -10, 300, 10], None), ([0, 3, 360, 3], None),
])
def test_bbox_conventions(raw, expected):
    assert normalize_bbox(raw) == expected


def test_era5_retains_source_bbox_and_adds_derived_global_claim():
    item = next(i for i in map(json.loads, Path('tests/fixtures/reference60_stac.jsonl').open()) if i['dataset_id'] == 'reanalysis-era5-single-levels')
    row = normalize_discovered(item['provider'], item['dataset_id'], item['source_url'], item['document'], inventory_path=Path('fixture'), inventory_hash='fixture', inventory_timestamp=None)
    boxes = row['spatial']['bounding_boxes']
    assert any(c['status'] == 'invalid' and c['value'] == [[0.0, -89.0, 360.0, 89.0]] for c in boxes)
    assert any(c['status'] == 'valid' and c['value'] == [-180.0, -89.0, 180.0, 89.0] and c['provenance']['origin'] == 'derived' for c in boxes)
    result = evaluate(Dataset.model_validate(row), Query(bbox=(20, 33, 25, 40)))
    assert result['match'] == 'possible'


def test_derived_geographic_unit_and_linear_distance_are_directional():
    x = Axis(name='longitude', axis='x', reference_system=4326, step=1)
    y = Axis(name='latitude', axis='y', reference_system=4326, step=1)
    assert axis_resolution(x)['unit_origin'] == 'derived'
    assert axis_resolution(Axis(name='longitude', axis='x', reference_system=3857, step=1))['status'] == 'unknown'
    assert axis_resolution(Axis(name='longitude', axis='x', standard_name='grid_longitude', reference_system=4326, step=1))['status'] == 'unknown'
    equator = angular_linear_range(x, (0, -1, 1, 1))
    high_lat = angular_linear_range(x, (0, 70, 1, 71))
    north = angular_linear_range(y, (0, 70, 1, 71))
    assert 110000 < equator[0] < 112000
    assert high_lat[1] < 40000 and north[0] > 110000


def test_query_angular_linear_estimate_is_only_a_possible_match():
    axis = Axis(name='longitude', axis='x', reference_system=4326, step=1)
    bounds = Claim(value=[0, 70, 10, 71], status=MetadataStatus.VALID)
    dataset = Dataset(identifier='polar', provider=Provider(identifier='cmems'), spatial=Spatial(bounding_boxes=[bounds], axes=[axis]))
    result = evaluate(dataset, Query(spatial_resolution=(30, 40, 'km')))
    assert result['criteria']['spatial_resolution'] == 'possible' and result['match'] == 'possible'
    assert evaluate(dataset, Query(spatial_resolution=(1000, 2000, 'km')))['match'] == 'unknown'


@pytest.mark.parametrize(('unit', 'metres'), [('meters_north', 1), ('meters_east', 1), ('metres', 1), ('meter', 1), ('100 km', 100000)])
def test_provider_spatial_units(unit, metres):
    result = resolution(1, unit)
    assert result['unit'] == 'm' and result['value'] == metres


def test_scaled_spatial_quantity_string():
    result = resolution('100 km')
    assert result['value'] == 100000 and result['unit'] == 'm' and result['original'] == '100 km'
    assert resolution(1, 123)['status'] == 'unknown'


def test_negative_elevation_alone_is_not_depth():
    axis = Axis(name='elevation', axis='z', unit='m', values=[-20, -10, 0])
    assert vertical_kind(axis)['kind'] == 'height'
    model = Dataset(identifier='x', provider=Provider(identifier='cmems'), vertical=[axis])
    assert evaluate(model, Query(vertical=('depth', 10, 10, 'm')))['match'] == 'unknown'


def test_vertical_sampled_levels_are_distinct_from_extent_overlap():
    axis = Axis(name='depth', axis='z', standard_name='depth', positive='down', unit='m', values=[0, 10, 20])
    model = Dataset(identifier='x', provider=Provider(identifier='cmems'), vertical=[axis])
    exact = evaluate(model, Query(vertical=('depth', 10, 10, 'm')))
    between = evaluate(model, Query(vertical=('depth', 15, 15, 'm')))
    assert exact['details']['vertical']['intersection'] == 'sampled_level'
    assert between['details']['vertical']['intersection'] == 'extent_overlap'
    assert between['details']['vertical']['interpolation'] == 'not established'
    assert between['details']['vertical']['nearest_published_levels'][0]['distance'] == 5
    axis.positive = 'up'
    assert vertical_kind(axis)['kind'] == 'unknown'


def test_ranking_preserves_unresolved_match_and_variable_binding():
    unknown = {'provider':'cmems', 'dataset_id':'a', 'match':'unknown', 'criteria':{'variable':'unknown','temporal_resolution':'unknown'}}
    relevant = {'provider':'cmems', 'dataset_id':'z', 'match':'unknown', 'criteria':{'variable':'confirmed','temporal_resolution':'unknown'}, 'evidence': {'variable': {'provenance':[{'source':'example'}]}}}
    assert sorted([unknown, relevant], key=rank_candidate)[0] is relevant
    assert relevant['match'] == 'unknown'


def test_conditional_request_rows_are_never_combined_or_treated_as_availability():
    from dataskunk.explorer.normalization.request_constraints import constraint_candidates
    rows = [
        {'variable': ['temperature'], 'product_type': ['reanalysis'], 'time': [f'{h:02d}:00' for h in range(24)], 'pressure_level': ['850']},
        {'variable': ['temperature'], 'product_type': ['ensemble_members'], 'time': [f'{h:02d}:00' for h in range(0, 24, 3)], 'pressure_level': ['500']},
        {'variable': ['wind'], 'product_type': ['reanalysis'], 'time': ['00:00', '06:00']},
        {'variable': 'temperature', 'product_type': ['reanalysis'], 'time': ['00:00', '12:00']},
    ]
    claim = Claim(value=rows, status=MetadataStatus.VALID)
    model = Dataset(identifier='era', provider=Provider(identifier='cds'), request_constraints=[claim])
    reanalysis = constraint_candidates(model, variable='temperature', product_type='reanalysis')
    ensemble = constraint_candidates(model, variable='temperature', product_type='ensemble_members')
    assert len(reanalysis) == len(ensemble) == 1
    assert reanalysis[0]['selectable_time_spacing_seconds'] == 3600
    assert ensemble[0]['selectable_time_spacing_seconds'] == 10800
    assert ensemble[0]['row']['pressure_level'] == ['500']
    assert 'availability' in reanalysis[0]['meaning']
    assert constraint_candidates(model, variable='wind', product_type='ensemble_members') == []
    assert constraint_candidates(model, variable='wind')[0]['selectable_time_spacing_seconds'] is None


def test_reinterpretation_is_loss_aware_and_idempotent():
    from dataskunk.explorer.normalization.phase2 import reinterpret
    original = Claim(value=[[0, -89, 360, 89]], status=MetadataStatus.INVALID)
    axis = Axis(name='longitude', axis='x', reference_system=4326, step=1)
    dataset = Dataset(identifier='era', provider=Provider(identifier='cds'), claims={'bounding_box': [original]}, spatial=Spatial(bounding_boxes=[original.model_copy(deep=True)], axes=[axis]))
    first = reinterpret(dataset)
    assert first['spatial_bbox_claims_added'] == 1 and first['derived_axis_units'] == 1
    assert dataset.spatial.bounding_boxes[0].value == [[0, -89, 360, 89]]
    snapshot = dataset.model_dump()
    second = reinterpret(dataset)
    assert not any(second.values()) and dataset.model_dump() == snapshot
