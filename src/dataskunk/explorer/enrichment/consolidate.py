"""Consolidate previously cached provider evidence without data downloads."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from dataskunk.core.models.metadata import Dataset
from dataskunk.explorer.enrichment import ecmwf_documentation, ecmwf_forms, eccodes_semantics
from dataskunk.explorer.enrichment.base import MetadataCache, digest, now
from dataskunk.explorer.normalization.scientific_sources import correct_source_classifications
from dataskunk.explorer.providers.api_base import contains_redaction, scrub, secret_variants
from dataskunk.explorer.providers.credentials import load


def _cached_doc(url, cache):
    try:
        raw = (cache / (digest(url.encode()) + '.json')).read_bytes()
        return json.loads(raw), digest(raw)
    except (OSError, ValueError, TypeError): return None, None


def native_axes(dataset, document, cache, *, secrets=()):
    """Record native attrs and dimensional association; never use chunk values."""
    asset = (document.get('assets') or {}).get('timeChunked') or {}
    url = asset.get('href')
    if not isinstance(url,str): return 0
    url = url.rstrip('/') + '/.zmetadata'
    metadata = cache.json(url, fetch=False)
    if not isinstance(metadata,dict): return 0
    source = cache.sources.get(url, {}); attrs = metadata.get('metadata') or {}; count = 0
    if not isinstance(attrs,dict): return 0
    for key, value in attrs.items():
        if not isinstance(key,str) or not key.endswith('/.zattrs') or not isinstance(value,dict): continue
        axis = value.get('axis'); name = key[:-len('/.zattrs')]
        if not isinstance(axis,str) or axis.upper() != 'Z' or '/' in name: continue
        evidence = {'axis':name,'standard_name':value.get('standard_name'),'positive':value.get('positive'),'units':value.get('units'),
                    'source':url,'source_sha256':source.get('sha256'),'retrieved_at':source.get('retrieved_at'),
                    'path':'metadata.'+key,'scope':'coordinate_attributes_only','coordinate_values':'not independently fetched'}
        evidence = scrub(evidence, secrets)
        if contains_redaction(evidence): continue
        existing = dataset.extensions.setdefault('native_coordinate_evidence', [])
        if evidence not in existing: existing.append(evidence); count += 1
        for variable in dataset.variables:
            var_attrs = attrs.get(variable.identifier + '/.zattrs') or {}
            dims = var_attrs.get('_ARRAY_DIMENSIONS') if isinstance(var_attrs,dict) else None
            if not isinstance(dims,list) or name not in dims: continue
            var_evidence = {**evidence,'scope':'variable:'+variable.identifier,'dimension_path':'metadata.'+variable.identifier+'/.zattrs._ARRAY_DIMENSIONS'}
            target = variable.extensions.setdefault('native_coordinate_evidence',[])
            if var_evidence not in target: target.append(var_evidence); count += 1
    return count


def run(input_path, output_path, inventory_path, stac_cache, docs_cache, parameter_cache_path, zarr_cache, registry_path):
    if input_path.resolve() == output_path.resolve(): raise ValueError('Output must differ from input')
    inventory_bytes = inventory_path.read_bytes(); inventory = json.loads(inventory_bytes)
    index = {(provider,item['identifier']):item for provider,info in inventory['providers'].items() for item in info.get('current',[])}
    registry_bytes = registry_path.read_bytes(); registry = json.loads(registry_bytes)['sources']
    documents = MetadataCache(docs_cache, stac_cache, offline=True)
    parameters = MetadataCache(parameter_cache_path, stac_cache, offline=True)
    zarr = MetadataCache(zarr_cache, stac_cache, offline=True)
    eccodes = MetadataCache(Path('.cache/phase3/eccodes'), stac_cache, offline=True)
    secrets = {}
    for provider in ('cds','ads','cmems'):
        try: credential = load(provider)
        except ValueError: credential = None
        secrets[provider] = secret_variants([v for v in ((credential.key, credential.username, credential.password) if credential else ()) if v])
    counts = defaultdict(Counter); source_checksums = {}; errors = Counter(); records = 0
    raw_hash = hashlib.sha256(); output_hash = hashlib.sha256()
    output_path.parent.mkdir(parents=True,exist_ok=True); temporary = output_path.with_suffix(output_path.suffix+'.tmp')
    try:
        with input_path.open('rb') as src, temporary.open('wb') as out:
            for line in src:
                raw_hash.update(line)
                if not line.strip(): continue
                dataset = Dataset.model_validate_json(line); provider = dataset.provider.identifier; key = (provider,dataset.identifier); item = index.get(key)
                if not item: errors['inventory_item_missing'] += 1
                else:
                    source_url = item['source_url']; doc, doc_checksum = _cached_doc(source_url,stac_cache)
                    if not isinstance(doc,dict) or doc.get('id') != dataset.identifier: errors['stac_missing_or_mismatch'] += 1
                    else:
                        if provider in ('cds','ads'):
                            for link in doc.get('links',[]):
                                if not isinstance(link,dict) or link.get('rel')!='form' or not isinstance(link.get('href'),str): continue
                                form_url = link['href']; parsed = urlsplit(form_url)
                                if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.query or parsed.fragment or contains_redaction(scrub(form_url,secrets[provider])):
                                    errors['unsafe_form_url'] += 1; continue
                                form, form_hash = _cached_doc(form_url,stac_cache)
                                if form is None: errors['form_not_cached'] += 1; continue
                                counts[provider].update(ecmwf_forms.apply(dataset,form,form_url,form_hash,secrets=secrets[provider]))
                                source_checksums[form_url] = form_hash
                        if provider == 'cmems':
                            counts[provider]['classification_corrections'] += correct_source_classifications(dataset)
                            counts[provider]['native_coordinate_evidence'] += native_axes(dataset,doc,zarr,secrets=secrets[provider])
                for entry in registry:
                    if provider != entry.get('provider') or dataset.identifier not in entry.get('dataset_identifiers',[]): continue
                    if entry['parser'] == 'eccodes_conditional_cf':
                        from dataskunk.explorer.normalization.science_audit import CF95, parse_table
                        cf_raw=eccodes.read(entry['url'],fetch=False); param_raw=eccodes.read(entry['param_url'],fetch=False); table_raw=zarr.read(CF95,fetch=False)
                        if not cf_raw or not param_raw or not table_raw or digest(cf_raw)!=entry['sha256'] or digest(param_raw)!=entry['param_sha256'] or digest(table_raw)!=entry['cf_table_sha256']:
                            errors['eccodes_or_cf_source_missing_or_changed'] += 1; continue
                        candidates=eccodes_semantics.conditional_cf_candidates(param_raw,cf_raw)
                        counts[provider].update(eccodes_semantics.apply(dataset,candidates,parse_table(table_raw),cf_source=entry['url'],cf_checksum=digest(cf_raw),
                            param_source=entry['param_url'],param_checksum=digest(param_raw),retrieved_at=eccodes.sources[entry['url']].get('retrieved_at'),allowed_ids=set(entry['allowed_param_ids']),
                            vocabulary_source=CF95,vocabulary_checksum=digest(table_raw)))
                        source_checksums[entry['url']]=digest(cf_raw);source_checksums[entry['param_url']]=digest(param_raw);source_checksums[CF95]=digest(table_raw)
                        continue
                    url = entry['url']; raw = documents.read(url,fetch=False); meta = documents.sources.get(url,{})
                    if raw is None or digest(raw) != entry['sha256']:
                        errors['configured_document_missing_or_changed'] += 1; continue
                    source_checksums[url] = digest(raw)
                    if entry['parser'] == 'ecmwf_variable_table':
                        counts[provider].update(ecmwf_documentation.apply(dataset,raw,url,digest(raw),meta.get('retrieved_at'),secrets=secrets[provider]))
                    elif entry['parser'] == 'ecmwf_parameter_table':
                        counts[provider].update(ecmwf_documentation.apply_parameters(dataset,raw,url,digest(raw),meta.get('retrieved_at'),entry['table_indices'],parameters,secrets=secrets[provider]))
                    elif entry['parser'] == 'conditional_nominal':
                        counts[provider].update(ecmwf_documentation.apply_conditional_nominal(dataset,raw,url,digest(raw),meta.get('retrieved_at'),entry,secrets=secrets[provider]))
                    elif entry['parser'] == 'pressure_request_options':
                        counts[provider].update(ecmwf_documentation.apply_pressure_options(dataset,raw,url,digest(raw),meta.get('retrieved_at')))
                output = (dataset.model_dump_json()+'\n').encode(); output_hash.update(output); out.write(output); records += 1
        temporary.replace(output_path)
    finally: temporary.unlink(missing_ok=True)
    result = {'version':'phase3-1','executed_at_utc':now(),'source_sha256':raw_hash.hexdigest(),'output_sha256':output_hash.hexdigest(),
              'inventory_sha256':digest(inventory_bytes),'registry_sha256':digest(registry_bytes),'datasets':records,'providers':{k:dict(v) for k,v in counts.items()},
              'errors':dict(errors),'metadata_requests':documents.requests+parameters.requests+zarr.requests+eccodes.requests,
              'source_checksums':source_checksums,'parameter_sources':parameters.sources,'native_zarr_sources':zarr.sources}
    output_path.with_suffix(output_path.suffix+'.manifest.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--inventory',type=Path,default=Path('reports/catalogue/current_inventory.json'))
    parser.add_argument('--stac-cache',type=Path,default=Path('.cache/stac'))
    parser.add_argument('--docs-cache',type=Path,default=Path('.cache/phase3/provider_docs'))
    parser.add_argument('--parameter-cache',type=Path,default=Path('.cache/phase3/parameters'))
    parser.add_argument('--zarr-cache',type=Path,default=Path('.cache/enrichment'))
    parser.add_argument('--registry',type=Path,default=Path('config/phase3_documentation_sources.json'))
    a=parser.parse_args(); r=run(a.input,a.output,a.inventory,a.stac_cache,a.docs_cache,a.parameter_cache,a.zarr_cache,a.registry)
    print(json.dumps({k:v for k,v in r.items() if k not in {'source_checksums','parameter_sources','native_zarr_sources'}},indent=2))

if __name__ == '__main__': main()
