from dataskunk.core.models.metadata import Claim, MetadataStatus, Provenance, Variable
from dataskunk.explorer.audit.scientific_completeness import indicators, informative


def test_scientific_completeness_excludes_labels_placeholders_and_unrecognized_cf():
    v = Variable(identifier='x', descriptions=[Claim(value='Temperature', status=MetadataStatus.VALID, provenance=Provenance(path='cube.variables.x.name'))],
        standard_names=[Claim(value='not_a_cf_name', status=MetadataStatus.VALID, semantic_validation={'status':'not_found'})],
        units=[Claim(value='',status=MetadataStatus.INVALID),Claim(value='K',status=MetadataStatus.VALID)])
    result=indicators(v)
    assert result['description_claim_present'] and result['provider_label_present']
    assert not result['scientific_description_present'] and not result['cf_recognized']
    assert result['unit_parseable'] and not result['unit_cf_compatible']
    assert not informative('unknown') and not informative({}) and not informative(['n/a',''])


def test_cell_methods_are_not_silently_counted_as_unit_cf_compatible():
    v=Variable(identifier='x',standard_names=[Claim(value='air_temperature',status=MetadataStatus.VALID,semantic_validation={'status':'valid','canonical_units':'K'})],
        units=[Claim(value='K',status=MetadataStatus.VALID)],extensions={'cell_methods':'time: sum'})
    assert indicators(v)['unit_parseable'] and not indicators(v)['unit_cf_compatible']


def test_units_and_spdx_identifiers_are_compared_without_fabricated_conflicts():
    from dataskunk.explorer.normalization.quality import reconcile
    unit={'field':'variable_units','details':{'original':'m/s','candidate':'m s-1'}}
    license_match={'field':'license','details':{'original':'CC-BY-4.0','candidate':'https://spdx.org/licenses/CC-BY-4.0.html'}}
    external={'field':'license','details':{'original':'CC-BY-4.0','candidate':'https://example.test/CC-BY-4.0'}}
    assert reconcile(unit,{})['status']=='dimensionally_equivalent'
    assert reconcile(license_match,{})['status']=='equivalent'
    assert reconcile(external,{})['status']=='unknown'
