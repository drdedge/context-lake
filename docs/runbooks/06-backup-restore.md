# Runbook 06: Backup and restore

## What is backed up

This runbook is for SQLite, the default. On PostgreSQL, use `pg_dump` or your provider's backups ([runbook 09](09-change-database.md)).

Two SQLite files live under `/app/data` (derived from `CONTEXT_LAKE_DB`):

| File | Purpose |
|---|---|
| `lake.sqlite3` | main store: entities, claims, personal memories, change sets, curation suggestions, tokens |
| `lake.sqlite3.versions.sqlite3` | version ledger (history, diffs and revert) |

While the app runs, each has a `-wal` and a `-shm` file beside it. They hold recent changes, so never copy only the main
file of a running lake: use the script below.

The organisation file (`ECL_ORG_CONFIG`, for example `/app/data/org.yaml`) is configuration you mount, not data; keep it in version control.

`scripts/backup.sh` takes consistent online copies (`sqlite3 .backup`, or Python's `sqlite3.Connection.backup`
when the CLI is absent) into `/app/data/backups/<YYYY-MM-DD>/` and keeps the 14 newest daily directories
(`BACKUP_KEEP` to change).

## Schedule

Run nightly as a Coolify scheduled task on the app container, while people use it:

    bash /app/scripts/backup.sh

From the host: `docker exec <container> bash scripts/backup.sh`. With 30,000 pages it takes about a second and writes
about 290 MB, so 14 days need about 4 GB.

Copy `/app/data/backups` off the box to the team's sanctioned object store on a schedule of your choice.
A backup that only lives on the same volume does not survive volume loss.

## Restore

1. Stop the app in Coolify.
2. Pick a dated directory under `/app/data/backups/`.
3. Replace both database files together (a mismatched pair breaks history checks):

       cd /app/data
       rm -f lake.sqlite3*-wal lake.sqlite3*-shm   # recent changes of the lake being replaced
       cp backups/<date>/lake.sqlite3 lake.sqlite3
       cp backups/<date>/lake.sqlite3.versions.sqlite3 lake.sqlite3.versions.sqlite3

4. Fix ownership if you restored as root: `chown -R ecl /app/data`.
5. Start the app.
6. Verify: `GET /healthz` returns 200, and `GET /api/v1/change-sets?include_direct=true&limit=1` (signed in
   through SSO) returns the expected latest change.

## Test the restore

Once a quarter, restore the latest backup into the demo app's volume and run the checks in step 6.
