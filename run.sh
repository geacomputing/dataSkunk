#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if ! python -c 'import cdsapi, psycopg2' >/dev/null 2>&1; then
    echo 'Activate the dataskunk conda environment first.' >&2
    exit 1
fi

nohup python -u orchestrator/run_downloads.py "$@" > monitor.log 2>&1 < /dev/null &
echo "Background workflow started (PID $!, log: monitor.log)."
