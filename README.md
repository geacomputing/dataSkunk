# Asynchronous CDS downloads

![Animated dataSkunk mascot](../icon/skunk_complete.gif)

With the `dataskunk` environment active, run from the project directory:

```bash
python orchestrator/run_downloads.py
```

The Python coordinator registers request scripts, submits requests up to the configured limit, and checks CDS every 60 seconds. It downloads completed results and submits pending requests as slots become available. Stop it with Ctrl+C; it resumes from the database on restart. Use `--interval 30` to change the polling interval, or `./run.sh` to run it in the background (log: `monitor.log`). New scripts are registered on the next start.

For a single check without submitting new requests, use `python orchestrator/async_downloads.py check`. The commands `check --watch`, `submit NAME`, and `sync` are also available. The database retains states and CDS request IDs between runs; old `.submitted` files are no longer used.

The `cds.max_active_requests` limit includes active requests and submissions with an unknown outcome. It is configured as 10, but [ECMWF recommends sequential submissions](https://forum.ecmwf.int/t/data-stores-service-protection-measures-affecting-data-downloads-and-account-access-cds-ads-ewds-ecds/15481); concurrent requests may result in account restrictions. The documented limit for ERA5 single-levels is 120,000 fields per request, subject to change; the download size in bytes is not estimated. See the [CDS documentation](https://confluence.ecmwf.int/spaces/CKB/pages/174856258/Climate%2BData%2BStore%2BCDS%2Bdocumentation).

Requests with an unknown submission outcome are not automatically resubmitted. The monitor retries connection errors and timeouts with backoff and a configurable maximum. Terminal errors and exhausted retries require manual review. Modified scripts and shared output paths are blocked to prevent collisions.

```sql
SELECT name, state, request_id, attempts FROM downloads;
SELECT d.name, e.state, e.created_at, e.details FROM download_events e JOIN downloads d ON d.id=e.download_id ORDER BY d.name, e.created_at DESC, e.id DESC;
```
