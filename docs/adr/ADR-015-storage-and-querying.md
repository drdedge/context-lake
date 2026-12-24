# ADR-015: Storage and Querying Are Separate

- **Status:** Proposed (2026-12-22)
- **Builds on:** ADR-002 (ports), ADR-008 (access sets), ADR-014 (search)
- **Scope:** `context_core/ports.py`, `packages/storage/context_storage/`, `packages/query/context_query/`, `context_api/bootstrap.py`

## Context

The product owner asked for storage and querying to be two separate things, with SQLite shipped as the default and tooling for a firm that wants another database. Before this change they shared a package, core code reached into the SQLite store in places, and a missing method was found only when a request needed it.

## Decision

### 1. Two packages with a checked contract between them

| Package | Holds | May use |
|---|---|---|
| `context_storage` | Databases: records, history, suggestions, moving | core |
| `context_query` | Search, filters, neighbours | core, and any database through the ports |

A storage module returns one `Storage` object with four parts: `StorePort` (records), `LedgerPort` (history and change sets), `SuggestionPort` (curation) and, if it supports it, `TransferPort` (moving). It is checked when it is made, so an incomplete module stops the server from starting. Only `bootstrap.py` knows which database is used, and a test checks that.

The word index inside SQLite is gone. Since ADR-014 it only affected the order of filtered searches, and every other database would have needed its own version. Search reads the records and runs ripgrep over them, whichever database they are in.

### 2. One setting chooses the database

`ECL_STORAGE=package.module:function`, the same form as `ECL_SIGN_IN_MODULE`. The function receives the environment, the access policy and the repository folder, and returns a `Storage`. Without the setting, SQLite is used at `CONTEXT_LAKE_DB` as before.

### 3. Another SQL database adds only what differs

`SqlStore` is standard SQL through SQLAlchemy. A database subclasses it and fills five hooks: connection options, connection set-up, work before and after tables are made, and a way to notice another process's writes. `sqlite_store.py` and `postgres_store.py` are the two examples. A database that is not SQL can fill the ports directly.

### 4. PostgreSQL is the proof

The whole Python test suite runs on it in the full set of checks (`CONTRIBUTING.md`), security and barrier tests included. It is an optional extra and not in the default image. At 5,000 pages and 50,000 statements, median milliseconds through the assistant's tools, with PostgreSQL on the same machine:

| | SQLite | PostgreSQL |
|---|---|---|
| Search, one match | 37 | 45 |
| Read a page | 32 | 63 |
| First search after a change | 627 | 748 |

A database across a network adds its round trips to each of these.

### 5. A tool moves a lake

`python -m context_storage.move` stops other writes to the old database, copies every table, then reads the new one and compares every row. The new database must be empty and keeps nothing if anything differs. Access sets are worked out again from each record's own rules, not copied. See [runbook 09](../runbooks/09-change-database.md).

## Where the access rules live

They are still applied inside the store: a query limits rows by access set, and `PolicyEngine` in core checks each one. A new SQL database inherits both. A database that fills the ports itself must do the same, and must pass `tests/test_security_redteam.py` and `tests/test_adapter_conformance.py` before anyone uses it. Claude Fable, asked for a second opinion, recommended moving the check into one wrapper in core in the long run. That is in `TODO.md`.

## Consequences

- One lake still runs against a database at a time, because some reads are kept in memory. PostgreSQL enforces it with a lock; SQLite allows a second process and notices its writes.
- On SQLite, history is still in its own file. On PostgreSQL it shares the database, but is written in its own transaction.
- Saving a playbook, procedure or page template now counts as a change, so pages built from a template update at once and not after a minute.
- Columns have no length limit on PostgreSQL and sort byte by byte, as in SQLite.
- PostgreSQL refuses a NUL character in text; SQLite accepts it.
