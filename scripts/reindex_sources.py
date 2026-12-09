"""Recompute source labels from stored metadata without contacting providers."""
import os
import psycopg
from psycopg.types.json import Jsonb
from dataskunk.catalogue.extract import source_classification, parent_source_context

with psycopg.connect(os.environ['PG_DSN']) as conn:
    providers = [row[0] for row in conn.execute('select id from providers order by id')]
    for provider in providers:
        conn.execute('select pg_advisory_xact_lock(hashtext(%s))', ('dataskunk:' + provider,))
    rows = conn.execute('select provider, identifier, source_url, metadata, discovery from datasets').fetchall()
    by_provider_url = {(provider, url): metadata for provider, _, url, metadata, _ in rows}
    documents = {provider: {url: metadata for (p, url), metadata in by_provider_url.items() if p == provider} for provider in providers}
    for provider, identifier, url, metadata, discovery in rows:
        evidence = source_classification(metadata)
        discovery.pop('sources', None)
        discovery.pop('source_evidence', None)
        discovery.pop('source_candidates', None)
        discovery.pop('source_candidate_evidence', None)
        if evidence:
            discovery['sources'] = sorted({item['type'] for item in evidence})
            discovery['source_evidence'] = evidence
        else:
            context = parent_source_context(metadata, url, documents.get(provider, {}))
            if context:
                discovery['source_candidates'] = sorted({item['type'] for item in context})
                discovery['source_candidate_evidence'] = context
        conn.execute('update datasets set discovery=%s where provider=%s and identifier=%s',
                     (Jsonb(discovery), provider, identifier))
print(f'Reindexed {len(rows)} datasets.')
