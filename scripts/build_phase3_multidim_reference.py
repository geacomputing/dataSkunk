"""Freeze manually specified, source-supported multidimensional cases.

Reads only provider STAC and request forms; does not import the query engine.
Possible means source envelopes intersect, not verified data availability.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path


def sha(raw):return hashlib.sha256(raw).hexdigest()


class PlainText(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]
    def handle_data(self,data): self.parts.append(data)


CASES = [
 ('ads','cams-europe-air-quality-forecasts',{'variable':'nitrogen_dioxide','bbox':[20,33,25,40],'temporal':['2024-06-01','2024-06-02']},'nitrogen_dioxide'),
 ('ads','cams-global-atmospheric-composition-forecasts',{'variable':'2m_temperature','bbox':[20,33,25,40],'temporal':['2020-06-01','2020-06-02']},'2m_temperature'),
 ('cds','reanalysis-cerra-pressure-levels',{'variable':'temperature','bbox':[20,33,25,40],'temporal':['2020-06-01','2020-06-02']},'temperature'),
 ('cds','reanalysis-cerra-single-levels',{'variable':'2m_temperature','bbox':[20,33,25,40],'temporal':['2020-06-01','2020-06-02']},'2m_temperature'),
 ('cmems','cmems_SST_MED_SST_L4_REP_OBSERVATIONS_010_021_202411',{'variable':'analysed_sst','bbox':[20,33,25,40],'temporal':['2020-06-01','2020-06-02']},'analysed_sst'),
 ('cmems','cmems_mod_med_phy-cur_anfc_4.2km-3D_PT1H-m_202611',{'variable':'uo','bbox':[20,33,25,40],'temporal':['2026-11-01','2026-11-02']},'uo'),
 ('cds','reanalysis-era5-single-levels',{'variable':'sea_surface_temperature','bbox':[20,30,37,37],'temporal':['2020-01-01','2020-12-31'],'temporal_resolution':[1,1,'h']},'sea_surface_temperature'),
 ('cds','reanalysis-era5-single-levels-timeseries',{'variable':'sea_surface_temperature','bbox':[20,30,37,37],'temporal':['2020-01-01','2020-12-31'],'temporal_resolution':[1,1,'h']},'sea_surface_temperature'),
 ('cds','reanalysis-era5-pressure-levels',{'variable':'air_temperature','bbox':[20,33,25,40],'temporal':['2020-06-01','2020-06-02'],'vertical':['pressure',850,850,'hPa']},'temperature'),
]


def main():
    inventory=json.loads(Path('reports/catalogue/current_inventory.json').read_bytes()); out=[]
    for provider,identifier,query,source_variable in CASES:
        item=next(x for x in inventory['providers'][provider]['current'] if x['identifier']==identifier)
        raw=(Path('.cache/stac')/(sha(item['source_url'].encode())+'.json')).read_bytes();doc=json.loads(raw);props=doc.get('properties') or {}
        assert doc['id']==identifier
        if provider=='cmems':
            assert source_variable in (props.get('cube:variables') or {})
            variable_source=item['source_url']; variable_checksum=sha(raw); bbox=doc.get('bbox'); interval=[props.get('start_datetime'),props.get('end_datetime')]
        else:
            form_url=next(x['href'] for x in doc['links'] if x.get('rel')=='form'); form_raw=(Path('.cache/stac')/(sha(form_url.encode())+'.json')).read_bytes();form=json.loads(form_raw)
            names=[]
            for widget in form:
                if isinstance(widget,dict) and widget.get('name') in {'variable','variables'}:
                    detail=widget.get('details') or {};names.extend(detail.get('values') or [])
                    for group in detail.get('groups') or []:
                        if isinstance(group,dict):names.extend(group.get('values') or [])
            assert source_variable in names
            variable_source=form_url; variable_checksum=sha(form_raw);bbox=doc['extent']['spatial']['bbox'][0];interval=doc['extent']['temporal']['interval'][0]
        west,south,east,north=bbox; qw,qs,qe,qn=query['bbox']
        assert west <= east and west <= qe and east >= qw and south <= qn and north >= qs
        def instant(value): return datetime.fromisoformat(value.replace('Z','+00:00'))
        assert interval[0] and interval[1] and instant(interval[0]) <= instant(query['temporal'][1]+'T23:59:59+00:00') and instant(interval[1]) >= instant(query['temporal'][0]+'T00:00:00+00:00')
        evidence={'stac_source':item['source_url'],'stac_sha256':sha(raw),'variable_source':variable_source,'variable_sha256':variable_checksum,'published_bbox':bbox,'published_interval':interval,'source_variable':source_variable}
        if identifier in {'reanalysis-era5-single-levels','reanalysis-era5-pressure-levels'}:
            constraint_url=next(x['href'] for x in doc['links'] if x.get('rel')=='constraints')
            cached=json.loads((Path('.cache/phase3/provider_docs')/(sha(constraint_url.encode())+'.json')).read_bytes()); payload=bytes.fromhex(cached['body_hex']);assert sha(payload)==cached['sha256']; rows=json.loads(payload)
            hours={f'{h:02d}:00' for h in range(24)}
            selected=[r for r in rows if source_variable in r.get('variable',[]) and '2020' in r.get('year',[]) and ('850' in r.get('pressure_level',[]) and '06' in r.get('month',[]) and bool({'01','02'} & set(r.get('day',[]))) if 'vertical' in query else 'reanalysis' in r.get('product_type',[]) and set(r.get('time',[]))==hours)]
            assert selected
            evidence.update({'constraints_source':constraint_url,'constraints_sha256':sha(payload),'supporting_constraint_rows':len(selected)})
        if identifier.startswith('reanalysis-era5-'):
            doc_url='https://confluence.ecmwf.int/spaces/CKB/pages/'+('639213149' if identifier.endswith('timeseries') else '76414402')
            cached=json.loads((Path('.cache/phase3/provider_docs')/(sha(doc_url.encode())+'.json')).read_bytes()); doc_raw=bytes.fromhex(cached['body_hex']);assert sha(doc_raw)==cached['sha256']
            plain=PlainText();plain.feed(doc_raw.decode());text=' '.join(' '.join(plain.parts).split())
            assert (re.search(r'Sea surface temperature.{0,220}?hourly.{0,100}?updated once daily',text,re.I) is not None) if 'temporal_resolution' in query else (re.search(r'Pressure levels\s*\(hPa\)\s*:',text,re.I) is not None)
            evidence.update({'documentation_source':doc_url,'documentation_sha256':sha(doc_raw)})
        if 'vertical' in query:
            base='https://raw.githubusercontent.com/ecmwf/eccodes/b56e4125428472d5aa77d1269a7e2bcf05d8c224/definitions/grib1/localConcepts/ecmf/'
            sources={}
            for name in ('paramId.def','cfName.def'):
                url=base+name;cached=json.loads((Path('.cache/phase3/eccodes')/(sha(url.encode())+'.json')).read_bytes());body=bytes.fromhex(cached['body_hex']);assert sha(body)==cached['sha256'];sources[url]=sha(body)
                target="130" if name=='paramId.def' else 'air_temperature'
                assert re.search(r"'"+target+r"'\s*=\s*\{[^}]*table2Version\s*=\s*128\s*;[^}]*indicatorOfParameter\s*=\s*130\s*;",body.decode())
            evidence['conditional_eccodes_sources']=sources
        out.append({'provider':provider,'dataset_id':identifier,'query':query,'expected':'possible', 'evidence':evidence,'basis':'explicit variable option and dataset coverage envelopes; variable-specific coverage and availability remain uncertain'})
    path=Path('tests/fixtures/phase3_multidim_reference.json');payload={'version':1,'method':'manually selected queries with raw provider metadata and form evidence; no discovery imports','cases':out}
    path.write_text(json.dumps(payload,indent=2)+'\n');print(json.dumps({'cases':len(out),'sha256':sha(path.read_bytes())}))

if __name__=='__main__':main()
