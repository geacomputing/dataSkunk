"""Register and submit requests; monitor them with async_downloads.py check."""
import json
import os
import sys
from pathlib import Path
from tracking import connect, reconcile

project = Path(__file__).resolve().parent.parent
settings = json.loads((project / 'config.json').read_text())
conn = connect(settings)
try:
    reconcile(conn, settings, project)
finally:
    conn.close()
# Submission is serialized, but CDS requests continue concurrently afterwards.
os.execvp('snakemake', ['snakemake', '--snakefile', str(project / 'orchestrator' / 'Snakefile.download'), '--cores', '1', '--jobs', '1', *sys.argv[1:]])
