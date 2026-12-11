"""Submit CDS requests quickly and reconcile them in a separate process."""
# Import argparse for use in this module.
import argparse
# Import json for use in this module.
import json
# Import random for use in this module.
import random
# Import sys for use in this module.
import sys
# Import time for use in this module.
import time
# Import Path for use in this module.
from pathlib import Path

# Import cdsapi for use in this module.
import cdsapi
# Import requests for use in this module.
import requests
# Import connect, event, reconcile for use in this module.
from tracking import connect, event, reconcile

# Update PROJECT for the current operation.
PROJECT = Path(__file__).resolve().parent.parent
# Update SETTINGS for the current operation.
SETTINGS = json.loads((PROJECT / 'config.json').read_text())
# Update LOCK for the current operation.
LOCK = 492013714
# These states reserve capacity, including ambiguous submissions and exhausted
# retries: the remote request may still exist even when we cannot poll it.
ACTIVE = ('submitting', 'submission_unknown', 'submitted', 'running', 'processing_complete', 'downloading', 'retry_wait', 'reconciling', 'retry_exhausted')


def acquire(conn):
    # A session-level PostgreSQL lock serializes coordinators across processes.
    with conn, conn.cursor() as cur:
        # Execute the database operation within the current transaction.
        cur.execute('SELECT pg_try_advisory_lock(%s)', (LOCK,))
        # Check whether not cur.fetchone()[0].
        if not cur.fetchone()[0]:
            # Stop this operation and report the failure to the caller.
            raise RuntimeError('Another CDS coordinator is active; retry later')


def client():
    # Return the result to the caller.
    return cdsapi.Client(wait_until_complete=False, retry_max=1)


def submit(conn, name):
    # Only pending rows may be submitted. Count uncertain requests as active to
    # avoid exceeding the configured limit or accidentally duplicating work.
    with conn, conn.cursor() as cur:
        # Execute the database operation within the current transaction.
        cur.execute('SELECT id,dataset,request,state,request_id,output_path FROM downloads WHERE name=%s', (name,))
        # Update row for the current operation.
        row = cur.fetchone()
        # Check whether not row.
        if not row:
            # Stop this operation and report the failure to the caller.
            raise ValueError(f'Unknown download {name}')
        # Update (ident, dataset, request, state, remote_id, output) for the current operation.
        ident, dataset, request, state, remote_id, output = row
        # Check whether state != 'pending'.
        if state != 'pending':
            # Report progress or an error to the console.
            print(f'{name}: already {state}; skipping')
            # Return the result to the caller.
            return
        # Execute the database operation within the current transaction.
        cur.execute('SELECT count(*) FROM downloads WHERE state = ANY(%s)', (list(ACTIVE),))
        # Check whether cur.fetchone()[0] >= int(SETTINGS['cds']['max_active_requests']).
        if cur.fetchone()[0] >= int(SETTINGS['cds']['max_active_requests']):
            # Stop this operation and report the failure to the caller.
            raise RuntimeError('CDS active request limit reached')
    # Check whether Path(output).exists().
    if Path(output).exists():
        # Stop this operation and report the failure to the caller.
        raise RuntimeError(f'Output already exists: {output}')
    # Persist this state transition in the registry and event history.
    event(conn, ident, 'started')
    # Record the attempt before making the network call. A crash or timeout
    # after this point must not trigger an automatic duplicate submission.
    event(conn, ident, 'submitting', increment=True)
    # Handle failures from the following operations explicitly.
    try:
        # Update remote for the current operation.
        remote = client().retrieve(dataset, request)
    except requests.HTTPError as exc:
        # Update code for the current operation.
        code = exc.response.status_code if exc.response is not None else None
        # Update state for the current operation.
        state = 'failed' if code is not None and 400 <= code < 500 and code not in (408, 429) else 'submission_unknown'
        # Persist this state transition in the registry and event history.
        event(conn, ident, state, {'error': str(exc), 'http_status': code})
        # Stop this operation and report the failure to the caller.
        raise
    except Exception as exc:
        # Persist this state transition in the registry and event history.
        event(conn, ident, 'submission_unknown', {'error': str(exc)})
        # Stop this operation and report the failure to the caller.
        raise
    # Persist this state transition in the registry and event history.
    event(conn, ident, 'submitted', request_id=remote.request_id)
    # Report progress or an error to the console.
    print(f'{name}: submitted {remote.request_id}', flush=True)


