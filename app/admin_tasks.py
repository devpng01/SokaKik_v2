# app/admin_tasks.py
from flask import Blueprint, request, jsonify, current_app, send_file
from threading import Thread
from datetime import datetime
import json
import traceback
from pathlib import Path
import mimetypes

from app.admin_auth import _get_token_from_env

bp = Blueprint("admin_tasks", __name__, url_prefix="/admin")


@bp.before_request
def _require_token_for_bp():
    expected = _get_token_from_env()
    provided = request.headers.get("X-Admin-Token", "")
    if not expected:
        return jsonify({"error": "admin token not configured"}), 500
    if provided != expected:
        return jsonify({"error": "unauthorized"}), 401


def _update_job(job, status=None, meta=None, finished=False):
    # This helper is used only inside request context; background thread uses its own local helper
    if status:
        job.status = status
    if meta is not None:
        job.meta_json = json.dumps(meta)[:2000]
    if finished:
        job.finished_at = datetime.utcnow()


def _run_threaded(job_id, func, *args, **kwargs):
    """
    Run job func in a background thread using the same Flask app instance
    that handled the request. Import db/models inside the app context and
    use db.session.get to fetch the job to avoid SQLAlchemy app/engine mismatches.
    """
    app = current_app._get_current_object()

    def _target():
        with app.app_context():
            # import the DB and models inside the app context so they are the
            # same instances registered on this Flask app
            from app import db
            from app.models import JobRun, EventLog

            def _update_job_local(job, status=None, meta=None, finished=False):
                if status:
                    job.status = status
                if meta is not None:
                    job.meta_json = json.dumps(meta)[:2000]
                if finished:
                    job.finished_at = datetime.utcnow()
                db.session.add(job)
                db.session.commit()

            # load with the session bound to this app
            job = db.session.get(JobRun, job_id)
            try:
                _update_job_local(job, status="running", meta={"started_at": datetime.utcnow().isoformat()})
                # call the wrapped function (should return metadata dict or None)
                res_meta = func(*args, **kwargs) or {}
                _update_job_local(job, status="success", meta=res_meta, finished=True)
                db.session.add(EventLog(level="INFO", message=f"Job {job.id} succeeded", meta=json.dumps(res_meta)[:2000]))
                db.session.commit()
            except Exception as e:
                tb = traceback.format_exc()
                _update_job_local(job, status="failed", meta={"error": str(e), "trace": tb}, finished=True)
                try:
                    db.session.add(EventLog(level="ERROR", message=f"Job {job.id} failed", meta=json.dumps({"error": str(e)})[:2000]))
                    db.session.commit()
                except Exception:
                    db.session.rollback()

    Thread(target=_target, daemon=True).start()


@bp.route("/job/<int:job_id>", methods=["GET"])
def get_job(job_id):
    from app import db
    from app.models import JobRun
    job = db.session.get(JobRun, job_id)
    if not job:
        return jsonify({"error": "job not found"}), 404
    return jsonify({
        "id": job.id,
        "task": job.task,
        "status": job.status,
        "meta_json": job.meta_json,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None
    })


@bp.route("/train", methods=["POST"])
def train():
    payload = request.get_json() or {}
    seasons = payload.get("seasons", [])
    async_mode = payload.get("async", True)
    from app import db
    from app.models import JobRun
    job = JobRun(task="train", status="queued", meta_json=json.dumps({"seasons": seasons}))
    db.session.add(job)
    db.session.commit()

    # import wrapper lazily to avoid circular import on module load
    from scripts.admin_wrappers import train_wrapper

    if async_mode:
        _run_threaded(job.id, train_wrapper, seasons)
        return jsonify({"job_id": job.id, "status_endpoint": f"/admin/job/{job.id}"}), 202
    else:
        try:
            res = train_wrapper(seasons) or {}
            job.status = "success"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps(res)[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"job_id": job.id, "result": res})
        except Exception as e:
            job.status = "failed"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps({"error": str(e)})[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"error": str(e)}), 500


