"""Measure real search and lookup latency; set PG_DSN first."""
import concurrent.futures
import json
import os
import statistics
import time
import psycopg
from dataskunk.catalogue.query import search, lookup, json_default

DSN = os.environ['PG_DSN']
BBOX = [20,30,37,37]

def sample(fn, count=31):
    timings=[]
    for _ in range(count):
        start=time.perf_counter(); fn(); timings.append((time.perf_counter()-start)*1000)
    return {'p50_ms':round(statistics.median(timings),3),'p95_ms':round(sorted(timings)[int(.95*(len(timings)-1))],3)}

def run():
    first=time.perf_counter(); page=search(DSN,bbox=BBOX); first=(time.perf_counter()-first)*1000
    query=lambda: search(DSN,bbox=BBOX)
    combined=lambda: search(DSN,bbox=BBOX,provider='cmems',temporal_resolution='daily',variable='thetao',include_unknown=False)
    sample_row=page['results'][0]
    result={'first_connection_ms':round(first,3),'bbox':sample(query),'combined':sample(combined),
            'lookup':sample(lambda:lookup(DSN,sample_row['provider'],sample_row['identifier'])),
            'total_matches':page['total']}
    serialization=[]
    for _ in range(31):
        start=time.perf_counter(); payload=json.dumps(page,default=json_default,separators=(',',':')).encode(); serialization.append((time.perf_counter()-start)*1000)
    result['serialization_p95_ms']=round(sorted(serialization)[28],3)
    result['response_bytes']=len(payload)
    start=time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        timings=list(pool.map(lambda _: sample(query,1)['p50_ms'],range(32)))
    result['concurrent']={'workers':8,'queries':32,'p95_ms':round(sorted(timings)[29],3),'wall_ms':round((time.perf_counter()-start)*1000,3)}
    with psycopg.connect(DSN) as conn:
        plan=conn.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT identifier FROM datasets WHERE active AND ST_Intersects(coverage, ST_MakeEnvelope(20,30,37,37,4326))').fetchone()[0][0]
    result['database_execution_ms']=plan['Execution Time']
    result['plan']=plan['Plan']
    print(json.dumps(result,indent=2))

if __name__ == '__main__': run()
