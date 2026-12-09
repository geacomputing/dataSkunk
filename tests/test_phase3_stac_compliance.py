from dataskunk.explorer.audit.stac_compliance import CUBE, audit, validate_one


def test_invalid_and_missing_schemas_are_distinguished():
    url = 'https://example.test/schema.json'
    schemas = {url: {'$schema':'http://json-schema.org/draft-07/schema#', '$id': url, 'type':'object', 'required':['id']}}
    assert validate_one({'id':'x'}, schemas, url)['status'] == 'valid'
    invalid = validate_one({}, schemas, url)
    assert invalid['status'] == 'invalid' and invalid['errors'][0]['rule'] == 'required'
    assert validate_one({}, {}, url)['status'] == 'undetermined'


def test_missing_cube_declaration_and_unsupported_schema_stay_separate():
    doc = {'type':'Feature', 'stac_version':'0.0.0', 'properties': {'cube:dimensions':{}}}
    result = audit(doc,{})
    assert result['core']['status'] == 'undetermined'
    assert result['datacube_fields_present'] and not result['datacube_declared']
    doc['stac_extensions'] = [CUBE]
    result = audit(doc,{})
    assert result['extensions'][CUBE]['status'] == 'undetermined' and result['datacube_declared']
