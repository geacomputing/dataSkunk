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
    dataset.variables[0].identifier='sea_surface_temperature_stddev'
    assert evaluate(dataset, Query(variable='sea_surface_temperature'))['match']=='unknown'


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


def test_nominal_sampling_requires_document_and_same_variable_product_constraint():
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Variable
    from dataskunk.explorer.enrichment.ecmwf_documentation import apply_conditional_nominal
    v=Variable(identifier='sea_surface_temperature')
    rows=[{'variable':['sea_surface_temperature'],'product_type':['reanalysis'],'time':[f'{h:02d}:00' for h in range(24)]},
          {'variable':['sea_surface_temperature'],'product_type':['ensemble_members'],'time':[f'{h:02d}:00' for h in range(0,24,3)]}]
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[v],request_constraints=[Claim(value=rows,status=MetadataStatus.VALID)])
    spec={'variable':'sea_surface_temperature','product_type':'reanalysis','duration':'PT1H','content_update':'daily','note_pattern':r'Sea surface temperature.{0,100}?updated once daily'}
    raw=b'<p>Sea surface temperature is available hourly but updated once daily.</p>'
    assert apply_conditional_nominal(ds,raw,'https://example.test/guide','hash','2026-01-01T00:00:00Z',spec)['conditional_nominal_resolution_added']==1
    r=evaluate(ds,Query(variable='sea_surface_temperature',temporal_resolution=(1,1,'h')))
    assert r['match']=='possible' and r['evidence']['temporal_resolution']['conditional_claims'][0]['product_type']=='reanalysis'
    assert evaluate(ds,Query(variable='sea_surface_temperature',temporal_resolution=(3,3,'h')))['match']=='unknown'
    empty=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='sea_surface_temperature')])
    assert apply_conditional_nominal(empty,raw,'https://example.test/guide','hash',None,spec)['nominal_constraint_rows_not_found']==1


def test_eccodes_cf_rule_join_is_explicitly_conditional():
    from dataskunk.core.models.metadata import Variable
    from dataskunk.explorer.enrichment.eccodes_semantics import conditional_cf_candidates, apply
    param=b"'130' = { table2Version = 128 ; indicatorOfParameter = 130 ; }"
    cf=b"'air_temperature' = { table2Version = 128 ; indicatorOfParameter = 130 ; }"
    candidates=conditional_cf_candidates(param,cf)
    alias={'value':'t','relation':'parameter_identity','status':'valid','param_id':130,'provenance':{'source':'https://example.test/guide','checksum':'abc'}}
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='temperature',extensions={'semantic_aliases':[alias]})])
    counts=apply(ds,candidates,{'air_temperature':'K'},cf_source='https://example.test/cf',cf_checksum='cfhash',param_source='https://example.test/params',param_checksum='paramhash')
    assert counts['conditional_cf_candidates']==1
    result=evaluate(ds,Query(variable='air_temperature'))
    assert result['match']=='possible' and result['evidence']['variable']['basis']=='conditional_eccodes_cf_name'
    assert result['evidence']['variable']['conditions'][0]['conditional_encoding'][0]['table2Version']=='128'
    assert not ds.variables[0].standard_names[0].status.value=='valid'


def test_conditional_pressure_options_never_claim_data_levels_or_exclude():
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Variable
    from dataskunk.explorer.enrichment.ecmwf_documentation import apply_pressure_options
    rows=[{'variable':['temperature'],'product_type':['reanalysis'],'pressure_level':['500','850']},
          {'variable':['wind'],'product_type':['ensemble_members'],'pressure_level':['1000']}]
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='temperature')],request_constraints=[Claim(value=rows,status=MetadataStatus.VALID)])
    raw=b'<p>Pressure levels (hPa): 1000/850/500</p>'
    assert apply_pressure_options(ds,raw,'https://example.test/guide','hash',None)['conditional_pressure_axes_added']==1
    hit=evaluate(ds,Query(variable='temperature',vertical=('pressure',850,850,'hPa')))
    assert hit['match']=='possible' and hit['evidence']['vertical']['intersection']=='request_option'
    assert hit['evidence']['vertical']['conditional_axes'][0]['constraint_rows']
    absent=evaluate(ds,Query(variable='temperature',vertical=('pressure',700,700,'hPa')))
    assert absent['match']=='unknown'


def test_generic_air_temperature_requires_evidence_for_height_qualified_identifier():
    from dataskunk.core.models.metadata import Axis, Claim, MetadataStatus, Variable
    cf=Claim(value='air_temperature',status=MetadataStatus.VALID,semantic_validation={'status':'valid'})
    v=Variable(identifier='2m_temperature',standard_names=[cf])
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[v])
    assert evaluate(ds,Query(variable='air_temperature'))['match']=='unknown'
    assert evaluate(ds,Query(variable='2m_temperature'))['match']=='confirmed'
    v.vertical.append(Axis(name='height',axis='z',standard_name='height',positive='up',unit='m',values=[2]))
    assert evaluate(ds,Query(variable='air_temperature'))['match']=='confirmed'


def test_polar_rounding_tolerance_never_repairs_large_latitude_errors():
    from dataskunk.explorer.normalization.geography import normalize_bbox
    assert normalize_bbox([-180,66,179.91,90.00000000000091]) == [-180,66,179.91,90]
    assert normalize_bbox([-180,66,179.91,90.001]) is None
    assert normalize_bbox([0,0,0,0]) is None


