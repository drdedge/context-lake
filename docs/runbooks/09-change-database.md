# Runbook 09: Use another database

The lake ships with SQLite, which needs no setup and suits one server. Use this runbook to run it on PostgreSQL instead, or on a database you add yourself.

## Move to PostgreSQL

1. Build the image with `--build-arg EXTRAS=[postgres]`. To add the Entra sign-in module as well, use `[signin-entra,postgres]`.
2. Create an empty database and an account that owns it. The lake makes its own tables.
3. Stop the lake and take a backup ([runbook 06](06-backup-restore.md)).
4. In the new image, with the data volume mounted and both settings present, run:

       export CONTEXT_LAKE_DB=/app/data/lake.sqlite3
       export ECL_POSTGRES_URL=postgresql://lake:PASSWORD@db.example:5432/lake
       python -m context_storage.move --to context_storage.postgres_store:create

   It prints a count for each table and ends with `Moved N rows and checked each one`. If it says `Not moved`, the message gives the reason and the new database is left empty.
5. Set `ECL_STORAGE=context_storage.postgres_store:create` and `ECL_POSTGRES_URL`, then start the lake.
6. Check that you can sign in, that search finds a page you know, and that an access token made before the move still works.

The tool first brings the old files up to this version's tables, as starting the lake would, and changes nothing else in them.
Keep them until you are happy with the result. To go back, unset `ECL_STORAGE` and start the lake. Changes made on PostgreSQL in the meantime are not in the old files; to keep them, stop the lake and run the move the other way, with `CONTEXT_LAKE_DB` naming a new file:

    python -m context_storage.move --from context_storage.postgres_store:create --to context_storage.sqlite_store:create

## Good to know

- The move copies everything, including private-side text, personal notes and hashed access tokens. Use an encrypted connection (add `?sslmode=verify-full` to the URL) and keep the URL out of shell history and logs.
- Only one lake runs on a database at a time. A second one waits 30 seconds for the first to stop, then exits. If a running lake loses its connection to the database and another has started meanwhile, it refuses to save changes.
- Connect directly to PostgreSQL. A pooler such as PgBouncer in transaction mode breaks the lock that keeps a second lake out.
- `scripts/backup.sh` covers SQLite only. Use `pg_dump` or your provider's backups, stored where private-side material may be stored.

## Add another database

Write a Python package with a function that takes `(env, *, policy, repo_root)` and returns a `context_core.ports.Storage`, then set `ECL_STORAGE=package.module:function`.

- **SQL:** subclass `context_storage.sql_store.SqlStore` and fill the methods marked "Hook" in `store_base.py`. `postgres_store.py` is about 170 lines and a good starting point.
- **Anything else:** fill the ports in `context_core/ports.py`. The server refuses to start if a method is missing. `TransferPort` is optional; without it, the move tool cannot use the database. `UsagePort` is optional too; without it, the lake does not count what is used ([ADR-019](../adr/ADR-019-usage-counts.md)). So is `AgentPort`; without it, no hosted agent can be let in ([ADR-020](../adr/ADR-020-hosted-agents.md)). You are then responsible for applying the access rules to every read.

Either way, run the full test suite against it before anyone uses it, `tests/test_security_redteam.py` above all. `tests/conftest.py` shows how the suite is pointed at PostgreSQL.