@bp.route("/predict", methods=["POST"])
def predict():
    payload = request.get_json() or {}
    round_number = payload.get("round")
    dry_run = bool(payload.get("dry_run", False))
    out_dir = payload.get("out_dir")
    async_mode = payload.get("async", True)

    from app import db
    from app.models import JobRun
    job = JobRun(task="predict", status="queued", meta_json=json.dumps({"round": round_number, "dry_run": dry_run}))
    db.session.add(job)
    db.session.commit()

    from scripts.admin_wrappers import predict_wrapper

    if async_mode:
        _run_threaded(job.id, predict_wrapper, round_number, dry_run, out_dir)
        return jsonify({"job_id": job.id, "status_endpoint": f"/admin/job/{job.id}"}), 202
    else:
        try:
            res = predict_wrapper(round_number, dry_run, out_dir) or {}
            job.status = "success"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps(res)[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"job_id": job.id, "result": res})
        except Exception as e:
            job.status = "failed"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps({"error": str(e)})[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"error": str(e)}), 500


@bp.route("/eval", methods=["POST"])
def eval_task():
    payload = request.get_json() or {}
    model = payload.get("model")
    season = payload.get("season")
    league = payload.get("league")
    out = payload.get("out")
    async_mode = payload.get("async", True)

    from app import db
    from app.models import JobRun
    job = JobRun(task="eval", status="queued", meta_json=json.dumps({"model": model, "season": season, "league": league}))
    db.session.add(job)
    db.session.commit()

    from scripts.admin_wrappers import eval_wrapper

    if async_mode:
        _run_threaded(job.id, eval_wrapper, model, season, league, out)
        return jsonify({"job_id": job.id, "status_endpoint": f"/admin/job/{job.id}"}), 202
    else:
        try:
            res = eval_wrapper(model, season, league, out) or {}
            job.status = "success"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps(res)[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"job_id": job.id, "result": res})
        except Exception as e:
            job.status = "failed"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps({"error": str(e)})[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"error": str(e)}), 500


@bp.route("/export_vbets", methods=["POST"])
def export_vbets():
    payload = request.get_json() or {}
    out_path = payload.get("out")
    async_mode = payload.get("async", True)

    from app import db
    from app.models import JobRun
    job = JobRun(task="export_vbets", status="queued", meta_json=json.dumps({"out": out_path}))
    db.session.add(job)
    db.session.commit()

    from scripts.admin_wrappers import export_vbets_wrapper

    if async_mode:
        _run_threaded(job.id, export_vbets_wrapper, out_path)
        return jsonify({"job_id": job.id, "status_endpoint": f"/admin/job/{job.id}"}), 202
    else:
        try:
            res = export_vbets_wrapper(out_path) or {}
            job.status = "success"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps(res)[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"job_id": job.id, "result": res})
        except Exception as e:
            job.status = "failed"; job.finished_at = datetime.utcnow(); job.meta_json = json.dumps({"error": str(e)})[:2000]
            db.session.add(job); db.session.commit()
            return jsonify({"error": str(e)}), 500


@bp.route("/artifact", methods=["GET"])
def get_artifact():
    """
    Serve files from the reports/predictions directory.

    Query params:
      path=<relative-filename>   (required) e.g. predictions_dryrun_20250925063913.csv

    Headers:
      X-Admin-Token: <token>     (enforced by bp.before_request)

    Behavior:
      - Rejects missing or empty path.
      - Resolves path and ensures it is inside the reports/predictions folder.
      - If Accept: application/json is sent, returns JSON with file metadata including ISO8601 modified_at.
      - Streams the file with appropriate Content-Type and Content-Disposition otherwise.
    """
    rel_path = request.args.get("path", "").strip()
    if not rel_path:
        return jsonify({"error": "missing path parameter"}), 400

    repo_root = Path(__file__).resolve().parents[1]
    base_dir = (repo_root / "reports" / "predictions").resolve()
    # resolve target and prevent traversal
    try:
        target = (base_dir / rel_path).resolve()
        # ensure target is within base_dir
        if not str(target).startswith(str(base_dir)):
            return jsonify({"error": "invalid path"}), 400
        if not target.exists() or not target.is_file():
            return jsonify({"error": "file not found"}), 404
    except Exception:
        return jsonify({"error": "invalid path"}), 400

    # If client asked for JSON metadata, return it with ISO8601 modified time
    accept = request.headers.get("Accept", "")
    if "application/json" in accept:
        stat = target.stat()
        meta = {
            "name": target.name,
            "size": stat.st_size,
            "modified_at": datetime.utcfromtimestamp(stat.st_mtime).isoformat() + "Z",
            "path": str(target.relative_to(repo_root)),
        }
        return jsonify(meta)

    # stream file with guessed mimetype and download filename
    mime, _ = mimetypes.guess_type(str(target))
    if not mime:
        mime = "application/octet-stream"
    return send_file(
        str(target),
        mimetype=mime,
        as_attachment=True,
        download_name=target.name
    )
