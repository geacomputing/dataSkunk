"""Track and resume CDS downloads without resubmitting an existing request."""
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cdsapi
import requests
from request_config import read_request
from tracking import connect, event, reconcile

config_path, request_path, destination = map(Path, sys.argv[1:])
settings = json.loads(config_path.read_text())
download = read_request(request_path)
destination = destination.resolve()
conn = connect(settings)
reconcile(conn, settings, config_path.parent)
with conn, conn.cursor() as cur:
    cur.execute('SELECT pg_try_advisory_lock(%s)', (492013714,))
    if not cur.fetchone()[0]:
        raise SystemExit('Another CDS download is active; retry later')
    cur.execute('SELECT id, request_id, state FROM downloads WHERE script_path=%s AND output_path=%s', (str(request_path.resolve()), str(destination)))
    row = cur.fetchone()
    if not row:
        raise SystemExit('Download is not registered')
item_id, remote_id, previous_state = row
log_dir = Path(settings['paths']['root']) / settings['paths']['logs']
if not log_dir.is_absolute():
    log_dir = config_path.parent / log_dir
log_dir.mkdir(parents=True, exist_ok=True)
status_path = log_dir / f'{destination.stem}.status.json'
status = {'dataset': download['dataset'], 'output': str(destination), 'request_id': remote_id, 'history': []}


def update(state, request_id=None, **details):
    global remote_id
    if request_id:
        remote_id = request_id
        status['request_id'] = request_id
    event(conn, item_id, state, details, request_id=request_id, increment=state == 'submitting')
    timestamp = datetime.now(timezone.utc).isoformat()
    status.update(state=state, updated_at=timestamp, **details)
    status['history'].append({'state': state, 'at': timestamp, **details})
    temporary = status_path.with_suffix('.tmp')
    temporary.write_text(json.dumps(status, indent=2) + '\n')
    temporary.replace(status_path)
    print(f'{request_path.stem}: {state}', flush=True)


def on_info(message, *args, **kwargs):
    message = str(message) % args if args else str(message)
    print(message, flush=True)
    match = re.search(r'Request ID is (\S+)', message)
    if match:
        update('submitted', request_id=match.group(1))
    match = re.search(r'status has been updated to (\w+)', message, re.IGNORECASE)
    if match:
        cds_state = match.group(1).lower()
        update({'accepted': 'submitted', 'successful': 'processing_complete'}.get(cds_state, cds_state), cds_state=cds_state)


with conn, conn.cursor() as cur:
    cur.execute("SELECT name FROM downloads WHERE id <> %s AND state IN ('submitted','running','processing_complete','downloading','retry_wait','reconciling','submission_unknown','submitting','retry_exhausted') LIMIT 1", (item_id,))
    active = cur.fetchone()
    if active:
        raise SystemExit(f'Another CDS request needs reconciliation: {active[0]}')

try:
    if previous_state in ('submitting', 'submission_unknown') and not remote_id:
        raise RuntimeError('Submission outcome is unknown: inspect CDS requests before retrying')
    if previous_state in ('failed', 'rejected', 'dismissed', 'deleted', 'retry_exhausted'):
        raise RuntimeError('Previous request failed: inspect CDS before retrying')
    update('started')
    client = cdsapi.Client(info_callback=on_info, wait_until_complete=False, retry_max=1)
    if remote_id:
        update('reconciling')
        remote = client.client.get_remote(remote_id)
    else:
        update('submitting')
        remote = client.retrieve(download['dataset'], download['request'])
        if not remote_id:
            update('submitted', request_id=remote.request_id)
    retries = settings['cds']
    for attempt in range(int(retries['max_retries']) + 1):
        try:
            result = remote.get_results()
            update('downloading')
            destination.parent.mkdir(parents=True, exist_ok=True)
            result.download(str(destination))
            update('completed')
            break
        except (requests.ConnectionError, requests.Timeout) as error:
            if attempt >= int(retries['max_retries']):
                raise
            delay = min(float(retries['retry_max_seconds']), float(retries['retry_initial_seconds']) * 2 ** attempt)
            delay *= random.uniform(0.8, 1.0)
            update('retry_wait', retry=attempt + 1, delay_seconds=round(delay, 1), error=str(error))
            time.sleep(delay)
except Exception as error:
    # A missing request ID after submission means the server may have accepted it.
    state = ('submission_unknown' if not remote_id and (previous_state in ('submitting', 'submission_unknown') or status.get('state') == 'submitting') else 'retry_exhausted' if isinstance(error, (requests.ConnectionError, requests.Timeout)) and remote_id else 'failed')
    update(state, error=str(error))
    raise
finally:
    conn.close()
