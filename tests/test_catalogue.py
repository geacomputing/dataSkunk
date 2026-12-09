import os
import pytest
from dataskunk.catalogue.extract import discovery
from dataskunk.catalogue.query import search, lookup
from dataskunk.catalogue.sync import bbox_geometry, temporal, save


def test_antimeridian_and_invalid_bbox():
    assert len(bbox_geometry({'bbox':[170,-10,-170,10]})['coordinates']) == 2
    assert bbox_geometry({'bbox':[0,100,10,110]}) is None


def test_extract_only_declared_values():
    d=discovery({'properties':{'cube:dimensions':{'time':{'step':'P1D'},'depth':{'axis':'z','values':[0,10]},'longitude':{'axis':'x','step':0.1,'reference_system':4326}},'cube:variables':{'temperature':{'unit':'K','type':'data'}}}})
    assert d['temporal_resolution'] == 'daily'
    assert d['variables'] == ['temperature'] and d['units']['temperature'] == 'K'
    assert d['spatial_resolution_degrees'] == 0.1 and 'data_type' not in d
    assert temporal({'properties':{'start_datetime':'2000-01-01'}}) == ['2000-01-01',None]


def test_invalid_query():
    with pytest.raises(ValueError): search('',bbox=[10,0,-10,5])


def test_database_combined_filters_and_revisions():
    dsn=os.environ.get('TEST_DATABASE_DSN')
    if not dsn: pytest.skip('set TEST_DATABASE_DSN to an isolated migrated test database')
    import psycopg
    identifier='__dataskunk_test__'
    doc={'id':identifier,'title':'one','bbox':[20,30,30,40], 'properties':{'start_datetime':'2000-01-01T00:00:00Z','end_datetime':'2020-01-01T00:00:00Z','product_type':'forecast','summary':'Measurements collected by satellite radiometers.','cube:dimensions':{'time':{'step':'P1D'},'depth':{'axis':'z'},'longitude':{'axis':'x','step':0.1,'reference_system':4326}},'cube:variables':{'temp':{'type':'data','unit':'K'}}}}
    try:
        save(dsn,'cds',[('https://example.test',doc)],False)
        result=search(dsn,provider='cds',bbox=[21,31,22,32],start='2010-01-01',end='2011-01-01',temporal_resolution='daily',spatial_resolution=0.2,variable='temp',product_type='forecast',vertical_dimension='depth')
        assert identifier in [row['identifier'] for row in result['results']]
        assert identifier in [r['identifier'] for r in search(dsn, provider='cds', variable='temp', data_type='satellite')['results']]
        assert search(dsn,provider='cds',variable='does-not-exist')['total'] == 0
        assert search(dsn,provider='cds',variable='does-not-exist',include_unknown=True)['total'] > 0
        doc['title']='two'
        save(dsn,'cds',[('https://example.test',doc)],False)
        save(dsn,'cds',[('https://example.test',doc)],False)
        assert lookup(dsn,'cds',identifier)['metadata']['title'] == 'two'
        with psycopg.connect(dsn) as conn:
            assert conn.execute('select count(*) from dataset_revisions where provider=%s and identifier=%s',('cds',identifier)).fetchone()[0] == 1
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute('delete from dataset_revisions where provider=%s and identifier=%s',('cds',identifier))
            conn.execute('delete from datasets where provider=%s and identifier=%s',('cds',identifier))


def test_failed_update_rolls_back():
    dsn=os.environ.get('TEST_DATABASE_DSN')
    if not dsn: pytest.skip('set TEST_DATABASE_DSN')
    import psycopg
    identifier='__dataskunk_rollback__'
    try:
        save(dsn,'ads',[('https://example.test',{'id':identifier,'title':'before'})],False)
        with pytest.raises(ValueError):
            save(dsn,'ads',[('https://example.test',{'id':identifier,'title':'after'}),('https://example.test',{})],False)
        assert lookup(dsn,'ads',identifier)['metadata']['title']=='before'
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute('delete from dataset_revisions where provider=%s and identifier=%s',('ads',identifier))
            conn.execute('delete from datasets where provider=%s and identifier=%s',('ads',identifier))


def test_concurrent_reads_and_writes():
    dsn=os.environ.get('TEST_DATABASE_DSN')
    if not dsn: pytest.skip('set TEST_DATABASE_DSN')
    from concurrent.futures import ThreadPoolExecutor
    import psycopg
    identifier='__dataskunk_concurrent__'
    try:
        save(dsn,'ads',[('https://example.test',{'id':identifier,'title':'initial'})],False)
        def write(i): save(dsn,'ads',[('https://example.test',{'id':identifier,'title':str(i)})],False)
        def read(i): return search(dsn,provider='ads',limit=5)['total']
        with ThreadPoolExecutor(max_workers=8) as pool:
            writes=[pool.submit(write,i) for i in range(8)]
            reads=[pool.submit(read,i) for i in range(16)]
            for future in writes: future.result()
            assert all(future.result() >= 1 for future in reads)
        assert lookup(dsn,'ads',identifier)['metadata']['title'] in {str(i) for i in range(8)}
    finally:
        with psycopg.connect(dsn) as conn:
            conn.execute('delete from dataset_revisions where provider=%s and identifier=%s',('ads',identifier))
            conn.execute('delete from datasets where provider=%s and identifier=%s',('ads',identifier))


def test_source_evidence_and_unknown():
    from dataskunk.catalogue.extract import source_classification
    doc={'properties':{'summary':'Measurements collected by satellite radiometers. Numerical model output is combined with in-situ observations.'}}
    evidence=source_classification(doc)
    assert {e['type'] for e in evidence} == {'satellite','model','in_situ'}
    assert all(e['field'] == 'summary' and e['origin'] == 'derived' for e in evidence)
    assert not source_classification({'properties':{'summary':'No satellite observations are used.'}})
    assert not source_classification({'properties':{'source':'SST_MED', 'sensor':'unknown'}})
    assert source_classification({'properties':{'data_type':'satellite'}})[0]['origin'] == 'declared'


def test_parent_source_is_context_not_direct():
    from dataskunk.catalogue.extract import parent_source_context
    parent={'id':'product','type':'Collection','description':'This product uses satellite observations.'}
    child={'links':[{'rel':'parent','href':'../product.json'}]}
    context=parent_source_context(child,'https://example.test/a/item.json',{'https://example.test/product.json':parent})
    assert context[0]['type'] == 'satellite' and context[0]['origin'] == 'parent'
    assert not discovery(child).get('sources')
