#!/usr/bin/env python3
"""Search PostgreSQL metadata; no provider APIs or scientific data are accessed."""
import argparse
import os
import textwrap
import time

import psycopg
from psycopg.rows import dict_row

SQL = """
SELECT provider, identifier, COALESCE(NULLIF(title, ''), metadata->'properties'->>'title', identifier) AS title,
       discovery->'sources' AS sources, discovery->'source_candidates' AS source_candidates, discovery->>'product_type' AS product_type,
       discovery->>'temporal_resolution' AS temporal_resolution,
       discovery->>'spatial_resolution_degrees' AS spatial_resolution,
       temporal_start, temporal_end,
       ARRAY(SELECT key || COALESCE(' (' || (value->>'type') || ')', '')
             FROM jsonb_each(CASE WHEN jsonb_typeof(metadata->'assets') = 'object'
                                 THEN metadata->'assets' ELSE '{}'::jsonb END)
             WHERE value->'roles' ? 'data' OR value->'roles' ? 'visual'
             ORDER BY key) AS access_methods,
       count(*) OVER () AS total
FROM datasets
WHERE active AND (%(providers)s::text[] IS NULL OR provider = ANY(%(providers)s::text[]))
  AND ST_Intersects(coverage, ST_MakeEnvelope(%(west)s, %(south)s, %(east)s, %(north)s, 4326))
  AND discovery->>'temporal_resolution' = %(resolution)s
  AND (discovery->'variables' ?| %(variables)s::text[] OR EXISTS (
      SELECT 1 FROM jsonb_each(CASE WHEN jsonb_typeof(metadata->'properties'->'cube:variables') = 'object'
                  THEN metadata->'properties'->'cube:variables' ELSE '{}'::jsonb END) v
      WHERE lower(v.value->>'standardName') = ANY(%(variables)s::text[])
  ))
  AND (discovery->'sources' ?| %(types)s::text[]
       OR (%(unknown)s AND NOT discovery ? 'sources'))
ORDER BY (NOT discovery ? 'sources'), provider, identifier
LIMIT %(limit)s OFFSET %(offset)s
"""


def table(rows):
    columns = [('Provider', 8), ('Dataset / identifier', 48), ('Spatial', 11), ('Temporal', 9),
               ('Coverage (UTC)', 23), ('Data / product type', 19), ('Access methods', 26)]
    print(' | '.join(name.ljust(width) for name, width in columns))
    print('-+-'.join('-' * width for _, width in columns))
    for r in rows:
        start = r['temporal_start'].strftime('%Y-%m-%d') if r['temporal_start'] else '?'
        end = r['temporal_end'].strftime('%Y-%m-%d') if r['temporal_end'] else '?'
        values = [r['provider'], r['title'] + '\n' + r['identifier'],
                  (r['spatial_resolution'] + '°') if r['spatial_resolution'] else '?',
                  r['temporal_resolution'] or '?', start + ' to ' + end,
                  (', '.join(r['sources']) if r['sources'] else ('possible: ' + ', '.join(r['source_candidates']) if r['source_candidates'] else 'unknown')) + ' / ' + (r['product_type'] or 'unknown'),
                  ', '.join(r['access_methods']) or 'unknown']
        wrapped = [sum((textwrap.wrap(line, width=width, break_long_words=True) or ['']
                        for line in str(value).split('\n')), [])
                   for value, (_, width) in zip(values, columns)]
        for i in range(max(map(len, wrapped))):
            print(' | '.join((lines[i] if i < len(lines) else '').ljust(width)
                             for lines, (_, width) in zip(wrapped, columns)))
        print('-+-'.join('-' * width for _, width in columns))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bbox', type=float, nargs=4, default=[20, 30, 37, 37], metavar=('WEST','SOUTH','EAST','NORTH'))
    parser.add_argument('--variable', action='append', dest='variables', help='Exact variable name or standard name; repeat for alternatives (default: SST aliases)')
    parser.add_argument('--resolution', default='hourly', help='Declared temporal resolution (default: hourly)')
    parser.add_argument('--data-type', action='append', dest='types', help='Source type; repeat for alternatives (default: model and satellite)')
    parser.add_argument('--provider', action='append', dest='providers', help='Provider ID; repeat for alternatives (default: all)')
    parser.add_argument('--strict', action='store_true', help='Exclude records with undeclared data type')
    parser.add_argument('--limit', type=int, default=100)
    parser.add_argument('--offset', type=int, default=0)
    args = parser.parse_args()
    if not os.environ.get('PG_DSN'): parser.error('set PG_DSN to the catalogue connection string')
    w,s,e,n = args.bbox
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90): parser.error('invalid bbox')
    if not 1 <= args.limit <= 500 or args.offset < 0: parser.error('limit must be 1–500 and offset nonnegative')
    params = {'providers': args.providers, 'west': w, 'south': s, 'east': e, 'north': n,
              'resolution': args.resolution.lower(), 'variables': [v.lower() for v in (args.variables or ['sst','analysed_sst','sea_surface_temperature'])],
              'types': [v.lower() for v in (args.types or ['model','satellite'])], 'unknown': not args.strict,
              'limit': args.limit, 'offset': args.offset}
    with psycopg.connect(os.environ['PG_DSN'], row_factory=dict_row) as conn:
        start = time.perf_counter()
        rows = conn.execute(SQL, params).fetchall()
        elapsed = (time.perf_counter() - start) * 1000
    total = str(rows[0]['total']) if rows else ('0' if args.offset == 0 else 'unknown')
    print(f'Query and result fetch: {elapsed:.2f} ms; {total} records (showing {len(rows)}, offset {args.offset}).')
    print('Unknown data types are candidates, not confirmed matches.' if not args.strict else 'Only classified source types are included (see evidence in catalogue).')
    if rows: table(rows)
    else: print('No matches on this page.')

if __name__ == '__main__':
    main()
