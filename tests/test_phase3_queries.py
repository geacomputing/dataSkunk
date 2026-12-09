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


def test_source_observations_do_not_imply_product_is_in_situ():
    from dataskunk.explorer.normalization.classification import classify
    from dataskunk.explorer.normalization.scientific_sources import correct_source_classifications
    doc = {'properties': {'source': 'Altimetry, gravimetry and in-situ data'}}
    labels = classify(doc)
    assert any(item['label'] == 'in_situ_source' for item in labels)
    assert not any(item['label'] == 'in_situ_measurement' for item in labels)
    old = {'label': 'in_situ_measurement', 'certainty': 'possible', 'source_path': 'properties.source', 'evidence': doc['properties']['source']}
    dataset = Dataset(identifier='mdt', provider=Provider(identifier='cmems'), classifications=[old])
    assert correct_source_classifications(dataset) == 1
    assert dataset.classifications[0]['status'] == 'superseded'
    assert evaluate(dataset, Query(classification='in_situ_measurement'))['match'] == 'unknown'
    assert correct_source_classifications(dataset) == 0


def test_explicit_in_situ_observation_type_is_not_discarded():
    from dataskunk.explorer.normalization.classification import classify
    labels = classify({'properties': {'observation_type': 'in-situ'}})
    assert any(item['label'] == 'in_situ_measurement' and item['certainty'] == 'confirmed' for item in labels)


def test_product_table_enrichment_preserves_units_scope_and_height_disagreement():
    from dataskunk.core.models.metadata import Variable
    from dataskunk.explorer.enrichment.ecmwf_documentation import apply
    html = b'<table><tr><th>Name</th><th>Units</th><th>Variable name</th><th>Notes</th></tr><tr><td>Sea surface temperature</td><td>K</td><td>sea_surface_temperature</td><td>available eg hourly; content updated daily</td></tr><tr><td>10 metre U wind</td><td>m s-1</td><td>100m_u_component_of_wind</td><td></td></tr></table>'
    dataset = Dataset(identifier='example', provider=Provider(identifier='cds'), variables=[Variable(identifier='sea_surface_temperature'), Variable(identifier='100m_u_component_of_wind')])
    counts = apply(dataset, html, 'https://example.test/guide', 'abc', '2026-01-01T00:00:00Z')
    assert counts['units_added'] == 1 and counts['conflicting_height_rows'] == 1
    sst, wind = dataset.variables
    assert sst.units[0].value == 'K' and sst.units[0].provenance.scope == 'variable:sea_surface_temperature'
    assert sst.temporal.resolutions[0].semantic_validation['conditional_nominal'] is True
    assert not wind.units and not wind.descriptions
    result = evaluate(dataset, Query(variable='sea_surface_temperature', temporal_resolution=(1, 1, 'h')))
    assert result['match'] == 'possible'
    assert evaluate(dataset, Query(variable='sea_surface_temperature', temporal_resolution=(3, 3, 'h')))['match'] == 'unknown'
    assert apply(dataset, html, 'https://example.test/guide', 'abc', '2026-01-01T00:00:00Z')['units_added'] == 0


def test_form_labels_are_scoped_labels_not_scientific_descriptions():
    from dataskunk.core.models.metadata import Variable
    from dataskunk.explorer.enrichment.ecmwf_forms import apply
    dataset = Dataset(identifier='x',provider=Provider(identifier='cds'),variables=[Variable(identifier='2m_temperature')])
    form = [{'name':'variable','details':{'groups':[{'values':['2m_temperature','other'], 'labels':{'2m_temperature':'2m temperature','other':'Other'}}]}}]
    result = apply(dataset, form, 'https://example.test/form', 'hash')
    assert result['label_claims_added'] == result['unmatched_request_options'] == 1
    variable = dataset.variables[0]
    assert variable.extensions['provider_labels'][0]['provenance']['scope'] == 'variable:2m_temperature'
    assert not variable.descriptions and not variable.units and not variable.standard_names
    assert apply(dataset, form, 'https://example.test/form', 'hash')['label_claims_added'] == 0


def test_qualified_derivative_is_not_confirmed_as_unqualified_cf_quantity():
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Variable
    cf = Claim(value='sea_surface_temperature', status=MetadataStatus.VALID, semantic_validation={'status':'valid'})
    dataset = Dataset(identifier='x',provider=Provider(identifier='cmems'),variables=[Variable(identifier='sst_anomaly',standard_names=[cf])])
    result = evaluate(dataset, Query(variable='sea_surface_temperature'))
    assert result['match'] == 'unknown'
    assert result['evidence']['variable']['basis'] == 'statistical_qualifier_unresolved'
    assert evaluate(dataset, Query(variable='sst_anomaly'))['match'] == 'confirmed'


def test_exact_ecmwf_parameter_alias_is_dataset_scoped_and_provenanced():
    from dataskunk.core.models.metadata import Variable
    from dataskunk.explorer.enrichment.ecmwf_documentation import apply_parameters
    class Cache:
        sources = {'https://codes.ecmwf.int/parameter-database/api/v1/param/34/': {'sha256':'parameterhash', 'retrieved_at':'2026-01-01T00:00:00Z'}}
        def json(self, url, fetch=False): return {'id':34,'shortname':'sst','published':True,'retired':False,'description':'Sea surface temperature.'}
    raw = b'<table><tr><th>name</th><th>units</th><th>Variable name in CDS</th><th>shortName</th><th>paramId</th></tr><tr><td>Sea surface temperature</td><td>K</td><td>sea_surface_temperature</td><td>sst</td><td>34</td></tr></table>'
    dataset = Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='sea_surface_temperature')])
    counts = apply_parameters(dataset, raw, 'https://example.test/guide', 'documenthash', '2026-01-01T00:00:00Z', [0], Cache())
    assert counts['parameter_aliases_added'] == counts['parameter_units_added'] == counts['parameter_descriptions_added'] == 1
    result = evaluate(dataset, Query(variable='sst'))
    assert result['match'] == 'confirmed' and result['evidence']['variable']['basis'] == 'provider_parameter_alias'
    assert result['evidence']['variable']['provenance'][0]['checksum'] == 'documenthash'
    assert evaluate(dataset, Query(variable='t2m'))['match'] == 'unknown'
    assert apply_parameters(dataset, raw, 'https://example.test/guide', 'documenthash', '2026-01-01T00:00:00Z', [0], Cache())['parameter_aliases_added'] == 0


def test_scientifically_distinct_temperature_and_salinity_names_are_not_synonyms():
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Variable
    cf = Claim(value='sea_water_potential_temperature', status=MetadataStatus.VALID, semantic_validation={'status':'valid'})
    ds = Dataset(identifier='x',provider=Provider(identifier='cmems'),variables=[Variable(identifier='thetao',standard_names=[cf])])
    assert evaluate(ds,Query(variable='sea_water_temperature'))['match'] == 'unknown'
    assert evaluate(ds,Query(variable='sea_water_potential_temperature'))['match'] == 'confirmed'
    assert evaluate(ds,Query(variable='sea_water_salinity'))['match'] == 'unknown'
