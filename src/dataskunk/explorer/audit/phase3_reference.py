"""Evaluate frozen provider-parameter identity evidence without redefining v1."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.discovery.query import Query, evaluate

FIXTURE = Path('tests/fixtures/phase3_parameter_reference.jsonl')
MANIFEST = Path('tests/fixtures/phase3_parameter_reference.manifest.json')
MULTIDIM = Path('tests/fixtures/phase3_multidim_reference.json')
CF_REFERENCE = Path('tests/fixtures/phase3_cf_reference.jsonl')
CF_MANIFEST = Path('tests/fixtures/phase3_cf_reference.manifest.json')


def run(path):
    manifest=json.loads(MANIFEST.read_bytes()); raw=FIXTURE.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=manifest['fixture_sha256']:raise ValueError('Reference checksum mismatch')
    cases=[json.loads(line) for line in raw.splitlines() if line]
    multidim_raw=MULTIDIM.read_bytes(); multidim=json.loads(multidim_raw)['cases']
    cf_raw=CF_REFERENCE.read_bytes(); cf_manifest=json.loads(CF_MANIFEST.read_bytes())
    if hashlib.sha256(cf_raw).hexdigest()!=cf_manifest['fixture_sha256']:raise ValueError('CF reference checksum mismatch')
    cf_cases=[json.loads(line) for line in cf_raw.splitlines() if line]
    cf_aliases=json.loads(Path('tests/fixtures/cf95_reference_subset.json').read_bytes())['aliases']
    wanted={(row['provider'],row['dataset_id']) for row in cases+multidim+cf_cases}; models={}
    checksum=hashlib.sha256()
    with path.open('rb') as source:
        for line in source:
            checksum.update(line)
            if not line.strip():continue
            row=json.loads(line)
            key=(row.get('provider',{}).get('identifier'),row.get('identifier'))
            if key in wanted:
                models[key]=Dataset.model_validate(row)
    results=[]; totals=Counter()
    for case in cases:
        dataset=models.get((case['provider'],case['dataset_id'])); result=evaluate(dataset,Query(variable=case['parameter_alias'])) if dataset else None
        state=result['match'] if result else 'input_missing' if dataset is None else 'excluded'; correct=bool(result and state=='confirmed' and any(v.get('variable')==case['request_variable'] and v.get('match')=='confirmed' for v in result.get('variable_matches',[])))
        totals['cases']+=1;totals[state]+=1
        if correct: totals['supported_confirmed']+=1
        elif state=='confirmed':totals['confirmed_wrong_variable']+=1
        if state=='excluded':totals['false_exclusion']+=1
        results.append({'dataset_id':case['dataset_id'],'alias':case['parameter_alias'],'request_variable':case['request_variable'],'param_id':case['param_id'],'match':state,'correct_variable':correct,'evidence':case['evidence']})
    multi_results=[]; multi_counts=Counter()
    for case in multidim:
        dataset=models.get((case['provider'],case['dataset_id'])); result=evaluate(dataset,Query(**case['query'])) if dataset else None
        state=result['match'] if result else 'input_missing' if dataset is None else 'excluded';multi_counts['cases']+=1;multi_counts[state]+=1
        if state=='possible': multi_counts['source_supported_possible']+=1
        elif state=='confirmed': multi_counts['unsupported_confirmation']+=1
        elif state=='excluded': multi_counts['false_exclusion']+=1
        multi_results.append({'dataset_id':case['dataset_id'],'query':case['query'],'match':state,'expected':case['expected'],'evidence':case['evidence']})
    cf_results=[]; cf_counts=Counter()
    for case in cf_cases:
        dataset=models.get((case['provider'],case['dataset_id'])); result=evaluate(dataset,Query(variable=case['cf_name']),cf_aliases) if dataset else None
        state=result['match'] if result else 'input_missing' if dataset is None else 'excluded'
        correct=bool(result and any(v.get('variable')==case['variable_id'] and v.get('match')=='confirmed' for v in result.get('variable_matches',[])))
        cf_counts['cases']+=1;cf_counts[state]+=1
        if correct:cf_counts['target_confirmed']+=1
        elif state=='confirmed':cf_counts['target_not_confirmed']+=1
        if state=='excluded':cf_counts['false_exclusion']+=1
        cf_results.append({'dataset_id':case['dataset_id'],'variable_id':case['variable_id'],'cf_name':case['cf_name'],'match':state,'target_confirmed':correct,'evidence':case['evidence']})
    return {'catalogue_sha256':checksum.hexdigest(),'reference_sha256':manifest['fixture_sha256'],'cases':dict(totals),
            'positive_identity_recall':totals['supported_confirmed']/len(cases) if cases else None,
            'multidimensional_reference_sha256':hashlib.sha256(multidim_raw).hexdigest(),'multidimensional_cases':dict(multi_counts),
            'multidimensional_possible_recall':multi_counts['source_supported_possible']/len(multidim) if multidim else None,
            'cf_reference_sha256':cf_manifest['fixture_sha256'],'cf_cases':dict(cf_counts),'cf_target_recall':cf_counts['target_confirmed']/len(cf_cases) if cf_cases else None,
            'limitation':'Positive parameter identities cover three ERA5 datasets; CF cases are source claims from selected Marine records; nine source-supported multidimensional cases span ERA5, CERRA, CAMS and Marine. These non-random cases do not establish population precision, broad recall, expert validation, or scientific-data availability.', 'results':results,'multidimensional_results':multi_results,'cf_results':cf_results}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('catalogue',type=Path);parser.add_argument('--output',type=Path,required=True);a=parser.parse_args()
    result=run(a.catalogue);a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in {'results','multidimensional_results','cf_results'}},indent=2))

if __name__=='__main__':main()