def test_form_extraction_never_persists_synthetic_credentials():
    from dataskunk.core.models.metadata import Variable
    from dataskunk.explorer.enrichment.ecmwf_forms import apply
    secret='SYNTHETIC_credential_912887'
    dataset=Dataset(identifier='x',provider=Provider(identifier='cds'),variables=[Variable(identifier='v')])
    form=[{'name':'variable','details':{'values':['v'],'labels':{'v':'label '+secret}}}]
    result=apply(dataset,form,'https://example.test/form','hash',secrets=(secret,))
    assert result['redacted_labels_skipped']==1 and secret not in dataset.model_dump_json()


def test_model_source_is_distinct_from_explicit_product_type():
    from dataskunk.explorer.normalization.classification import classify
    from dataskunk.explorer.normalization.scientific_sources import correct_source_classifications
    labels=classify({'properties':{'source':'Ocean model with assimilated observations','product_type':'reanalysis'}})
    assert any(x['label']=='numerical_model_source' and x['certainty']=='possible' for x in labels)
    assert any(x['label']=='reanalysis' and x['certainty']=='confirmed' for x in labels)
    assert not any(x['label']=='numerical_model' for x in labels)
    old={'label':'numerical_model','certainty':'possible','source_path':'properties.source','evidence':'ocean model'}
    ds=Dataset(identifier='mixed',provider=Provider(identifier='cmems'),classifications=[old])
    assert correct_source_classifications(ds)==1 and ds.classifications[0]['status']=='superseded'
    assert evaluate(ds,Query(classification='numerical_model'))['match']=='unknown'


def test_conditional_nominal_rows_do_not_spill_across_unrelated_years():
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Variable, Temporal
    claim=Claim(value='PT1H',status=MetadataStatus.VALID,semantic_validation={'conditional_nominal':True,'constraint_rows':[{'selection':{'year':['2020'],'month':['01'],'day':['01'],'time':['00:00']}}]})
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='sst',temporal=Temporal(resolutions=[claim]))])
    # Dataset temporal coverage is absent, so the overall answer stays unknown;
    # the criterion nevertheless distinguishes a supported request year.
    a=evaluate(ds,Query(variable='sst',temporal=('2020-01-01','2020-01-01T23:59:59Z'),temporal_resolution=(1,1,'h')))
    b=evaluate(ds,Query(variable='sst',temporal=('2021-01-01','2021-01-01T23:59:59Z'),temporal_resolution=(1,1,'h')))
    assert a['criteria']['temporal_resolution']=='possible'
    assert b['criteria']['temporal_resolution']=='unknown'


def test_conditional_pressure_levels_do_not_cross_unrelated_request_years():
    from dataskunk.core.models.metadata import Axis, Variable
    axis=Axis(name='pressure',axis='z',standard_name='air_pressure',unit='hPa',values=[850],extensions={'request_option_only':True,'constraint_rows':[{'selection':{'year':['2020'],'month':['01'],'day':['01'],'time':['00:00']}}]})
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='t',vertical=[axis])])
    q=Query(variable='t',temporal=('2021-01-01','2021-01-01T23:59:59Z'),vertical=('pressure',850,850,'hPa'))
    assert evaluate(ds,q)['criteria']['vertical']=='unknown'


def test_conditional_nominal_without_date_selection_remains_unknown():
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Variable, Temporal
    c=Claim(value='PT1H',status=MetadataStatus.VALID,semantic_validation={'conditional_nominal':True,'constraint_rows':[{'selection':{'time':['00:00']}}]})
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='sst',temporal=Temporal(resolutions=[c]))])
    result=evaluate(ds,Query(variable='sst',temporal=('2020-01-01','2020-12-31'),temporal_resolution=(1,1,'h')))
    assert result['criteria']['temporal_resolution']=='unknown'


def test_conditional_level_and_frequency_must_share_a_request_row():
    from dataskunk.core.models.metadata import Axis, Claim, MetadataStatus, Temporal, Variable
    source={'source':'https://example.test/constraints','checksum':'hash'}
    one={'row_index':1,'provenance':source};two={'row_index':2,'provenance':source}
    cadence=Claim(value='PT1H',status=MetadataStatus.VALID,semantic_validation={'conditional_nominal':True,'constraint_rows':[one]})
    axis=Axis(name='pressure',axis='z',standard_name='air_pressure',unit='hPa',values=[850],extensions={'request_option_only':True,'constraint_rows':[two]})
    ds=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='t',temporal=Temporal(resolutions=[cadence]),vertical=[axis])])
    query=Query(variable='t',temporal_resolution=(1,1,'h'),vertical=('pressure',850,850,'hPa'))
    result=evaluate(ds,query)
    assert result['match']=='unknown' and result['criteria']['vertical']=='unknown'
    axis.extensions['constraint_rows']=[one]
    assert evaluate(ds,query)['match']=='possible'


def test_conflicting_temporal_extents_allow_only_unanimous_possible_overlap():
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Temporal
    claims=[Claim(value=['2015-01-01T00:00:00Z','2026-12-08T00:00:00Z'],status=MetadataStatus.VALID,conflict=True),
            Claim(value=['2015-01-01T00:00:00Z','2026-12-09T00:00:00Z'],status=MetadataStatus.VALID,conflict=True)]
    ds=Dataset(identifier='cams',provider=Provider(identifier='ads'),temporal=Temporal(extents=claims))
    common=evaluate(ds,Query(temporal=('2020-06-01','2020-06-02')))
    assert common['match']=='possible' and 'disagreement retained' in common['details']['temporal']['conflict_policy']
    assert evaluate(ds,Query(temporal=('2026-12-08T12:00:00Z','2026-12-08T13:00:00Z')))['match']=='unknown'
    assert evaluate(ds,Query(temporal=('2030-01-01','2030-01-02')))['match']=='unknown'
    claims[0].value=['2015-01-01','2026-12-08']
    assert evaluate(ds,Query(temporal=('2020-06-01','2020-06-02')))['match']=='unknown'
