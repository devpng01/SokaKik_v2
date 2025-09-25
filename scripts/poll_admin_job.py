#!/usr/bin/env python3
# scripts/poll_admin_job.py
"""
Poll an admin job until it finishes, then show job details, EventLog, and CSV previews.

Usage:
  python scripts/poll_admin_job.py --job-id 14 --token sokakik-devpng
  (or set ADMIN_API_TOKEN env and omit --token)

Options:
  --job-id       required job id
  --token        admin token (or set ADMIN_API_TOKEN)
  --interval     poll interval seconds (default 3)
  --timeout      total timeout seconds (default 900 = 15m)
  --preview      number of CSV preview lines (default 40)
  --no-db        skip reading event_log from local SQLite DB
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

try:
    import requests
except Exception:
    print("Install dependency: pip install requests", file=sys.stderr)
    sys.exit(2)

REPO_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = REPO_ROOT / "data" / "sokakik.db"
PRED_DIR = REPO_ROOT / "reports" / "predictions"
API_BASE = "http://127.0.0.1:5000/admin"


def get_job(job_id: int, token: str):
    url = f"{API_BASE}/job/{job_id}"
    headers = {"X-Admin-Token": token}
    r = requests.get(url, headers=headers, timeout=10)
    r.raise_for_status()
    return r.json()


def tail_eventlog(limit=30):
    if not DB_PATH.exists():
        print(f"EventLog DB not found at {DB_PATH}", file=sys.stderr)
        return
    import sqlite3

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT id, level, message, meta, created_at FROM event_logs ORDER BY id DESC LIMIT ?", (limit,))
    rows = cur.fetchall()
    for r in rows:
        d = dict(r)
        if d.get("meta"):
            try:
                d["meta_parsed"] = json.loads(d["meta"])
            except Exception:
                d["meta_parsed"] = d["meta"]
        print(json.dumps(d, ensure_ascii=False))
    conn.close()


def list_and_preview_csvs(preview_lines=40):
    if not PRED_DIR.exists():
        print(f"Predictions directory not found: {PRED_DIR}", file=sys.stderr)
        return
    files = sorted([p for p in PRED_DIR.iterdir() if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
    print(f"\nRecent CSVs in {PRED_DIR}:")
    for p in files[:20]:
        print(f"{datetime.fromtimestamp(p.stat().st_mtime).isoformat():23} {p.name:50} {p.stat().st_size} bytes")
    latest_pred = next((p for p in files if p.name.startswith("predictions_dryrun_")), None)
    latest_vb = next((p for p in files if p.name.startswith("valuebets_dryrun_")), None)
    if latest_pred:
        print(f"\nPreview of {latest_pred.name} (first {preview_lines} lines):")
        with latest_pred.open("r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= preview_lines:
                    break
                print(line.rstrip())
    if latest_vb:
        print(f"\nPreview of {latest_vb.name} (first {preview_lines} lines):")
        with latest_vb.open("r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= preview_lines:
                    break
                print(line.rstrip())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--job-id", "-j", required=True, type=int)
    p.add_argument("--token", "-t")
    p.add_argument("--interval", type=int, default=3)
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--preview", type=int, default=40)
    p.add_argument("--no-db", action="store_true")
    args = p.parse_args()

    token = args.token or os.environ.get("ADMIN_API_TOKEN")
    if not token:
        print("Admin token required: set ADMIN_API_TOKEN or pass --token", file=sys.stderr)
        return 2

    deadline = datetime.utcnow() + timedelta(seconds=args.timeout)
    print(f"Polling job {args.job_id} every {args.interval}s until {deadline.isoformat()} UTC")

    while True:
        try:
            job = get_job(args.job_id, token)
        except requests.HTTPError as e:
            print(f"HTTP error getting job: {e} - {getattr(e.response, 'text', '')}", file=sys.stderr)
            return 3
        except Exception as e:
            print(f"Error getting job: {e}", file=sys.stderr)
            return 3

        status = job.get("status")
        print(f"[{datetime.utcnow().isoformat()}] job {job.get('id')} status: {status}")
        if status in ("success", "failed"):
            print("\nFinal job row:")
            print(json.dumps(job, indent=2, ensure_ascii=False))
            break
        if datetime.utcnow() > deadline:
            print("Timeout reached while waiting for job to finish", file=sys.stderr)
            return 4
        time.sleep(args.interval)

    # show EventLog and CSVs
    if not args.no_db:
        print("\nRecent EventLog rows:")
        tail_eventlog(limit=30)

    if status == "success":
        list_and_preview_csvs(preview_lines=args.preview)
    else:
        print("\nJob failed; check EventLog above for traceback/meta.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
