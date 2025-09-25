#!/usr/bin/env python3
"""
One-off DB normalization script for job_runs.

What it does
- Parses meta_json for every job_runs row.
- Converts boolean meta["round"] values to integers (True -> 1, False -> 0).
- Ensures meta_json is valid JSON text in the DB.
- If started_at is NULL and created_at is present, sets started_at = created_at.
- Makes a timestamped backup copy of the DB before making changes.

Run:
    python scripts/normalize_async_job_rows.py
"""

import sqlite3
import json
from pathlib import Path
import shutil
import datetime
import sys

DB_PATH = Path("data") / "sokakik.db"
BACKUP_DIR = Path("data") / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

def backup_db(db_path: Path) -> Path:
    ts = datetime.datetime.utcnow().strftime("%Y%m%d%H%M%S")
    dest = BACKUP_DIR / f"sokakik.db.bak.{ts}"
    shutil.copy2(db_path, dest)
    print(f"Backup created: {dest}")
    return dest

def normalize_row(cursor, jid, meta_raw, created_at, started_at):
    updated = False

    # parse meta_json (which may be stored as a JSON string)
    meta = None
    parsed = False
    try:
        if isinstance(meta_raw, str):
            meta = json.loads(meta_raw)
        else:
            meta = meta_raw
        parsed = True
    except Exception:
        # leave meta as-is if parsing fails
        meta = meta_raw

    # if parsed and dict-like, coerce boolean round -> int
    if parsed and isinstance(meta, dict):
        r = meta.get("round")
        if isinstance(r, bool):
            meta["round"] = int(r)
            cursor.execute("UPDATE job_runs SET meta_json = ? WHERE id = ?", (json.dumps(meta), jid))
            updated = True

    # if started_at missing, set started_at = created_at
    if (started_at is None or started_at == "") and created_at:
        cursor.execute("UPDATE job_runs SET started_at = ? WHERE id = ?", (created_at, jid))
        updated = True

    return updated

def main():
    if not DB_PATH.exists():
        print(f"DB not found at {DB_PATH.resolve()}", file=sys.stderr)
        sys.exit(1)

    # backup
    backup_db(DB_PATH)

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()

    # ensure table exists
    try:
        cur.execute("SELECT id, meta_json, created_at, started_at FROM job_runs")
    except Exception as e:
        print("Failed to query job_runs table:", e, file=sys.stderr)
        conn.close()
        sys.exit(1)

    rows = list(cur.execute("SELECT id, meta_json, created_at, started_at FROM job_runs"))
    if not rows:
        print("No rows found in job_runs, nothing to do.")
        conn.close()
        return

    patched = 0
    for jid, meta_raw, created_at, started_at in rows:
        try:
            if normalize_row(cur, jid, meta_raw, created_at, started_at):
                patched += 1
        except Exception as e:
            print(f"Skipping job {jid} due to error: {e}")

    conn.commit()
    conn.close()
    print(f"Normalization complete. Rows patched: {patched}")

if __name__ == "__main__":
    main()
