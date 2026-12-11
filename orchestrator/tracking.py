"""PostgreSQL registry and append-only download events."""
import hashlib
import json
import os
from pathlib import Path

import psycopg2
from psycopg2.extras import Json
from request_config import output_path, read_request


def connect(settings):
    cfg = settings['database']
    dsn = os.environ.get(cfg.get('dsn_env', 'DATASKUNK_DATABASE_DSN'))
    return psycopg2.connect(dsn) if dsn else psycopg2.connect(dbname=cfg['name'], host=cfg.get('host', '/var/run/postgresql'), port=cfg.get('port', 5433))


def schema(conn):
    with conn, conn.cursor() as cur:
        cur.execute('''CREATE TABLE IF NOT EXISTS downloads (
            id BIGSERIAL PRIMARY KEY, name TEXT UNIQUE NOT NULL, dataset TEXT NOT NULL,
            script_path TEXT UNIQUE NOT NULL, output_path TEXT UNIQUE NOT NULL,
            request JSONB NOT NULL, request_hash TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
            request_id TEXT, attempts INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
        cur.execute('''CREATE TABLE IF NOT EXISTS download_events (
            id BIGSERIAL PRIMARY KEY, download_id BIGINT NOT NULL REFERENCES downloads(id),
            state TEXT NOT NULL, details JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
        cur.execute('CREATE INDEX IF NOT EXISTS download_events_item_idx ON download_events(download_id, id)')
        cur.execute('ALTER TABLE downloads ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0')
        cur.execute('ALTER TABLE downloads ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ')


def event(conn, item_id, state, details=None, request_id=None, increment=False):
    with conn, conn.cursor() as cur:
        cur.execute('''UPDATE downloads SET state=%s, updated_at=now(),
            request_id=COALESCE(%s, request_id), attempts=attempts + %s WHERE id=%s''',
            (state, request_id, int(increment), item_id))
        cur.execute('INSERT INTO download_events(download_id,state,details) VALUES (%s,%s,%s)',
                    (item_id, state, Json(details or {})))


def reconcile(conn, settings, project):
    schema(conn)
    files = sorted((project / 'downloads').glob('*.py'))
    seen = set()
    for script in files:
        item = read_request(script)
        output = str(output_path(settings, project, item))
        if output in seen:
            raise ValueError(f'Output collision: {output}')
        seen.add(output)
        fingerprint = hashlib.sha256(json.dumps(item, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        with conn, conn.cursor() as cur:
            cur.execute('SELECT id, request_hash, output_path, state, request_id FROM downloads WHERE script_path=%s FOR UPDATE', (str(script.resolve()),))
            row = cur.fetchone()
            if row:
                if row[1:3] != (fingerprint, output):
                    if row[3] == 'failed' and row[4] is None:
                        cur.execute("UPDATE downloads SET dataset=%s, output_path=%s, request=%s, request_hash=%s, state='pending', updated_at=now() WHERE id=%s", (item['dataset'], output, Json(item['request']), fingerprint, row[0]))
                        cur.execute("INSERT INTO download_events(download_id,state,details) VALUES (%s,'pending',%s)", (row[0], Json({'reason': 'corrected rejected request'})))
                    else:
                        raise ValueError(f'Request changed for {script}; resolve the existing database entry before proceeding')
            else:
                cur.execute('''INSERT INTO downloads(name,dataset,script_path,output_path,request,request_hash)
                    VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',
                    (script.stem, item['dataset'], str(script.resolve()), output, Json(item['request']), fingerprint))
                item_id = cur.fetchone()[0]
                cur.execute("INSERT INTO download_events(download_id,state,details) VALUES (%s,'pending',%s)", (item_id, Json({'reason': 'discovered'})))
                print(f'Registered {script.name}', flush=True)
    with conn, conn.cursor() as cur:
        cur.execute('SELECT name, script_path FROM downloads')
        for name, script_path in cur.fetchall():
            if not Path(script_path).is_file():
                print(f'Warning: registered script missing: {name} ({script_path})', flush=True)
    return len(files)
