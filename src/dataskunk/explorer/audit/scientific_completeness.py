"""Compare variable-level presence and scientific validation on fixed cohorts."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.enrichment.base import now
from dataskunk.explorer.normalization.science import unit_equivalence

PLACEHOLDERS = {'unknown','none','null','n/a','na','not available','not specified','unspecified','-','?'}


def informative(value):
    if isinstance(value,str):return bool(value.strip()) and value.strip().casefold() not in PLACEHOLDERS
    if isinstance(value,dict):return any(informative(x) for x in value.values())
    if isinstance(value,list):return any(informative(x) for x in value)
    return False


@lru_cache(maxsize=16384)
def compatible(unit, canonical, modifier=None, cell_methods=None):
    return unit_equivalence(unit,canonical,modifier=modifier,cell_methods=cell_methods)['status']


def indicators(variable):
    names=[c for c in variable.standard_names if informative(c.value)]
    recognized=[c for c in names if c.status.value=='valid' and c.semantic_validation.get('status')=='valid' and not c.conflict]
    conditional_cf=[c for c in names if c.status.value=='unknown' and c.semantic_validation.get('status')=='valid' and c.semantic_validation.get('conditional_encoding') and not c.conflict]
    units=[c for c in variable.units if isinstance(c.value,str) and informative(c.value)]
    parseable=[c for c in units if c.status.value=='valid' and compatible(c.value,c.value)=='equivalent' and not c.conflict]
    descriptions=[c for c in variable.descriptions if c.status.value=='valid' and informative(c.value) and not c.conflict]
    scientific=[c for c in descriptions if (c.provenance.path or '').lower().endswith(('description','long_description'))]
    labels=[c for c in descriptions if (c.provenance.path or '').lower().endswith(('.name','long_name'))]
    canonical={(c.semantic_validation.get('canonical_units'),c.semantic_validation.get('modifier')) for c in recognized if isinstance(c.semantic_validation.get('canonical_units'),str) and c.semantic_validation.get('canonical_units')}
    cell_methods=variable.extensions.get('cell_methods')
    if cell_methods is not None and not isinstance(cell_methods,str): cell_methods = str(cell_methods)
    evidence=list(variable.identifier_provenance)+[c.provenance for c in variable.standard_names+variable.units+variable.descriptions]
    return {'cf_present':bool(names),'cf_recognized':bool(recognized),'cf_conditional_candidate':bool(conditional_cf),'unit_present':bool(units),'unit_parseable':bool(parseable),
            'unit_cf_compatible':any(compatible(c.value,target,modifier,cell_methods)=='equivalent' for c in parseable for target,modifier in canonical),
            'description_claim_present':bool(descriptions),'scientific_description_present':bool(scientific),
            'provider_label_present':bool(labels) or any(isinstance(c,dict) and informative(c.get('value')) for c in variable.extensions.get('provider_labels',[])),
            'source_provenance':any(p.source for p in evidence),'checksum_provenance':any(p.checksum for p in evidence),
            'timestamp_provenance':any(p.retrieved_at for p in evidence),'variable_scope_provenance':any(p.scope=='variable:'+variable.identifier for p in evidence)}


def collect(path):
    result={};checksum=hashlib.sha256(); datasets=set()
    with path.open('rb') as handle:
        for line in handle:
            checksum.update(line)
            if not line.strip():continue
            row=Dataset.model_validate_json(line); p=row.provider.identifier; datasets.add((p,row.identifier))
            for variable in row.variables:
                key=(p,row.identifier,variable.identifier)
                if key in result:raise ValueError('Duplicate variable identifier within dataset')
                result[key]=indicators(variable)
    return result,checksum.hexdigest(),datasets


def aggregate(records,keys):
    result=defaultdict(Counter)
    for key in keys:
        group=result[key[0]];group['variable_records']+=1
        for field,present in records[key].items():group[field]+=bool(present)
    return {p:dict(v) for p,v in result.items()}


def run(before,after,output):
    b,bhash,bdatasets=collect(before);a,ahash,adatasets=collect(after);common=set(b)&set(a)
    result={'version':'phase3-science-1','executed_at_utc':now(),'before_sha256':bhash,'after_sha256':ahash,
            'cohort':{'before_variables':len(b),'after_variables':len(a),'common_variables':len(common),'added_variables':len(set(a)-set(b)), 'removed_variables':len(set(b)-set(a)), 'before_datasets':len(bdatasets),'after_datasets':len(adatasets)},
            'before':aggregate(b,common),'after':aggregate(a,common),
            'definitions':{'cf_recognized':'nonempty, nonconflicting valid claim with recognized CF vocabulary status', 'unit_parseable':'nonempty nonconflicting valid unit parseable by UDUNITS',
                           'cf_conditional_candidate':'recognized CF name joined through conditional ecCodes rules; actual encoding not verified',
                           'unit_cf_compatible':'at least one parseable unit dimensionally convertible to a recognized CF canonical unit; unresolved modifiers and cell_methods remain unknown',
                           'description_claim_present':'nonempty valid description claim, which may contain a name or label', 'scientific_description_present':'nonempty valid source description field; names, long names and placeholders are excluded', 'provider_label_present':'nonempty source name, long name, request or product-table label; not counted as scientific description',
                           'cohort':'intersection of provider/dataset/variable identifiers in the two snapshots; counts are variables, not claims', 'availability':'not evaluated'}}
    output.mkdir(parents=True,exist_ok=True);(output/'scientific_completeness.json').write_text(json.dumps(result,indent=2)+'\n')
    fields=list(next(iter(result['before'].values())).keys())
    with (output/'scientific_completeness.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['provider','snapshot']+fields);writer.writeheader()
        for snapshot in ('before','after'):
            for provider,metrics in result[snapshot].items():writer.writerow({'provider':provider,'snapshot':snapshot,**metrics})
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('before',type=Path);parser.add_argument('after',type=Path);parser.add_argument('--output',type=Path,default=Path('reports/phase3'));a=parser.parse_args()
    print(json.dumps(run(a.before,a.after,a.output),indent=2))

if __name__=='__main__':main()
