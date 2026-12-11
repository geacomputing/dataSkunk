"""Track and resume CDS downloads without resubmitting an existing request."""
# Import json for use in this module.
import json
# Import random for use in this module.
import random
# Import re for use in this module.
import re
# Import sys for use in this module.
import sys
# Import time for use in this module.
import time
# Import datetime, timezone for use in this module.
from datetime import datetime, timezone
# Import Path for use in this module.
from pathlib import Path

# Import cdsapi for use in this module.
import cdsapi
# Import requests for use in this module.
import requests
# Import read_request for use in this module.
from request_config import read_request
# Import connect, event, reconcile for use in this module.
from tracking import connect, event, reconcile

# This legacy single-request entry point uses the same durable registry and
# coordinator lock as the asynchronous workflow. Arguments identify the
# configuration, request definition, and expected output respectively.
config_path, request_path, destination = map(Path, sys.argv[1:])
# Update settings for the current operation.
settings = json.loads(config_path.read_text())
# Update download for the current operation.
download = read_request(request_path)
# Update destination for the current operation.
destination = destination.resolve()
# Update conn for the current operation.
conn = connect(settings)
# Call reconcile to perform this step.
reconcile(conn, settings, config_path.parent)
# Manage these resources and close or commit them on exit.
with conn, conn.cursor() as cur:
    # Execute the database operation within the current transaction.
    cur.execute('SELECT pg_try_advisory_lock(%s)', (492013714,))
    # Check whether not cur.fetchone()[0].
    if not cur.fetchone()[0]:
        # Stop this operation and report the failure to the caller.
        raise SystemExit('Another CDS download is active; retry later')
    # Execute the database operation within the current transaction.
    cur.execute('SELECT id, request_id, state FROM downloads WHERE script_path=%s AND output_path=%s', (str(request_path.resolve()), str(destination)))
    # Update row for the current operation.
    row = cur.fetchone()
    # Check whether not row.
    if not row:
        # Stop this operation and report the failure to the caller.
        raise SystemExit('Download is not registered')
# Update (item_id, remote_id, previous_state) for the current operation.
item_id, remote_id, previous_state = row
# Update log_dir for the current operation.
log_dir = Path(settings['paths']['root']) / settings['paths']['logs']
# Check whether not log_dir.is_absolute().
if not log_dir.is_absolute():
    # Update log_dir for the current operation.
    log_dir = config_path.parent / log_dir
# Call log_dir.mkdir to perform this step.
log_dir.mkdir(parents=True, exist_ok=True)
# Update status_path for the current operation.
status_path = log_dir / f'{destination.stem}.status.json'
# Update status for the current operation.
status = {'dataset': download['dataset'], 'output': str(destination), 'request_id': remote_id, 'history': []}


# Record each transition in PostgreSQL and atomically replace a human-readable
# status snapshot. The database remains the source of truth across restarts.
def update(state, request_id=None, **details):
    # Use the shared module-level state in this function.
    global remote_id
    # Check whether request_id.
    if request_id:
        # Update remote_id for the current operation.
        remote_id = request_id
        # Update status['request_id'] for the current operation.
        status['request_id'] = request_id
    # Persist this state transition in the registry and event history.
    event(conn, item_id, state, details, request_id=request_id, increment=state == 'submitting')
    # Update timestamp for the current operation.
    timestamp = datetime.now(timezone.utc).isoformat()
    # Call status.update to perform this step.
    status.update(state=state, updated_at=timestamp, **details)
    # Call status['history'].append to perform this step.
    status['history'].append({'state': state, 'at': timestamp, **details})
    # Update temporary for the current operation.
    temporary = status_path.with_suffix('.tmp')
    # Call temporary.write_text to perform this step.
    temporary.write_text(json.dumps(status, indent=2) + '\n')
    # Call temporary.replace to perform this step.
    temporary.replace(status_path)
    # Report progress or an error to the console.
    print(f'{request_path.stem}: {state}', flush=True)


