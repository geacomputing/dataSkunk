"""Harvest provider STAC metadata and atomically replace each provider's listing."""
import argparse
import asyncio
import hashlib
import json
import os

import psycopg
from psycopg.types.json import Jsonb
from dataskunk.catalogue.providers import ENDPOINTS, harvest
from dataskunk.catalogue.extract import discovery, parent_source_context


def bbox_geometry(doc):
    boxes = ((doc.get('extent') or {}).get('spatial') or {}).get('bbox') or ([doc['bbox']] if doc.get('bbox') else [])
    polygons = []
    for box in boxes:
        if not isinstance(box, list) or len(box) not in (4, 6): continue
        try:
            w, s, e, n = map(float, (box[0], box[1], box[len(box)//2], box[len(box)//2+1]))
            if not (-180 <= w <= 180 and -180 <= e <= 180 and -90 <= s < n <= 90): continue
            for a, b in ([(w,e)] if w <= e else [(w,180),(-180,e)]):
                if a < b: polygons.append([[[a,s],[b,s],[b,n],[a,n],[a,s]]])
        except (ValueError, TypeError): continue
    return {'type':'MultiPolygon','coordinates':polygons} if polygons else None


def temporal(doc):
    intervals = ((doc.get('extent') or {}).get('temporal') or {}).get('interval') or []
    # Use one interval only; avoid inventing a continuous interval for disjoint coverage.
    if len(intervals) == 1 and isinstance(intervals[0], list) and len(intervals[0]) == 2:
        return intervals[0]
    if len(intervals) > 1:
        return [None, None]
    p = doc.get('properties') or {}
    if isinstance(p, dict) and (p.get('start_datetime') or p.get('end_datetime')):
        return [p.get('start_datetime'), p.get('end_datetime')]
    return [None, None]


def save(dsn, provider, documents, complete):
    endpoint = ENDPOINTS[provider]
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('dataskunk:'+provider,))
            cur.execute('INSERT INTO providers(id,source_url) VALUES (%s,%s) ON CONFLICT(id) DO UPDATE SET source_url=excluded.source_url', (provider, endpoint))
            ids = set()
            documents_by_url = dict(documents)
            for url, doc in documents:
                identifier = doc.get('id')
                if not isinstance(identifier, str) or not identifier or identifier in ids:
                    raise ValueError('missing or duplicate dataset identifier')
                ids.add(identifier)
                raw = json.dumps(doc, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
                geo = bbox_geometry(doc)
                start, end = temporal(doc)
                indexed = discovery(doc)
                if 'sources' not in indexed:
                    context = parent_source_context(doc, url, documents_by_url)
                    if context:
                        indexed['source_candidates'] = sorted({item['type'] for item in context})
                        indexed['source_candidate_evidence'] = context
                cur.execute('''INSERT INTO dataset_revisions(provider,identifier,metadata_hash,metadata,source_url)
                    SELECT provider,identifier,metadata_hash,metadata,source_url FROM datasets
                    WHERE provider=%s AND identifier=%s AND metadata_hash <> %s ON CONFLICT DO NOTHING''',
                    (provider,identifier,hashlib.sha256(raw.encode()).hexdigest()))
                cur.execute('''INSERT INTO datasets(provider,identifier,title,description,source_url,source_updated,coverage,temporal_start,temporal_end,metadata,metadata_hash,discovery)
                    VALUES (%s,%s,%s,%s,%s,%s,ST_SetSRID(ST_GeomFromGeoJSON(%s),4326),%s,%s,%s,%s,%s)
                    ON CONFLICT(provider,identifier) DO UPDATE SET title=excluded.title,description=excluded.description,source_url=excluded.source_url,source_updated=excluded.source_updated,coverage=excluded.coverage,temporal_start=excluded.temporal_start,temporal_end=excluded.temporal_end,metadata=excluded.metadata,metadata_hash=excluded.metadata_hash,discovery=excluded.discovery,active=true,seen_at=now()''',
                    (provider,identifier,doc.get('title'),doc.get('description'),url,doc.get('updated'),json.dumps(geo) if geo else None,start,end,Jsonb(doc),hashlib.sha256(raw.encode()).hexdigest(),Jsonb(indexed)))
            if complete:
                cur.execute('UPDATE datasets SET active=false WHERE provider=%s AND NOT (identifier = ANY(%s))', (provider,list(ids)))
                cur.execute('UPDATE providers SET last_success=now(), last_error=NULL WHERE id=%s',(provider,))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dsn', default=os.environ.get('PG_DSN'))
    p.add_argument('--provider', choices=ENDPOINTS, action='append')
    args=p.parse_args()
    if not args.dsn: p.error("set PG_DSN or pass --dsn")
    failed=False
    for provider in args.provider or ENDPOINTS:
        try:
            docs=asyncio.run(harvest(provider))
            if not docs: raise RuntimeError('empty catalogue; refusing to retire existing records')
            save(args.dsn,provider,docs,True)
            print(f'{provider}: {len(docs)} records', flush=True)
        except Exception as exc:
            failed=True
            try:
                with psycopg.connect(args.dsn) as conn:
                    conn.execute('INSERT INTO providers(id,source_url,last_error) VALUES (%s,%s,%s) ON CONFLICT(id) DO UPDATE SET last_error=excluded.last_error', (provider,ENDPOINTS[provider],type(exc).__name__))
            except psycopg.Error:
                pass
            print(f'{provider}: failed: {type(exc).__name__}', flush=True)
    if failed: raise SystemExit(1)

if __name__ == '__main__': main()
