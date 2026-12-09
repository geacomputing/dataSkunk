"""Freeze independently extracted source-table/form identity cases.

This generator imports no DataSkunk normalization, enrichment or query code.
Cases establish documented parameter identity, not scientific-data availability.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path


class SourceTables(HTMLParser):
    def __init__(self): super().__init__(); self.depth=0; self.tables=[]; self.rows=[]; self.row=[]; self.text=None
    def handle_starttag(self,tag,attrs):
        if tag=='table':
            self.depth+=1
            if self.depth==1: self.rows=[]
        elif self.depth==1 and tag=='tr': self.row=[]
        elif self.depth==1 and tag in {'td','th'}: self.text=[]
    def handle_data(self,data):
        if self.text is not None: self.text.append(data)
    def handle_endtag(self,tag):
        if self.depth==1 and tag in {'td','th'} and self.text is not None:
            self.row.append(' '.join(''.join(self.text).split()));self.text=None
        elif self.depth==1 and tag=='tr': self.rows.append(self.row);self.row=[]
        elif tag=='table' and self.depth:
            self.depth-=1
            if self.depth==0:self.tables.append(self.rows)


def sha(raw): return hashlib.sha256(raw).hexdigest()


def main():
    inventory_path=Path('reports/catalogue/current_inventory.json'); data=json.loads(inventory_path.read_bytes());
    config_path=Path('config/phase3_documentation_sources.json'); config=json.loads(config_path.read_bytes())
    source_url='https://confluence.ecmwf.int/spaces/CKB/pages/76414402'
    entry=json.loads((Path('.cache/phase3/provider_docs')/(sha(source_url.encode())+'.json')).read_bytes()); raw=bytes.fromhex(entry['body_hex'])
    if entry['sha256']!=sha(raw): raise ValueError('invalid document checksum')
    parser=SourceTables(); parser.feed(raw.decode()); cases=[]; inputs={source_url:sha(raw)}
    cds={i['identifier']:i for i in data['providers']['cds']['current']}
    for spec in config['sources']:
        if spec.get('parser')!='ecmwf_parameter_table':continue
        if spec['sha256'] != sha(raw): raise ValueError('documentation changed')
        for dataset_id in spec['dataset_identifiers']:
            item=cds[dataset_id]; source=Path('.cache/stac')/(sha(item['source_url'].encode())+'.json'); doc=json.loads(source.read_bytes())
            form_url=next(l['href'] for l in doc['links'] if l['rel']=='form'); form_raw=(Path('.cache/stac')/(sha(form_url.encode())+'.json')).read_bytes(); form=json.loads(form_raw);inputs[form_url]=sha(form_raw)
            options=set()
            for widget in form:
                if not isinstance(widget,dict) or widget.get('name') not in {'variable','variables'}:continue
                details=widget.get('details') or {}; groups=[details]+[g for g in details.get('groups',[]) if isinstance(g,dict)]
                for g in groups:
                    if isinstance(g.get('values'),list):options.update(x for x in g['values'] if isinstance(x,str))
            by_name={}
            for table_no in spec['table_indices']:
                table=parser.tables[table_no]; header=[v.lower().strip() for v in table[0]]
                for row_no,row in enumerate(table[1:],1):
                    if len(row)!=len(header):continue
                    data_row=dict(zip(header,row)); name=data_row.get('variable name in cds'); alias=data_row.get('shortname');param=data_row.get('paramid')
                    if name in options and alias and param and param.isdigit():by_name.setdefault(name,[]).append((alias,int(param),table_no,row_no,data_row.get('name'),data_row.get('units')))
            for name, rows in sorted(by_name.items()):
                if len({(a,p) for a,p,*_ in rows})!=1:continue
                alias,param,table_no,row_no,label,unit=rows[0]
                cases.append({'provider':'cds','dataset_id':dataset_id,'request_variable':name,'parameter_alias':alias,'param_id':param,
                              'expected':'confirmed_parameter_identity','evidence':{'source':source_url,'sha256':sha(raw),'table':table_no,'row':row_no,'label':label,'unit':unit,'form_source':form_url,'form_sha256':sha(form_raw)}})
    output=Path('tests/fixtures/phase3_parameter_reference.jsonl');output.write_text(''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n' for x in cases))
    summary={'method':'independent source table and request-form join; no discovery or normalization imports','scope':'positive exact ECMWF parameter identities, not evidence of availability or multidimensional precision', 'records':len(cases), 'datasets':dict(Counter(x['dataset_id'] for x in cases)), 'source_sha256':inputs,'fixture_sha256':sha(output.read_bytes()),'config_sha256':sha(config_path.read_bytes())}
    output.with_suffix('.manifest.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary,indent=2))

if __name__=='__main__':main()
