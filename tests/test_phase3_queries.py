import pytest
from dataskunk.core.models.metadata import Dataset, Provider
from dataskunk.explorer.discovery.query import Query, evaluate


@pytest.mark.parametrize('vertical', [
    ('pressure', 500, 1000, 'm'), ('depth', 0, 10, 'hPa'),
    ('mystery', 0, 10, 'm'), ('pressure', float('nan'), 1000, 'hPa'),
    ('pressure', 1000, 500, 'hPa'), ('depth', True, 10, 'm'),
])
def test_invalid_vertical_query_is_rejected_without_catalogue_data(vertical):
    with pytest.raises(ValueError):
        Query(vertical=vertical)


@pytest.mark.parametrize('vertical', [('pressure',850,850,'hPa'), ('depth',0,20,'m'), ('height',2,2,'m'), ('model_level',1,137,'1')])
def test_valid_vertical_query_remains_unknown_without_evidence(vertical):
    result = evaluate(Dataset(identifier='x',provider=Provider(identifier='cds')), Query(vertical=vertical))
    assert result['match'] == 'unknown'