def poll(conn):
    # Poll only known remote IDs whose retry delay has elapsed.
    with conn, conn.cursor() as cur:
        # Execute the database operation within the current transaction.
        cur.execute("SELECT id,name,request_id,state,output_path FROM downloads WHERE state = ANY(%s) AND request_id IS NOT NULL AND (next_retry_at IS NULL OR next_retry_at <= now()) ORDER BY id", ([state for state in ACTIVE if state != 'retry_exhausted'],))
        # Update rows for the current operation.
        rows = cur.fetchall()
    # Process each (ident, name, request_id, state, output) in turn.
    for ident, name, request_id, state, output in rows:
        # Handle failures from the following operations explicitly.
        try:
            # Update remote for the current operation.
            remote = client().client.get_remote(request_id)
            # Update status for the current operation.
            status = remote.status
            # Check whether status in ('accepted', 'running').
            if status in ('accepted', 'running'):
                # Update mapped for the current operation.
                mapped = 'submitted' if status == 'accepted' else 'running'
                # Check whether state != mapped.
                if state != mapped:
                    # Persist this state transition in the registry and event history.
                    event(conn, ident, mapped, {'cds_state': status})
            elif status == 'successful':
                # Persist this state transition in the registry and event history.
                event(conn, ident, 'downloading')
                # Update target for the current operation.
                target = Path(output)
                # Call target.parent.mkdir to perform this step.
                target.parent.mkdir(parents=True, exist_ok=True)
                # Check whether target.exists().
                if target.exists():
                    # Stop this operation and report the failure to the caller.
                    raise FileExistsError(f'Output already exists: {target}')
                # Publish only a complete download; a failed transfer stays
                # separate from the final destination.
                partial = target.with_name(target.name + '.partial')
                # Call remote.get_results().download to perform this step.
                remote.get_results().download(str(partial))
                # Call partial.replace to perform this step.
                partial.replace(target)
                # Persist this state transition in the registry and event history.
                event(conn, ident, 'completed')
            elif status in ('failed', 'rejected', 'dismissed', 'deleted'):
                # Persist this state transition in the registry and event history.
                event(conn, ident, 'failed', {'cds_state': status})
            else:
                # Persist this state transition in the registry and event history.
                event(conn, ident, 'failed', {'error': f'Unknown CDS state: {status}'})
            # Manage these resources and close or commit them on exit.
            with conn, conn.cursor() as cur:
                # Execute the database operation within the current transaction.
                cur.execute('UPDATE downloads SET retry_count=0, next_retry_at=NULL WHERE id=%s', (ident,))
            # Report progress or an error to the console.
            print(f'{name}: {status}', flush=True)
        except (requests.ConnectionError, requests.Timeout) as exc:
            # Manage these resources and close or commit them on exit.
            with conn, conn.cursor() as cur:
                # Execute the database operation within the current transaction.
                cur.execute('SELECT retry_count FROM downloads WHERE id=%s', (ident,))
                # Update count for the current operation.
                count = cur.fetchone()[0] + 1
                # Update delay for the current operation.
                delay = min(SETTINGS['cds']['retry_max_seconds'], SETTINGS['cds']['retry_initial_seconds'] * 2 ** (count - 1)) * random.uniform(.8, 1)
                # Execute the database operation within the current transaction.
                cur.execute("UPDATE downloads SET retry_count=%s, next_retry_at=now()+(%s * interval '1 second') WHERE id=%s", (count, delay, ident))
            # Backoff is persisted, so restarts do not reset the retry schedule.
            next_state = 'retry_exhausted' if count > SETTINGS['cds']['max_retries'] else 'retry_wait'
            # Persist this state transition in the registry and event history.
            event(conn, ident, next_state, {'retry': count, 'delay_seconds': round(delay, 1), 'error': str(exc)})
            # Report progress or an error to the console.
            print(f'{name}: {next_state}', flush=True)
        except Exception as exc:
            # Persist this state transition in the registry and event history.
            event(conn, ident, 'failed', {'error': str(exc)})
            # Report progress or an error to the console.
            print(f'{name}: failed: {exc}', file=sys.stderr, flush=True)