# Capture IDs and status changes emitted by cdsapi as early as possible so a
# later run can reconnect to the existing remote job.
def on_info(message, *args, **kwargs):
    # Update message for the current operation.
    message = str(message) % args if args else str(message)
    # Report progress or an error to the console.
    print(message, flush=True)
    # Update match for the current operation.
    match = re.search(r'Request ID is (\S+)', message)
    # Check whether match.
    if match:
        # Call update to perform this step.
        update('submitted', request_id=match.group(1))
    # Update match for the current operation.
    match = re.search(r'status has been updated to (\w+)', message, re.IGNORECASE)
    # Check whether match.
    if match:
        # Update cds_state for the current operation.
        cds_state = match.group(1).lower()
        # Call update to perform this step.
        update({'accepted': 'submitted', 'successful': 'processing_complete'}.get(cds_state, cds_state), cds_state=cds_state)


# This older path permits only one active request; do not interfere with jobs
# that the asynchronous coordinator may still need to reconcile.
with conn, conn.cursor() as cur:
    # Execute the database operation within the current transaction.
    cur.execute("SELECT name FROM downloads WHERE id <> %s AND state IN ('submitted','running','processing_complete','downloading','retry_wait','reconciling','submission_unknown','submitting','retry_exhausted') LIMIT 1", (item_id,))
    # Update active for the current operation.
    active = cur.fetchone()
    # Check whether active.
    if active:
        # Stop this operation and report the failure to the caller.
        raise SystemExit(f'Another CDS request needs reconciliation: {active[0]}')

# Handle failures from the following operations explicitly.
try:
    # Check whether previous_state in ('submitting', 'submission_unknown') and (not remote_id).
    if previous_state in ('submitting', 'submission_unknown') and not remote_id:
        # Stop this operation and report the failure to the caller.
        raise RuntimeError('Submission outcome is unknown: inspect CDS requests before retrying')
    # Check whether previous_state in ('failed', 'rejected', 'dismissed', 'deleted', 'retry_exhausted').
    if previous_state in ('failed', 'rejected', 'dismissed', 'deleted', 'retry_exhausted'):
        # Stop this operation and report the failure to the caller.
        raise RuntimeError('Previous request failed: inspect CDS before retrying')
    # Call update to perform this step.
    update('started')
    # Update client for the current operation.
    client = cdsapi.Client(info_callback=on_info, wait_until_complete=False, retry_max=1)
    # Reconnect when an ID exists; otherwise submit exactly once.
    if remote_id:
        # Call update to perform this step.
        update('reconciling')
        # Update remote for the current operation.
        remote = client.client.get_remote(remote_id)
    else:
        # Call update to perform this step.
        update('submitting')
        # Update remote for the current operation.
        remote = client.retrieve(download['dataset'], download['request'])
        # Check whether not remote_id.
        if not remote_id:
            # Call update to perform this step.
            update('submitted', request_id=remote.request_id)
    # Retry transient retrieval failures with capped exponential backoff and
    # jitter; terminal failures are recorded below for manual investigation.
    retries = settings['cds']
    # Process each attempt in turn.
    for attempt in range(int(retries['max_retries']) + 1):
        # Handle failures from the following operations explicitly.
        try:
            # Update result for the current operation.
            result = remote.get_results()
            # Call update to perform this step.
            update('downloading')
            # Call destination.parent.mkdir to perform this step.
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Call result.download to perform this step.
            result.download(str(destination))
            # Call update to perform this step.
            update('completed')
            # Leave the current loop.
            break
        except (requests.ConnectionError, requests.Timeout) as error:
            # Check whether attempt >= int(retries['max_retries']).
            if attempt >= int(retries['max_retries']):
                # Stop this operation and report the failure to the caller.
                raise
            # Update delay for the current operation.
            delay = min(float(retries['retry_max_seconds']), float(retries['retry_initial_seconds']) * 2 ** attempt)
            # Update delay for the current operation.
            delay *= random.uniform(0.8, 1.0)
            # Call update to perform this step.
            update('retry_wait', retry=attempt + 1, delay_seconds=round(delay, 1), error=str(error))
            # Call time.sleep to perform this step.
            time.sleep(delay)
except Exception as error:
    # A missing request ID after submission means the server may have accepted it.
    state = ('submission_unknown' if not remote_id and (previous_state in ('submitting', 'submission_unknown') or status.get('state') == 'submitting') else 'retry_exhausted' if isinstance(error, (requests.ConnectionError, requests.Timeout)) and remote_id else 'failed')
    # Call update to perform this step.
    update(state, error=str(error))
    # Stop this operation and report the failure to the caller.
    raise
finally:
    # Call conn.close to perform this step.
    conn.close()
