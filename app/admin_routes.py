# app/admin_routes.py
import json
import time
from pathlib import Path
from flask import Blueprint, render_template, jsonify, current_app, request
from scripts.admin_wrappers import predict_wrapper
import os
from flask import send_file, abort
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from app import db
from app.models import JobRun

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

# --- executor (module-level) ---
_executor = ThreadPoolExecutor(max_workers=4)


# --- SQLAlchemy helpers ---
def _insert_job_row(task: str, meta_json: dict) -> int:
    jr = JobRun(task=task, status="queued", meta_json=json.dumps(meta_json))
    db.session.add(jr)
    db.session.commit()
    return jr.id


def _update_job_row(
    rowid: int,
    status: str = None,
    meta_json: dict = None,
    started_at: str | None = None,
    finished_at: str | None = None,
):
    jr = db.session.get(JobRun, rowid)
    if jr is None:
        return
    if status is not None:
        jr.status = status
    if meta_json is not None:
        jr.meta_json = json.dumps(meta_json)
    if started_at is not None:
        try:
            jr.started_at = datetime.fromisoformat(started_at)
        except Exception:
            jr.started_at = datetime.utcnow()
    if finished_at is not None:
        try:
            jr.finished_at = datetime.fromisoformat(finished_at)
        except Exception:
            jr.finished_at = datetime.utcnow()
    db.session.add(jr)
    db.session.commit()

from flask import render_template
from app.models import JobRun

@admin_bp.route("/jobs", methods=["GET"])
def admin_jobs_page():
    # list recent 50 jobs, parse meta for template
    rows = JobRun.query.order_by(JobRun.created_at.desc()).limit(50).all()
    jobs = [r.to_dict(parse_meta=True) for r in rows]
    return render_template("admin/jobs.html", jobs=jobs)

def _clean_obj(o):
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    try:
        return json.loads(json.dumps(o, default=str))
    except Exception:
        return str(o)


# --- background runner (uses executor) ---
def _run_predict_background(app, rowid, fixtures_df, round_number, dry_run, out_dir):
    """
    Background worker run inside the Flask app context.
    - app: Flask app object captured at enqueue time
    - rowid, fixtures_df, round_number, dry_run, out_dir: same as before
    """
    with app.app_context():
        # mark started (store ISO UTC)
        _update_job_row(rowid, status="running", started_at=datetime.utcnow().isoformat())
        try:
            meta = predict_wrapper(fixtures_df=fixtures_df, round_number=round_number, dry_run=dry_run, out_dir=out_dir)
            meta_clean = {k: _clean_obj(v) for k, v in (meta or {}).items()}
            meta_clean["round"] = int(round_number) if round_number is not None else None
            _update_job_row(rowid, status="success", meta_json=meta_clean, finished_at=datetime.utcnow().isoformat())
        except Exception as exc:
            import traceback
            current_app.logger.exception("background predict failed for job %s", rowid)
            err_meta = {"error": str(exc), "trace": traceback.format_exc()}
            _update_job_row(rowid, status="failed", meta_json=err_meta, finished_at=datetime.utcnow().isoformat())


@admin_bp.route("/")
def admin_home():
    try:
        from app.models import EventLog

        logs = EventLog.query.order_by(EventLog.created_at.desc()).limit(10).all()
    except Exception:
        logs = []
    return render_template("admin/dashboard.html", logs=logs)


