# scripts/verify_db.py
"""
Quick verification script for the sokakik SQLite database.
Run from project root while your venv is active:
    python .\scripts\verify_db.py

This prints:
 - list of tables
 - row counts for core tables
 - example schema (PRAGMA table_info) for each table
 - up to 5 sample rows from each table (if present)
"""
import sqlite3
from pathlib import Path
import json

DB_PATH = Path("data/sokakik.db")

def table_exists(conn, name):
    cur = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1", (name,))
    return cur.fetchone() is not None

def print_schema(conn, name):
    print(f"\nSchema for {name}:")
    for row in conn.execute(f"PRAGMA table_info('{name}')"):
        cid, col, ctype, notnull, dflt, pk = row
        print(f"  {col} {ctype} notnull={bool(notnull)} pk={bool(pk)} default={dflt}")

def row_count(conn, name):
    cur = conn.execute(f"SELECT COUNT(1) FROM {name}")
    return cur.fetchone()[0]

def sample_rows(conn, name, limit=5):
    cur = conn.execute(f"SELECT * FROM {name} LIMIT {limit}")
    cols = [d[0] for d in cur.description] if cur.description else []
    rows = cur.fetchall()
    return cols, rows

def main():
    if not DB_PATH.exists():
        print(f"Database file not found: {DB_PATH}")
        return
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    print(f"Connected to {DB_PATH.resolve()}\n")

    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    print("Tables in DB:", tables)

    core = ["matches","understat_stats","predictions","value_bets","model_versions","event_logs"]
    for t in core:
        if table_exists(conn, t):
            print(f"\n--- {t} ---")
            try:
                cnt = row_count(conn, t)
                print(f"Rows: {cnt}")
                print_schema(conn, t)
                cols, rows = sample_rows(conn, t, limit=5)
                if rows:
                    print("\nSample rows:")
                    for r in rows:
                        # convert sqlite Row to dict for nicer printing
                        d = {k: r[k] for k in cols}
                        print(" ", json.dumps(d, default=str))
                else:
                    print("No sample rows.")
            except Exception as e:
                print(f"Error inspecting table {t}: {e}")
        else:
            print(f"\n--- {t} --- (missing)")

    # quick integrity checks
    try:
        print("\nIntegrity checks:")
        # matches with NULL scheduled_utc
        cur = conn.execute("SELECT COUNT(1) FROM matches WHERE scheduled_utc IS NULL")
        print(" matches with NULL scheduled_utc:", cur.fetchone()[0])
        # predictions referencing missing matches
        cur = conn.execute("""
            SELECT COUNT(1) FROM predictions p
            LEFT JOIN matches m ON p.match_id = m.id
            WHERE m.id IS NULL
        """)
        print(" predictions referencing missing matches:", cur.fetchone()[0])
    except Exception as e:
        print("Integrity check error:", e)

    conn.close()
    print("\nVerification complete.")

if __name__ == "__main__":
    main()
