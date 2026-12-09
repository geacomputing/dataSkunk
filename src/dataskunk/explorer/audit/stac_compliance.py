"""Validate cached provider STAC against pinned core and declared schemas.

Only schema documents are fetched, never scientific assets. Missing schemas
produce undetermined results. Schema validity does not establish CF validity.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

import jsonschema
from referencing import Registry, Resource
from pystac.validation.stac_validator import get_local_schema_cache
from pystac import __file__ as pystac_file

from dataskunk.explorer.enrichment.base import MetadataCache, digest, now

CUBE = 'https://stac-extensions.github.io/datacube/v2.1.0/schema.json'
CORE = {
    ('Feature', '1.0.0'): 'https://schemas.stacspec.org/v1.0.0/item-spec/json-schema/item.json',
    ('Feature', '1.1.0'): 'https://schemas.stacspec.org/v1.1.0/item-spec/json-schema/item.json',
    ('Collection', '1.1.0'): 'https://schemas.stacspec.org/v1.1.0/collection-spec/json-schema/collection.json',
}


def _refs(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k == '$ref' and isinstance(v, str): yield v
            else: yield from _refs(v)
    elif isinstance(value, list):
        for v in value: yield from _refs(v)


def schema_bundle(cache_dir, *, offline=True):
    """Use shipped STAC schemas and an allowlisted, checksummed v1.0 cache."""
    schemas = get_local_schema_cache()
    cube_path = Path(pystac_file).parent / 'extensions/json-schema/datacube/v2.1.0.json'
    schemas[CUBE] = json.loads(cube_path.read_bytes())
    cache = MetadataCache(cache_dir, cache_dir / 'no-stac-documents', offline=offline)
    queue = [CORE[('Feature', '1.0.0')], CUBE]; seen = set()
    while queue:
        url = queue.pop()
        if url in seen: continue
        seen.add(url)
        if url not in schemas:
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or parsed.hostname not in {'schemas.stacspec.org', 'proj.org'} or parsed.query or parsed.fragment:
                continue
            payload = cache.json(url, fetch=not offline)
            if not isinstance(payload, dict): continue
            schemas[url] = payload
        for ref in _refs(schemas[url]):
            absolute = urldefrag(urljoin(url, ref))[0]
            if absolute and absolute not in seen and absolute not in schemas: queue.append(absolute)
    hashes = {url: hashlib.sha256(json.dumps(schema, sort_keys=True, separators=(',', ':')).encode()).hexdigest() for url, schema in schemas.items()}
    return schemas, hashes, cache.requests


def validate_one(document, schemas, schema_url):
    schema = schemas.get(schema_url)
    if not schema: return {'status': 'undetermined', 'reason': 'schema unavailable'}
    try:
        registry = Registry().with_resources((url, Resource.from_contents(body)) for url, body in schemas.items())
        validator_class = jsonschema.validators.validator_for(schema)
        errors = list(validator_class(schema, registry=registry).iter_errors(document))
        if errors:
            # Values and schema messages are intentionally omitted.
            return {'status': 'invalid', 'error_count': len(errors), 'errors': [{'rule': str(e.validator), 'path': '/'.join(map(str, e.absolute_path))} for e in errors[:20]]}
        return {'status': 'valid'}
    except Exception:
        return {'status': 'undetermined', 'reason': 'schema reference or validation unavailable'}


def audit(doc, schemas):
    core = CORE.get((doc.get('type'), doc.get('stac_version')))
    declared = doc.get('stac_extensions')
    if not isinstance(declared, list): declared = []
    extension_results = {url: validate_one(doc, schemas, url) if url == CUBE else {'status': 'undetermined', 'reason': 'declared extension schema not loaded'} for url in declared if isinstance(url, str)}
    props = doc.get('properties') if isinstance(doc.get('properties'), dict) else {}
    cube_present = any(key in doc or key in props for key in ('cube:dimensions', 'cube:variables'))
    return {'core': validate_one(doc, schemas, core) if core else {'status': 'undetermined', 'reason': 'unsupported STAC version or type'},
            'extensions': extension_results, 'datacube_fields_present': cube_present, 'datacube_declared': CUBE in declared}


def run(inventory_path, stac_cache, output, schema_cache, offline=True):
    raw_inventory = inventory_path.read_bytes(); inventory = json.loads(raw_inventory)
    schemas, hashes, requests = schema_bundle(schema_cache, offline=offline)
    results = []; counts = defaultdict(Counter)
    for provider, info in inventory['providers'].items():
        for item in info.get('current', []):
            identifier, url = item['identifier'], item['source_url']
            source = stac_cache / (digest(url.encode()) + '.json')
            try:
                raw = source.read_bytes(); document = json.loads(raw)
                if document.get('id') != identifier: raise ValueError('identity mismatch')
                result = audit(document, schemas)
                row = {'provider': provider, 'dataset_id': identifier, 'source_sha256': digest(raw), **result}
            except (OSError, ValueError, TypeError, AttributeError):
                row = {'provider': provider, 'dataset_id': identifier, 'source_sha256': None, 'core': {'status': 'undetermined', 'reason': 'cached source unavailable or invalid JSON'}, 'extensions': {}, 'datacube_fields_present': False, 'datacube_declared': False}
            results.append(row); counts[provider]['datasets'] += 1; counts[provider]['core_' + row['core']['status']] += 1
            for ext in row['extensions'].values(): counts[provider]['declared_extension_' + ext['status']] += 1
            if row['datacube_fields_present'] and not row['datacube_declared']: counts[provider]['datacube_fields_undeclared'] += 1
    output.mkdir(parents=True, exist_ok=True)
    with (output / 'stac_compliance.jsonl').open('w') as f:
        for row in results: f.write(json.dumps(row, ensure_ascii=False) + '\n')
    summary = {'executed_at_utc': now(), 'inventory_sha256': digest(raw_inventory), 'source_documents': len(results), 'providers': {p: dict(c) for p,c in counts.items()}, 'schema_checksums_canonical_json': hashes, 'schema_metadata_requests': requests, 'offline': offline, 'scope': 'STAC structural validation only; not CF validation or scientific completeness'}
    (output / 'stac_compliance.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', type=Path, default=Path('reports/catalogue/current_inventory.json'))
    parser.add_argument('--stac-cache', type=Path, default=Path('.cache/stac'))
    parser.add_argument('--schema-cache', type=Path, default=Path('.cache/phase3/schemas'))
    parser.add_argument('--output', type=Path, default=Path('reports/phase3'))
    parser.add_argument('--fetch-schemas', action='store_true')
    args = parser.parse_args()
    print(json.dumps(run(args.inventory,args.stac_cache,args.output,args.schema_cache,offline=not args.fetch_schemas), indent=2))

if __name__ == '__main__': main()
