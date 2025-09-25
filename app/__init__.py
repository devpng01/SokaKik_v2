# app/__init__.py
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from pathlib import Path
import os

db = SQLAlchemy()

def create_app(config_object: str | None = None) -> Flask:
    """
    Flask application factory used by scripts and by the web app.
    Keeps imports lightweight so scripts can import create_app without running full app code.
    """
    app = Flask(__name__, instance_relative_config=False)

    # Basic default config (override with config_object or env vars as needed)
    project_root = Path(__file__).resolve().parents[1]
    db_path = project_root.joinpath("data", "sokakik.db")
    app.config.setdefault(
        "SQLALCHEMY_DATABASE_URI",
        os.getenv("SOKAKIK_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    )
    app.config.setdefault("SQLALCHEMY_TRACK_MODIFICATIONS", False)
    app.config.setdefault("JSON_SORT_KEYS", False)

    if config_object:
        app.config.from_object(config_object)

    # initialize extensions
    db.init_app(app)

    # ensure data folder exists
    data_dir = project_root.joinpath("data")
    data_dir.mkdir(parents=True, exist_ok=True)

    # register admin blueprint from admin_routes (ensure this file exists)
    # previous code imported admin_tasks.bp; switch to admin_routes.admin_bp
    try:
        from app.admin_routes import admin_bp
    except Exception:
        # fallback to legacy import path if present
        from app.admin_tasks import bp as admin_bp  # type: ignore
    app.register_blueprint(admin_bp)

    # small sanity route only used if you run the Flask dev server
    @app.route("/_health")
    def _health():
        return {"status": "ok"}

    return app
