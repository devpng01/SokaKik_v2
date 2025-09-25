#!/usr/bin/env python3
# scripts/check_admin_job.py
"""
Check an admin job's status, tail EventLog rows, and preview latest CSV outputs.

Usage:
  python scripts/check_admin_job.py --job-id 14 --token sokakik-devpng
  python scripts/check_admin_job.py -j 14            # uses ADMIN_API_TOKEN env var

What it does:
- Calls GET /admin/job/<job_id> with header X-Admin-Token
- Prints job summary and metadata
- If job.status == "success", prints recent event_log rows from the SQLite DB (data/sokakik.db)
- If dry-run outputs exist, lists recent files in reports/predictions and prints small previews
"""

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

try:
    import requests
except Exception:
    print("Missing dependency: requests. Install with: pip install requests", file=sys.stderr)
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


def print_job_summary(job: dict):
    print("\nJob summary")
    print("-----------")
    # Pretty print core fields
    for k in ("id", "task", "status", "created_at", "started_at", "finished_at"):
        if k in job:
            print(f"{k:12}: {job.get(k)}")
    meta = job.get("meta_json")
    if meta:
        try:
            parsed = json.loads(meta)
            print("\nmeta_json:")
            print(json.dumps(parsed, indent=2, ensure_ascii=False))
        except Exception:
            print("\nmeta_json (raw):")
            print(meta)


def tail_eventlog(limit=30):
    if not DB_PATH.exists():
        print(f"\nEventLog: DB not found at {DB_PATH}", file=sys.stderr)
        return
    print(f"\nRecent {limit} EventLog rows (from {DB_PATH}):")
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("SELECT id, level, message, meta, created_at FROM event_logs ORDER BY id DESC LIMIT ?", (limit,))
    rows = cur.fetchall()
    for r in rows:
        d = dict(r)
        # try to parse meta
        if d.get("meta"):
            try:
                d["meta_parsed"] = json.loads(d["meta"])
            except Exception:
                d["meta_parsed"] = d["meta"]
        print(json.dumps(d, ensure_ascii=False))
    conn.close()


def list_and_preview_csvs(preview_lines=40):
    if not PRED_DIR.exists():
        print(f"\nPredictions directory not found: {PRED_DIR}", file=sys.stderr)
        return
    print(f"\nListing recent CSVs in {PRED_DIR}:")
    files = sorted([p for p in PRED_DIR.iterdir() if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
    for p in files[:20]:
        print(f"{datetime.fromtimestamp(p.stat().st_mtime).isoformat():23} {p.name:50} {p.stat().st_size} bytes")
    # preview latest predictions and valuebets files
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
    parser = argparse.ArgumentParser(description="Check admin job status and outputs")
    parser.add_argument("-j", "--job-id", required=True, type=int, help="Job ID returned by POST /admin/predict")
    parser.add_argument("-t", "--token", help="Admin token (or set ADMIN_API_TOKEN env var)")
    parser.add_argument("--no-db", dest="no_db", action="store_true", help="Skip reading local SQLite DB")
    parser.add_argument("--preview-lines", type=int, default=40, help="CSV preview lines")
    args = parser.parse_args()

    token = args.token or os.environ.get("ADMIN_API_TOKEN")
    if not token:
        print("Admin token not provided. Set ADMIN_API_TOKEN or pass --token", file=sys.stderr)
        sys.exit(2)

    try:
        job = get_job(args.job_id, token)
    except requests.HTTPError as e:
        print(f"HTTP error while fetching job: {e} - response: {getattr(e.response, 'text', '')}", file=sys.stderr)
        sys.exit(3)
    except Exception as e:
        print(f"Error while fetching job: {e}", file=sys.stderr)
        sys.exit(3)

    print_job_summary(job)

    status = job.get("status")
    if status == "success":
        if not args.no_db:
            tail_eventlog(limit=30)
        list_and_preview_csvs(preview_lines=args.preview_lines)
    else:
        print(f"\nJob status is '{status}'. Re-run this script later to check again.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
