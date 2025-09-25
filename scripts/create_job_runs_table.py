# scripts/create_job_runs_table.py
"""
Create the job_runs table in the SQLite DB used by the Flask app.

Usage (from project root, venv active):
  python .\scripts\create_job_runs_table.py
"""

import sqlite3
from pathlib import Path

DB = Path("data") / "sokakik.db"

SQL = """
CREATE TABLE IF NOT EXISTS job_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task VARCHAR(80) NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'queued',
    meta_json TEXT,
    created_at DATETIME DEFAULT (datetime('now')),
    started_at DATETIME,
    finished_at DATETIME
);
"""

def main():
    # Ensure data/ folder exists before connecting
    DB.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(DB))
    try:
        cur = conn.cursor()
        # Create the table if it doesn't already exist
        cur.execute(SQL)
        conn.commit()

        # Verify table exists
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='job_runs'")
        found = cur.fetchone() is not None
    finally:
        conn.close()

    if found:
        print("job_runs table created/verified in", DB)
    else:
        print("Failed to create job_runs table in", DB)

if __name__ == "__main__":
    main()