@admin_bp.route("/predict", methods=["POST"])
def admin_predict():
    # enforce admin header if configured
    expected = None
    try:
        expected = os.environ.get("ADMIN_API_TOKEN")
    except Exception:
        expected = None
    if expected:
        if request.headers.get("X-Admin-Token") != expected:
            return jsonify({"error": "forbidden"}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "expected JSON object in request body"}), 400

    round_number = data.get("round")
    try:
        round_number = int(round_number) if round_number is not None else None
    except Exception:
        round_number = None

    dry_run = bool(data.get("dry_run", False))
    async_flag = bool(data.get("async", False))
    out_dir = data.get("out_dir", None)

    fixtures_payload = data.get("fixtures", None)
    fixtures_df = None
    if fixtures_payload is not None:
        try:
            import pandas as pd

            if isinstance(fixtures_payload, dict):
                fixtures_payload = [fixtures_payload]
            fixtures_df = pd.DataFrame(fixtures_payload)
        except Exception:
            return (
                jsonify({"error": "failed to parse fixtures payload into DataFrame"}),
                400,
            )

    # Async path: enqueue and return job id immediately
    if async_flag:
        initial_meta = {
            "round": round_number,
            "dry_run": dry_run,
            "method": "async",
            "enqueued_at": datetime.utcnow().isoformat(),
        }
        job_id = _insert_job_row(task="predict", meta_json=initial_meta)
        # capture the app and submit the background job so it can use app_context()
        from flask import current_app
        app_obj = current_app._get_current_object()
        _executor.submit(_run_predict_background, app_obj, job_id, fixtures_df, round_number, dry_run, out_dir)
        return jsonify({"job_id": job_id, "result": {"status": "queued"}}), 202

    # Sync path: create job row, run work immediately
    initial_meta = {
        "round": round_number,
        "dry_run": dry_run,
        "method": "sync",
        "enqueued_at": datetime.utcnow().isoformat(),
    }
    job_id = _insert_job_row(task="predict", meta_json=initial_meta)
    _update_job_row(
        job_id,
        status="running",
        started_at=datetime.utcnow().isoformat(),
        meta_json=initial_meta,
    )
    try:
        meta = predict_wrapper(
            fixtures_df=fixtures_df,
            round_number=round_number,
            dry_run=dry_run,
            out_dir=out_dir,
        )
        meta_clean = {k: _clean_obj(v) for k, v in (meta or {}).items()}
        meta_clean["round"] = int(round_number) if round_number is not None else None
        _update_job_row(
            job_id,
            status="success",
            meta_json=meta_clean,
            finished_at=datetime.utcnow().isoformat(),
        )
        return jsonify({"job_id": job_id, "result": meta_clean}), 200
    except Exception as exc:
        import traceback

        err_meta = {"error": str(exc), "trace": traceback.format_exc()}
        _update_job_row(
            job_id,
            status="failed",
            meta_json=err_meta,
            finished_at=datetime.utcnow().isoformat(),
        )
        return jsonify({"error": str(exc), "trace": traceback.format_exc()}), 500


@admin_bp.route("/job/<int:job_id>", methods=["GET"])
def admin_get_job(job_id):
    # enforce admin header if configured
    expected = None
    try:
        expected = os.environ.get("ADMIN_API_TOKEN")
    except Exception:
        expected = None
    if expected:
        if request.headers.get("X-Admin-Token") != expected:
            return jsonify({"error": "forbidden"}), 403

    jr = db.session.get(JobRun, job_id)
    if not jr:
        return jsonify({"error": "job not found"}), 404

    meta = None
    raw = jr.meta_json
    if raw is not None:
        try:
            meta = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            meta = (
                raw if not isinstance(raw, bytes) else raw.decode("utf-8", errors="ignore")
            )

    return (
        jsonify(
            {
                "id": jr.id,
                "task": jr.task,
                "status": jr.status,
                "meta": meta,
                "meta_json": raw,
                "created_at": jr.created_at.isoformat() if jr.created_at else None,
                "started_at": jr.started_at.isoformat() if jr.started_at else None,
                "finished_at": jr.finished_at.isoformat() if jr.finished_at else None,
            }
        ),
        200,
    )


# ---- New Artifact Route ----
@admin_bp.route("/artifact", methods=["GET"])
def admin_artifact():
    # auth (same behavior as other admin routes)
    expected = os.environ.get("ADMIN_API_TOKEN")
    if expected:
        if request.headers.get("X-Admin-Token") != expected:
            return jsonify({"error": "forbidden"}), 403

    path = request.args.get("path")
    if not path:
        return jsonify({"error": "missing path parameter"}), 400

    try:
        p = Path(path).resolve()
    except Exception:
        return jsonify({"error": "invalid path"}), 400

    project_root = Path(__file__).resolve().parents[1]
    allowed_dirs = {
        project_root.joinpath("data").resolve(),
        project_root.joinpath("reports").resolve(),
        project_root.joinpath("reports", "predictions").resolve(),
    }

    if not any(str(p).startswith(str(d)) for d in allowed_dirs):
        return jsonify({"error": "forbidden path"}), 403

    if not p.exists() or not p.is_file():
        return jsonify({"error": "not found"}), 404

    try:
        return send_file(str(p), as_attachment=True)
    except Exception as exc:
        current_app.logger.exception("failed to send artifact %s", p)
        return jsonify(
            {"error": "failed to read file", "detail": str(exc)}, 500
        )
