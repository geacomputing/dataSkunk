"""PostgreSQL registry and append-only download events."""
# Import hashlib for use in this module.
import hashlib
# Import json for use in this module.
import json
# Import os for use in this module.
import os
# Import Path for use in this module.
from pathlib import Path

# Import psycopg2 for use in this module.
import psycopg2
# Import Json for use in this module.
from psycopg2.extras import Json
# Import output_path, read_request for use in this module.
from request_config import output_path, read_request


def connect(settings):
    # A DSN from the environment takes precedence over local connection settings.
    cfg = settings['database']
    # Update dsn for the current operation.
    dsn = os.environ.get(cfg.get('dsn_env', 'DATASKUNK_DATABASE_DSN'))
    # Return the result to the caller.
    return psycopg2.connect(dsn) if dsn else psycopg2.connect(dbname=cfg['name'], host=cfg.get('host', '/var/run/postgresql'), port=cfg.get('port', 5433))


def schema(conn):
    # Keep the registry and its event history available on first use; the
    # ALTER statements also upgrade databases created by earlier versions.
    with conn, conn.cursor() as cur:
        # Execute the database operation within the current transaction.
        cur.execute('''CREATE TABLE IF NOT EXISTS downloads (
            id BIGSERIAL PRIMARY KEY, name TEXT UNIQUE NOT NULL, dataset TEXT NOT NULL,
            script_path TEXT UNIQUE NOT NULL, output_path TEXT UNIQUE NOT NULL,
            request JSONB NOT NULL, request_hash TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
            request_id TEXT, attempts INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
        # Execute the database operation within the current transaction.
        cur.execute('''CREATE TABLE IF NOT EXISTS download_events (
            id BIGSERIAL PRIMARY KEY, download_id BIGINT NOT NULL REFERENCES downloads(id),
            state TEXT NOT NULL, details JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now())''')
        # Execute the database operation within the current transaction.
        cur.execute('CREATE INDEX IF NOT EXISTS download_events_item_idx ON download_events(download_id, id)')
        # Execute the database operation within the current transaction.
        cur.execute('ALTER TABLE downloads ADD COLUMN IF NOT EXISTS retry_count INTEGER NOT NULL DEFAULT 0')
        # Execute the database operation within the current transaction.
        cur.execute('ALTER TABLE downloads ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ')


def event(conn, item_id, state, details=None, request_id=None, increment=False):
    # Commit the current state and its audit event in the same transaction.
    # Preserve the remote ID unless a new one is explicitly supplied.
    with conn, conn.cursor() as cur:
        # Execute the database operation within the current transaction.
        cur.execute('''UPDATE downloads SET state=%s, updated_at=now(),
            request_id=COALESCE(%s, request_id), attempts=attempts + %s WHERE id=%s''',
            (state, request_id, int(increment), item_id))
        # Execute the database operation within the current transaction.
        cur.execute('INSERT INTO download_events(download_id,state,details) VALUES (%s,%s,%s)',
                    (item_id, state, Json(details or {})))


def reconcile(conn, settings, project):
    # Call schema to perform this step.
    schema(conn)
    # Scripts are the desired request definitions; the database is the durable
    # record of what has been submitted and must never be silently replaced.
    files = sorted((project / 'downloads').glob('*.py'))
    # Update seen for the current operation.
    seen = set()
    # Process each script in turn.
    for script in files:
        # Update item for the current operation.
        item = read_request(script)
        # Update output for the current operation.
        output = str(output_path(settings, project, item))
        # Check whether output in seen.
        if output in seen:
            # Stop this operation and report the failure to the caller.
            raise ValueError(f'Output collision: {output}')
        # Call seen.add to perform this step.
        seen.add(output)
        # Canonical JSON makes the fingerprint independent of dictionary order.
        fingerprint = hashlib.sha256(json.dumps(item, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        # Manage these resources and close or commit them on exit.
        with conn, conn.cursor() as cur:
            # Execute the database operation within the current transaction.
            cur.execute('SELECT id, request_hash, output_path, state, request_id FROM downloads WHERE script_path=%s FOR UPDATE', (str(script.resolve()),))
            # Update row for the current operation.
            row = cur.fetchone()
            # Check whether row.
            if row:
                # Check whether row[1:3] != (fingerprint, output).
                if row[1:3] != (fingerprint, output):
                    # A rejected request without a remote ID can be corrected;
                    # every other change needs manual reconciliation.
                    if row[3] == 'failed' and row[4] is None:
                        # Execute the database operation within the current transaction.
                        cur.execute("UPDATE downloads SET dataset=%s, output_path=%s, request=%s, request_hash=%s, state='pending', updated_at=now() WHERE id=%s", (item['dataset'], output, Json(item['request']), fingerprint, row[0]))
                        # Execute the database operation within the current transaction.
                        cur.execute("INSERT INTO download_events(download_id,state,details) VALUES (%s,'pending',%s)", (row[0], Json({'reason': 'corrected rejected request'})))
                    else:
                        # Stop this operation and report the failure to the caller.
                        raise ValueError(f'Request changed for {script}; resolve the existing database entry before proceeding')
            else:
                # Execute the database operation within the current transaction.
                cur.execute('''INSERT INTO downloads(name,dataset,script_path,output_path,request,request_hash)
                    VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',
                    (script.stem, item['dataset'], str(script.resolve()), output, Json(item['request']), fingerprint))
                # Update item_id for the current operation.
                item_id = cur.fetchone()[0]
                # Execute the database operation within the current transaction.
                cur.execute("INSERT INTO download_events(download_id,state,details) VALUES (%s,'pending',%s)", (item_id, Json({'reason': 'discovered'})))
                # Report progress or an error to the console.
                print(f'Registered {script.name}', flush=True)
    # Manage these resources and close or commit them on exit.
    with conn, conn.cursor() as cur:
        # Missing scripts remain registered so their remote jobs are not lost.
        cur.execute('SELECT name, script_path FROM downloads')
        # Process each (name, script_path) in turn.
        for name, script_path in cur.fetchall():
            # Check whether not Path(script_path).is_file().
            if not Path(script_path).is_file():
                # Report progress or an error to the console.
                print(f'Warning: registered script missing: {name} ({script_path})', flush=True)
    # Return the result to the caller.
    return len(files)
