"""Database-only discovery. Values are declarations, not inferred science."""
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def search(dsn, *, bbox=None, provider=None, start=None, end=None, temporal_resolution=None,
           spatial_resolution=None, variable=None, data_type=None, product_type=None,
           vertical_dimension=None, include_unknown=False, contains=False, limit=50, offset=0, geojson=False):
    if not 1 <= limit <= 500 or offset < 0: raise ValueError('invalid pagination')
    where, params = ['active'], []
    if provider:
        where.append('provider = %s'); params.append(provider)
    if bbox is not None:
        if len(bbox) != 4: raise ValueError('invalid bbox')
        w,s,e,n=bbox
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90): raise ValueError('invalid bbox')
        fn='ST_Covers' if contains else 'ST_Intersects'
        clause=f'{fn}(coverage, ST_MakeEnvelope(%s,%s,%s,%s,4326))'
        where.append(f'({clause} OR coverage IS NULL)' if include_unknown else clause); params.extend(bbox)
    for value, clause, unknown in ((start,'temporal_end >= %s','temporal_end IS NULL'), (end,'temporal_start <= %s','temporal_start IS NULL')):
        if value is not None:
            where.append(f'({clause} OR {unknown})' if include_unknown else clause); params.append(value)
    for key,value in (('temporal_resolution',temporal_resolution),('product_type',product_type)):
        if value is not None:
            clause='discovery @> %s'
            where.append(f"({clause} OR NOT discovery ? '{key}')" if include_unknown else clause)
            params.append(Jsonb({key:value.lower()}))
    if data_type is not None:
        clause = 'discovery @> %s'
        where.append(f"({clause} OR NOT discovery ? 'sources')" if include_unknown else clause)
        params.append(Jsonb({'sources':[data_type.lower()]}))
    if variable is not None:
        clause='discovery @> %s'
        where.append(f"({clause} OR NOT discovery ? 'variables')" if include_unknown else clause)
        params.append(Jsonb({'variables':[variable]}))
    if vertical_dimension is not None:
        clause="discovery->'vertical_dimensions' ? %s"
        where.append(f"({clause} OR NOT discovery ? 'vertical_dimensions')" if include_unknown else clause); params.append(vertical_dimension)
    if spatial_resolution is not None:
        if spatial_resolution <= 0: raise ValueError('spatial resolution must be positive degrees')
        clause="(discovery->>'spatial_resolution_degrees')::double precision <= %s"
        where.append(f"({clause} OR NOT discovery ? 'spatial_resolution_degrees')" if include_unknown else clause); params.append(spatial_resolution)
    conditions=' AND '.join(where)
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        count=conn.execute('SELECT count(*) AS count FROM datasets WHERE '+conditions,params).fetchone()['count']
        rows=conn.execute('SELECT provider,identifier,title,source_url,source_updated,temporal_start,temporal_end,discovery,ST_AsGeoJSON(coverage)::json AS geometry FROM datasets WHERE '+conditions+' ORDER BY provider,identifier LIMIT %s OFFSET %s',params+[limit,offset]).fetchall()
    if geojson:
        return {'type':'FeatureCollection','total':count,'features':[{'type':'Feature','geometry':r.pop('geometry'),'properties':r} for r in rows]}
    return {'total':count,'results':rows}


def lookup(dsn, provider, identifier):
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        return conn.execute('SELECT provider,identifier,source_url,active,metadata_hash,metadata,discovery FROM datasets WHERE provider=%s AND identifier=%s',(provider,identifier)).fetchone()


def json_default(value):
    return value.isoformat()
