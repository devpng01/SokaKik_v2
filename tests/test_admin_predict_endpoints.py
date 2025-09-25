import os
import time
import json
import requests
import sqlite3
from pathlib import Path

BASE = "http://127.0.0.1:5000"
ADMIN_TOKEN = os.environ.get("ADMIN_API_TOKEN", "sokakik-devpng")
HEADERS = {"X-Admin-Token": ADMIN_TOKEN}
DB_PATH = Path("data") / "sokakik.db"

def get_job(job_id):
    r = requests.get(f"{BASE}/admin/job/{job_id}", headers=HEADERS, timeout=10)
    r.raise_for_status()
    return r.json()

def parsed_meta(job):
    if "meta" in job and job["meta"] is not None:
        return job["meta"]
    mj = job.get("meta_json")
    if mj and isinstance(mj, str):
        return json.loads(mj)
    return None

def latest_prediction_files(limit=5):
    p = Path("reports") / "predictions"
    if not p.exists():
        return []
    files = sorted(p.glob("*.csv"), key=lambda f: f.stat().st_mtime, reverse=True)
    return [str(f.resolve()) for f in files[:limit]]

def test_predict_sync_creates_job_and_csv(tmp_path):
    body = {"round": 123, "dry_run": True, "async": False}
    r = requests.post(f"{BASE}/admin/predict", json=body, headers=HEADERS, timeout=30)
    r.raise_for_status()
    resp = r.json()
    assert "job_id" in resp
    job_id = resp["job_id"]
    assert job_id is not None and isinstance(job_id, int)

    job = get_job(job_id)
    assert job["status"] == "success"
    meta = parsed_meta(job)
    assert meta is not None, f"job meta missing; raw job: {job}"
    assert isinstance(meta["round"], int)
    assert meta["round"] == 123
    assert job["started_at"] is not None
    assert job["finished_at"] is not None
    preds = meta.get("preds_csv")
    assert preds is not None and isinstance(preds, str)

    # ensure file exists on disk before attempting artifact download
    if not Path(preds).exists():
        latest = latest_prediction_files()
        raise AssertionError(f"preds file from job meta not found on disk: {preds}; latest files: {latest}")

    # attempt to download produced CSV via artifact endpoint (use absolute path from meta)
    r2 = requests.get(f"{BASE}/admin/artifact", params={"path": preds}, headers=HEADERS, timeout=30)
    r2.raise_for_status()
    content = r2.content.decode("utf-8", errors="ignore")
    assert "match_id" in content.splitlines()[0]

def test_predict_async_enqueues_and_finishes():
    body = {"round": 321, "dry_run": True, "async": True}
    r = requests.post(f"{BASE}/admin/predict", json=body, headers=HEADERS, timeout=10)
    assert r.status_code in (200, 202)
    resp = r.json()
    job_id = resp.get("job_id")
    assert job_id is not None and isinstance(job_id, int)

    # poll until job finishes (timeout 30s)
    deadline = time.time() + 30
    status = None
    job = None
    while time.time() < deadline:
        job = get_job(job_id)
        status = job["status"]
        if status not in ("queued", "running"):
            break
        time.sleep(0.5)
    assert status == "success"
    meta = parsed_meta(job)
    assert meta is not None, f"job meta missing after async run; raw job: {job}"
    assert isinstance(meta.get("round"), int)
    assert meta.get("round") == 321
    assert job["started_at"] is not None
    assert job["finished_at"] is not None

    preds = meta.get("preds_csv")
    assert preds is not None and isinstance(preds, str)
    if not Path(preds).exists():
        latest = latest_prediction_files()
        raise AssertionError(f"preds file from job meta not found on disk: {preds}; latest files: {latest}")

    r2 = requests.get(f"{BASE}/admin/artifact", params={"path": preds}, headers=HEADERS, timeout=30)
    r2.raise_for_status()
    content = r2.content.decode("utf-8", errors="ignore")
    assert "match_id" in content.splitlines()[0]
