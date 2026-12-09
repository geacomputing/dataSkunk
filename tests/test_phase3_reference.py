import hashlib
import json
from pathlib import Path

from dataskunk.core.models.metadata import Dataset, Provider, Variable
from dataskunk.explorer.discovery.projection import project
from dataskunk.explorer.discovery.query import Query, evaluate


def test_frozen_independent_parameter_reference_is_complete_and_checksummed():
    path = Path('tests/fixtures/phase3_parameter_reference.jsonl')
    manifest = json.loads(path.with_suffix('.manifest.json').read_text())
    raw = path.read_bytes(); rows = [json.loads(line) for line in raw.splitlines()]
    assert hashlib.sha256(raw).hexdigest() == manifest['fixture_sha256']
    assert len(rows) == manifest['records'] == 101
    assert len({(r['dataset_id'],r['request_variable'],r['parameter_alias']) for r in rows}) == 101
    assert len({r['dataset_id'] for r in rows}) == 3
    assert all(r['evidence']['source'].startswith('https://confluence.ecmwf.int/') and r['evidence']['form_sha256'] for r in rows)
    assert any(r['request_variable'] == 'sea_surface_temperature' and r['parameter_alias'] == 'sst' and r['param_id'] == 34 for r in rows)


def test_projection_retains_scoped_parameter_alias_evidence():
    alias={'value':'sst','relation':'parameter_identity','status':'valid','param_id':34,'provenance':{'source':'https://example.test/guide','checksum':'hash'}}
    model=Dataset(identifier='era',provider=Provider(identifier='cds'),variables=[Variable(identifier='sea_surface_temperature',extensions={'semantic_aliases':[alias], 'unrelated':'large'})])
    compact=Dataset.model_validate(project(model.model_dump(mode='json')))
    assert evaluate(compact,Query(variable='sst')) == evaluate(model,Query(variable='sst'))
    assert 'unrelated' not in compact.variables[0].extensions


def test_multidimensional_reference_is_source_backed_and_mixed_provider():
    fixture=json.loads(Path('tests/fixtures/phase3_multidim_reference.json').read_text())
    cases=fixture['cases']
    assert len(cases)==9 and {c['provider'] for c in cases}=={'cds','ads','cmems'}
    assert all(c['expected']=='possible' and c['evidence']['stac_sha256'] and c['evidence']['variable_sha256'] for c in cases)
    pressure=next(c for c in cases if c['dataset_id']=='reanalysis-era5-pressure-levels')
    assert pressure['query']['vertical']==['pressure',850,850,'hPa']
    assert len(pressure['evidence']['conditional_eccodes_sources'])==2
    hourly=next(c for c in cases if c['dataset_id']=='reanalysis-era5-single-levels')
    assert hourly['evidence']['supporting_constraint_rows']>0


def test_reference_evaluator_loads_all_providers_and_marks_missing_inputs(tmp_path, monkeypatch):
    import dataskunk.explorer.audit.phase3_reference as reference
    from dataskunk.core.models.metadata import Claim, MetadataStatus, Spatial
    parameter={'provider':'cds','dataset_id':'missing-cds','parameter_alias':'sst','request_variable':'sea_surface_temperature','param_id':34,'evidence':{}}
    fixture=tmp_path/'parameters.jsonl';fixture.write_text(json.dumps(parameter)+'\n')
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps({'fixture_sha256':hashlib.sha256(fixture.read_bytes()).hexdigest()}))
    multi=tmp_path/'multi.json';multi.write_text(json.dumps({'cases':[{'provider':'ads','dataset_id':'present-ads','query':{'variable':'ozone','bbox':[0,0,1,1]},'expected':'possible','evidence':{}}]}))
    model=Dataset(identifier='present-ads',provider=Provider(identifier='ads'),variables=[Variable(identifier='ozone')],spatial=Spatial(bounding_boxes=[Claim(value=[0,0,10,10],status=MetadataStatus.VALID)]))
    catalogue=tmp_path/'catalogue.jsonl';catalogue.write_text(model.model_dump_json()+'\n')
    monkeypatch.setattr(reference,'FIXTURE',fixture);monkeypatch.setattr(reference,'MANIFEST',manifest);monkeypatch.setattr(reference,'MULTIDIM',multi)
    result=reference.run(catalogue)
    assert result['cases']['input_missing']==1 and result['cases'].get('false_exclusion',0)==0
    assert result['multidimensional_cases']['source_supported_possible']==1


def test_frozen_cf_reference_preserves_source_and_vocabulary_hashes():
    path=Path('tests/fixtures/phase3_cf_reference.jsonl');manifest=json.loads(path.with_suffix('.manifest.json').read_text());raw=path.read_bytes()
    rows=[json.loads(line) for line in raw.splitlines()]
    assert hashlib.sha256(raw).hexdigest()==manifest['fixture_sha256']
    assert len(rows)==manifest['cases']==86 and manifest['datasets']==21
    assert all(r['provider']=='cmems' and r['evidence']['source_sha256'] and r['evidence']['cf_table_sha256']==manifest['cf_table_sha256'] for r in rows)
    assert not any('_anomaly' in r['variable_id'] or '_std' in r['variable_id'] for r in rows)
