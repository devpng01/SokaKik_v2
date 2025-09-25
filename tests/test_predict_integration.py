# tests/test_predict_integration.py
"""
Integration test: POST /admin/predict (sync) -> verify preds_csv -> download via /admin/artifact.

Usage (from project root, venv active):
  # ensure Flask server is running on 127.0.0.1:5000 and ADMIN_API_TOKEN is exported
  python -m pytest tests/test_predict_integration.py -q

Make sure:
- The Flask app is running (flask run or equivalent).
- Environment variable ADMIN_API_TOKEN is set to the value the app expects.
"""
import os
import time
import requests
from pathlib import Path

BASE_URL = "http://127.0.0.1:5000"
ADMIN_TOKEN = os.environ.get("ADMIN_API_TOKEN")
HEADERS = {"X-Admin-Token": ADMIN_TOKEN}
PREDICTIONS_DIR = Path("reports") / "predictions"
DOWNLOAD_PATH = Path("tests") / "tmp_downloaded_preds.csv"

def assert_env():
    assert ADMIN_TOKEN, "ADMIN_API_TOKEN must be set in the environment before running this test."

def post_predict_sync(round_number=1):
    url = f"{BASE_URL}/admin/predict"
    payload = {"round": round_number, "dry_run": True, "async": False}
    resp = requests.post(url, json=payload, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    assert "job_id" in data and "result" in data, f"Unexpected response structure: {data}"
    return data

def verify_file_exists(rel_path):
    # Accept either a relative path under reports/predictions or just filename
    candidate = PREDICTIONS_DIR / rel_path
    if not candidate.exists():
        # try treating rel_path as full path
        candidate = Path(rel_path)
    assert candidate.exists() and candidate.is_file(), f"Predictions file not found: {candidate}"
    return candidate

def download_artifact(preds_csv_relpath, out_path):
    url = f"{BASE_URL}/admin/artifact"
    params = {"path": str(preds_csv_relpath)}
    with requests.get(url, headers=HEADERS, params=params, stream=True, timeout=60) as r:
        r.raise_for_status()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)

def test_predict_and_download():
    assert_env()
    res = post_predict_sync(round_number=1)
    # result may be a dict-like or string; normalize
    result = res.get("result") if isinstance(res, dict) else res
    # Try to extract preds_csv from result structure
    preds_csv = None
    if isinstance(result, dict):
        preds_csv = result.get("preds_csv") or result.get("preds") or result.get("out") or result.get("out_dir")
        # handle nested shapes (e.g., "out_dir": "reports/predictions/...", or "preds_csv": "predictions_...csv")
    if not preds_csv:
        # Attempt to parse textual or fallback to scanning latest file in predictions dir
        files = sorted(PREDICTIONS_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        assert files, "No CSV files found in reports/predictions to use as fallback"
        preds_csv = files[0].name

    # Ensure we have a path relative to reports/predictions
    candidate = verify_file_exists(preds_csv)

    # Download via artifact endpoint using the relative path from reports root
    # If candidate is inside reports/predictions, use relative path accordingly
    try:
        rel_for_api = str(candidate.relative_to(Path.cwd() / "reports" / "predictions"))
    except Exception:
        # candidate may already be just a filename in that dir
        rel_for_api = candidate.name

    download_artifact(rel_for_api, DOWNLOAD_PATH)

    assert DOWNLOAD_PATH.exists() and DOWNLOAD_PATH.stat().st_size > 0, "Downloaded file missing or empty"
    print("Integration test passed: downloaded artifact saved to", DOWNLOAD_PATH)

if __name__ == "__main__":
    # simple runner for manual execution
    test_predict_and_download()
