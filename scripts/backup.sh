#!/usr/bin/env bash
# Nightly backup of the Context Lake SQLite files (main database and version ledger).
# Usage: scripts/backup.sh [DATA_DIR]   (default: $CONTEXT_LAKE_RUNTIME_DIR or /app/data)
# Env:   CONTEXT_LAKE_DB (default DATA_DIR/lake.sqlite3), BACKUP_DIR (default DATA_DIR/backups), BACKUP_KEEP (default 14)
set -euo pipefail
umask 077  # backups hold MNPI-bearing data: owner-only

DATA_DIR="${1:-${CONTEXT_LAKE_RUNTIME_DIR:-/app/data}}"
DB="${CONTEXT_LAKE_DB:-$DATA_DIR/lake.sqlite3}"
BACKUP_DIR="${BACKUP_DIR:-$DATA_DIR/backups}"
KEEP="${BACKUP_KEEP:-14}"
STAMP="$(date +%F)"
DEST="$BACKUP_DIR/$STAMP"

mkdir -p "$DEST"

sqlite_backup() {
  local src="$1" dst="$2"
  rm -f "$dst"
  if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "$src" ".backup '$dst'"
  else
    python3 -c 'import sqlite3,sys
s=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()' "$src" "$dst"
  fi
}

# The ledger's name mirrors version_ledger.ledger_path_for.
for src in "$DB" "$DB.versions.sqlite3"; do
  if [ -f "$src" ]; then
    sqlite_backup "$src" "$DEST/$(basename "$src")"
    echo "backed up $src"
  elif [ "$src" = "$DB" ]; then
    echo "main database not found: $src" >&2
    exit 1
  fi
done

# Retention: keep the newest $KEEP dated directories.
# shellcheck disable=SC2012
ls -1d "$BACKUP_DIR"/????-??-?? 2>/dev/null | sort -r | tail -n +"$((KEEP + 1))" | while read -r old; do
  rm -rf "$old"
done
echo "backup complete: $DEST"
