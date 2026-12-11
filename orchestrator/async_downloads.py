"""Submit CDS requests quickly and reconcile them in a separate process."""
import argparse
import json
import random
import sys
import time
from pathlib import Path

import cdsapi
import requests
from tracking import connect, event, reconcile

PROJECT = Path(__file__).resolve().parent.parent
SETTINGS = json.loads((PROJECT / 'config.json').read_text())
LOCK = 492013714
ACTIVE = ('submitting', 'submission_unknown', 'submitted', 'running', 'processing_complete', 'downloading', 'retry_wait', 'reconciling', 'retry_exhausted')


def acquire(conn):
    with conn, conn.cursor() as cur:
        cur.execute('SELECT pg_try_advisory_lock(%s)', (LOCK,))
        if not cur.fetchone()[0]:
            raise RuntimeError('Another CDS coordinator is active; retry later')


def client():
    return cdsapi.Client(wait_until_complete=False, retry_max=1)


def submit(conn, name):
    with conn, conn.cursor() as cur:
        cur.execute('SELECT id,dataset,request,state,request_id,output_path FROM downloads WHERE name=%s', (name,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f'Unknown download {name}')
        ident, dataset, request, state, remote_id, output = row
        if state != 'pending':
            print(f'{name}: already {state}; skipping')
            return
        cur.execute('SELECT count(*) FROM downloads WHERE state = ANY(%s)', (list(ACTIVE),))
        if cur.fetchone()[0] >= int(SETTINGS['cds']['max_active_requests']):
            raise RuntimeError('CDS active request limit reached')
    if Path(output).exists():
        raise RuntimeError(f'Output already exists: {output}')
    event(conn, ident, 'started')
    event(conn, ident, 'submitting', increment=True)
    try:
        remote = client().retrieve(dataset, request)
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else None
        state = 'failed' if code is not None and 400 <= code < 500 and code not in (408, 429) else 'submission_unknown'
        event(conn, ident, state, {'error': str(exc), 'http_status': code})
        raise
    except Exception as exc:
        event(conn, ident, 'submission_unknown', {'error': str(exc)})
        raise
    event(conn, ident, 'submitted', request_id=remote.request_id)
    print(f'{name}: submitted {remote.request_id}', flush=True)


def poll(conn):
    with conn, conn.cursor() as cur:
        cur.execute("SELECT id,name,request_id,state,output_path FROM downloads WHERE state = ANY(%s) AND request_id IS NOT NULL AND (next_retry_at IS NULL OR next_retry_at <= now()) ORDER BY id", ([state for state in ACTIVE if state != 'retry_exhausted'],))
        rows = cur.fetchall()
    for ident, name, request_id, state, output in rows:
        try:
            remote = client().client.get_remote(request_id)
            status = remote.status
            if status in ('accepted', 'running'):
                mapped = 'submitted' if status == 'accepted' else 'running'
                if state != mapped:
                    event(conn, ident, mapped, {'cds_state': status})
            elif status == 'successful':
                event(conn, ident, 'downloading')
                target = Path(output)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    raise FileExistsError(f'Output already exists: {target}')
                partial = target.with_name(target.name + '.partial')
                remote.get_results().download(str(partial))
                partial.replace(target)
                event(conn, ident, 'completed')
            elif status in ('failed', 'rejected', 'dismissed', 'deleted'):
                event(conn, ident, 'failed', {'cds_state': status})
            else:
                event(conn, ident, 'failed', {'error': f'Unknown CDS state: {status}'})
            with conn, conn.cursor() as cur:
                cur.execute('UPDATE downloads SET retry_count=0, next_retry_at=NULL WHERE id=%s', (ident,))
            print(f'{name}: {status}', flush=True)
        except (requests.ConnectionError, requests.Timeout) as exc:
            with conn, conn.cursor() as cur:
                cur.execute('SELECT retry_count FROM downloads WHERE id=%s', (ident,))
                count = cur.fetchone()[0] + 1
                delay = min(SETTINGS['cds']['retry_max_seconds'], SETTINGS['cds']['retry_initial_seconds'] * 2 ** (count - 1)) * random.uniform(.8, 1)
                cur.execute("UPDATE downloads SET retry_count=%s, next_retry_at=now()+(%s * interval '1 second') WHERE id=%s", (count, delay, ident))
            next_state = 'retry_exhausted' if count > SETTINGS['cds']['max_retries'] else 'retry_wait'
            event(conn, ident, next_state, {'retry': count, 'delay_seconds': round(delay, 1), 'error': str(exc)})
            print(f'{name}: {next_state}', flush=True)
        except Exception as exc:
            event(conn, ident, 'failed', {'error': str(exc)})
            print(f'{name}: failed: {exc}', file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    submit_parser = sub.add_parser('submit')
    submit_parser.add_argument('name')
    check = sub.add_parser('check')
    check.add_argument('--watch', action='store_true')
    check.add_argument('--interval', type=int, default=60)
    sub.add_parser('sync')
    args = parser.parse_args()
    conn = connect(SETTINGS)
    try:
        acquire(conn)
        reconcile(conn, SETTINGS, PROJECT)
        if args.command == 'submit':
            submit(conn, args.name)
        elif args.command == 'check':
            if args.interval < 1:
                raise ValueError('Interval must be positive')
            while True:
                poll(conn)
                if not args.watch:
                    break
                with conn, conn.cursor() as cur:
                    cur.execute('SELECT pg_advisory_unlock(%s)', (LOCK,))
                time.sleep(args.interval)
                acquire(conn)
    finally:
        conn.close()


if __name__ == '__main__':
    main()
