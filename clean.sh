#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

# Use the project's conda environment when psycopg2 is not available here.
if python3 -c 'import psycopg2, cdsapi' 2>/dev/null; then
    python_cmd=(python3)
elif command -v conda >/dev/null 2>&1; then
    python_cmd=(conda run --no-capture-output -n dataskunk python)
else
    echo 'Install psycopg2 and cdsapi or activate the dataskunk conda environment.' >&2
    exit 1
fi

"${python_cmd[@]}" - <<'PY'
import json
import os
import shutil
import stat
from pathlib import Path

import psycopg2
from psycopg2 import sql

project = Path.cwd()
settings = json.loads((project / 'config.json').read_text())
paths = settings['paths']
root = Path(paths['root'])
if not root.is_absolute():
    root = project / root
root = root.resolve()
# Remove only the fixed directory before the first template field.
parts = Path(paths['output']).parts
fixed = []
for part in parts:
    if '{' in part or '}' in part:
        break
    fixed.append(part)
if not fixed:
    raise SystemExit('Output template must have a fixed directory before its placeholders.')
output = root.joinpath(*fixed)
if output.is_symlink() or output.resolve() in (Path('/'), root, project):
    raise SystemExit(f'Unsafe output directory: {output}')

cfg = settings['database']
dsn = os.environ.get(cfg.get('dsn_env', 'DATASKUNK_DATABASE_DSN'))
conn = (psycopg2.connect(dsn) if dsn else psycopg2.connect(
    dbname=cfg['name'], host=cfg.get('host', '/var/run/postgresql'),
    port=cfg.get('port', 5433)))
with conn:
    with conn.cursor() as cur:
        cur.execute("SELECT current_database()")
        if cur.fetchone()[0] != cfg['name']:
            raise SystemExit('Connected database does not match config.json.')
        cur.execute("""SELECT schemaname, tablename FROM pg_tables
                       WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
                       AND schemaname NOT LIKE 'pg_toast%'
                       AND schemaname NOT LIKE 'pg_temp_%'""")
        tables = cur.fetchall()
        if tables:
            cur.execute(sql.SQL('TRUNCATE TABLE {} RESTART IDENTITY').format(
                sql.SQL(', ').join(sql.Identifier(*table) for table in tables)))
conn.close()
print(f'Emptied database {cfg["name"]}.', flush=True)

def make_writable_and_retry(func, path, exc_info):
    os.chmod(path, os.stat(path, follow_symlinks=False).st_mode | stat.S_IWUSR | stat.S_IXUSR)
    func(path)

logs = root / paths['logs']
if logs.is_symlink() or logs.resolve() in (Path('/'), root, project):
    raise SystemExit(f'Unsafe logs directory: {logs}')
for directory in (output, logs):
    if directory.exists():
        shutil.rmtree(directory, onerror=make_writable_and_retry)
    print(f'Removed {directory}.', flush=True)

# Enumerate the account's active jobs directly, including jobs absent from the
# database. Collect every page before deleting so pagination cannot skip jobs.
import cdsapi
client = cdsapi.Client(wait_until_complete=False, retry_max=1).client
ids = set()
for status in ('accepted', 'running'):
    page = client.get_jobs(status=status)
    while page is not None:
        ids.update(page.request_ids)
        page = page.next
errors = []
for request_id in sorted(ids):
    try:
        client.delete(request_id)
        print(f'Cancelled CDS request {request_id}.', flush=True)
    except Exception as exc:
        errors.append((request_id, str(exc)))
        print(f'Could not cancel {request_id}: {exc}', flush=True)
if errors:
    raise SystemExit(f'Failed to cancel {len(errors)} CDS request(s).')
print(f'Cancelled {len(ids)} active CDS request(s).', flush=True)
PY
