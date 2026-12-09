"""Freeze independently extended source evidence on the unchanged v1 cohort."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from dataskunk.explorer.audit.reference_oracle_v2 import source_expectation


def sha(raw): return hashlib.sha256(raw).hexdigest()


def main():
    fixtures = Path('tests/fixtures/reference60_stac.jsonl'); cf_path = Path('tests/fixtures/cf95_reference_subset.json')
    queries_path = Path('config/reference_queries_v1.json'); oracle = Path('src/dataskunk/explorer/audit/reference_oracle_v2.py')
    prior_oracle = Path('src/dataskunk/explorer/audit/reference_oracle.py'); output = Path('tests/fixtures/reference_expectations_v2.jsonl')
    old = {(r['provider'], r['dataset_id'], r['query_id']): r for r in map(json.loads, Path('tests/fixtures/reference_expectations.jsonl').read_text().splitlines())}
    cf = json.loads(cf_path.read_bytes()); queries = json.loads(queries_path.read_bytes())['queries']; counts = Counter(); transitions = Counter()
    with output.open('w') as target:
        for item in map(json.loads, fixtures.read_text().splitlines()):
            for query in queries:
                result = source_expectation(item['document'], query, cf)
                prior = old[(item['provider'], item['dataset_id'], query['id'])]['expectation']
                if result['expectation'] != prior and not (prior == 'unknown' and result['expectation'] == 'supported_possible'):
                    raise ValueError('Unexpected change to frozen v1 evidence')
                counts[result['expectation']] += 1; transitions[prior + ' -> ' + result['expectation']] += 1
                row = {'provider': item['provider'], 'dataset_id': item['dataset_id'], 'source_sha256': item['source_sha256'], 'fixture_sha256': item['fixture_sha256'], 'query_id': query['id'], **result}
                target.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n')
    manifest = {'method': 'source-only v1 oracle plus independently reviewed longitude and CRS-axis patterns', 'fixtures_sha256': sha(fixtures.read_bytes()), 'cf_subset_sha256': sha(cf_path.read_bytes()), 'oracle_sha256': sha(oracle.read_bytes()), 'v1_oracle_sha256': sha(prior_oracle.read_bytes()), 'cf_table_sha256': cf['source_sha256'], 'queries_sha256': sha(queries_path.read_bytes()), 'expectations_sha256': sha(output.read_bytes()), 'records': sum(counts.values()), 'expectations': dict(counts), 'transitions': dict(transitions)}
    output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n'); print(json.dumps(manifest, indent=2))

if __name__ == '__main__': main()