def submit_pending(conn):
    """Fill available CDS slots in deterministic order."""
    # Manage these resources and close or commit them on exit.
    with conn, conn.cursor() as cur:
        # Execute the database operation within the current transaction.
        cur.execute('SELECT count(*) FROM downloads WHERE state = ANY(%s)', (list(ACTIVE),))
        # Update slots for the current operation.
        slots = max(0, int(SETTINGS['cds']['max_active_requests']) - cur.fetchone()[0])
        # Execute the database operation within the current transaction.
        cur.execute("SELECT name FROM downloads WHERE state='pending' ORDER BY name LIMIT %s", (slots,))
        # Update names for the current operation.
        names = [row[0] for row in cur.fetchall()]
    # Submissions are sequential, while accepted CDS jobs run concurrently.
    for name in names:
        # Handle failures from the following operations explicitly.
        try:
            # Submit this pending request through the coordinator.
            submit(conn, name)
        except Exception as exc:
            # Report progress or an error to the console.
            print(f'{name}: submission failed: {exc}', file=sys.stderr, flush=True)
            # Manage these resources and close or commit them on exit.
            with conn, conn.cursor() as cur:
                # Execute the database operation within the current transaction.
                cur.execute('SELECT state FROM downloads WHERE name=%s', (name,))
                # A pre-submission failure cannot make progress on retry; stop
                # instead of repeatedly logging the same error forever.
                if cur.fetchone()[0] == 'pending':
                    # Stop this operation and report the failure to the caller.
                    raise


def main():
    # Update parser for the current operation.
    parser = argparse.ArgumentParser()
    # Update sub for the current operation.
    sub = parser.add_subparsers(dest='command', required=True)
    # Update submit_parser for the current operation.
    submit_parser = sub.add_parser('submit')
    # Call submit_parser.add_argument to perform this step.
    submit_parser.add_argument('name')
    # Update check for the current operation.
    check = sub.add_parser('check')
    # Call check.add_argument to perform this step.
    check.add_argument('--watch', action='store_true')
    # Call check.add_argument to perform this step.
    check.add_argument('--interval', type=int, default=60)
    # Update run for the current operation.
    run = sub.add_parser('run', help='Submit pending requests and monitor them')
    # Call run.add_argument to perform this step.
    run.add_argument('--interval', type=int, default=60)
    # Call sub.add_parser to perform this step.
    sub.add_parser('sync')
    # Update args for the current operation.
    args = parser.parse_args()
    # Update conn for the current operation.
    conn = connect(SETTINGS)
    # Handle failures from the following operations explicitly.
    try:
        # Call acquire to perform this step.
        acquire(conn)
        # Call reconcile to perform this step.
        reconcile(conn, SETTINGS, PROJECT)
        # Check whether args.command == 'submit'.
        if args.command == 'submit':
            # Submit this pending request through the coordinator.
            submit(conn, args.name)
        elif args.command in ('check', 'run'):
            # Check whether args.interval < 1.
            if args.interval < 1:
                # Stop this operation and report the failure to the caller.
                raise ValueError('Interval must be positive')
            # Repeat this cycle while the condition holds.
            while True:
                # Check known remote jobs and process their current status.
                poll(conn)
                # Check whether args.command == 'run'.
                if args.command == 'run':
                    # Call submit_pending to perform this step.
                    submit_pending(conn)
                # Check whether args.command == 'check' and (not args.watch).
                if args.command == 'check' and not args.watch:
                    # Leave the current loop.
                    break
                # Release the lock while idle so one-shot commands can run.
                with conn, conn.cursor() as cur:
                    # Execute the database operation within the current transaction.
                    cur.execute('SELECT pg_advisory_unlock(%s)', (LOCK,))
                # Call time.sleep to perform this step.
                time.sleep(args.interval)
                # Call acquire to perform this step.
                acquire(conn)
    finally:
        # Call conn.close to perform this step.
        conn.close()


# Check whether __name__ == '__main__'.
if __name__ == '__main__':
    # Call main to perform this step.
    main()
