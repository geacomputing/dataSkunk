"""Freeze provider CF-variable evidence using raw STAC and a pinned CF table.

This source-only builder does not import the normalizer or discovery engine.
Only explicit non-derivative variables with independently parseable compatible
units are included. Source declarations are not measurements of availability.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from cf_units import Unit, suppress_errors


def sha(raw):return hashlib.sha256(raw).hexdigest()


def main():
    source=Path('tests/fixtures/reference60_stac.jsonl');cfpath=Path('tests/fixtures/cf95_reference_subset.json');cf=json.loads(cfpath.read_bytes());cases=[]
    derivative=re.compile(r'(?:^|_)(?:anomaly|anom|error|uncertainty|std|stdev|stddev|variance|percentile\d*|quantile\d*|probability|trend|slope)(?:_|$)',re.I)
    for item in map(json.loads,source.read_text().splitlines()):
        if item['provider']!='cmems':continue
        document=item['document'];props=document.get('properties') or {}; variables=props.get('cube:variables') or document.get('cube:variables') or {}
        if not isinstance(variables,dict):continue
        for name, metadata in variables.items():
            if not isinstance(metadata,dict) or derivative.search(name):continue
            standard=metadata.get('standardName') or metadata.get('standard_name');unit=metadata.get('unit') or metadata.get('units')
            if not isinstance(standard,str) or not re.fullmatch(r'[a-z][a-z0-9_]*',standard) or not isinstance(unit,str) or not unit.strip():continue
            canonical=cf['valid_units'].get(standard)
            if not isinstance(canonical,str):continue
            try:
                with suppress_errors(): ok=Unit(unit).is_convertible(Unit(canonical))
            except (ValueError,TypeError,RuntimeError):ok=False
            if not ok:continue
            cases.append({'provider':item['provider'],'dataset_id':item['dataset_id'],'variable_id':name,'cf_name':standard,'unit':unit,'expected':'confirmed_source_cf_identity',
                          'evidence':{'source':item['source_url'],'source_sha256':item['source_sha256'],'fixture_sha256':item['fixture_sha256'],'cf_table_sha256':cf['source_sha256'],'cf_canonical_unit':canonical,'source_path':'cube:variables.'+name}})
    output=Path('tests/fixtures/phase3_cf_reference.jsonl');output.write_text(''.join(json.dumps(c,ensure_ascii=False,separators=(',',':'))+'\n' for c in cases))
    manifest={'method':'source-only explicit STAC CF name plus independent UDUNITS compatibility; no normalization or query imports','scope':'selected Marine source claims, not expert validation or actual availability','cases':len(cases),'datasets':len({c['dataset_id'] for c in cases}),'fixture_sha256':sha(output.read_bytes()),'source_fixture_sha256':sha(source.read_bytes()),'cf_subset_sha256':sha(cfpath.read_bytes()),'cf_table_sha256':cf['source_sha256']}
    output.with_suffix('.manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps(manifest,indent=2))

if __name__=='__main__':main()
