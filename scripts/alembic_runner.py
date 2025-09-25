#!/usr/bin/env python3
"""
Run Alembic commands wired to the Flask app config so you don't get 'KeyError: url'.

Usage (from repo root, venv active):

# create an autogenerate revision
python scripts/alembic_runner.py revision --autogenerate -m "create job_runs table"

# apply migrations (upgrade head)
python scripts/alembic_runner.py upgrade head

This script:
- imports your Flask app factory (create_app) and app.db metadata if available,
- sets alembic.config.Config().set_main_option("sqlalchemy.url", app.config["SQLALCHEMY_DATABASE_URI"]),
- runs the requested alembic command via alembic.command.

Adjust APP_FACTORY_IMPORT if your factory is in a different module.
"""
import sys
import os
from argparse import ArgumentParser

# adjust this if your factory is elsewhere, e.g. "app.app:create_app"
APP_FACTORY_IMPORT = "app:create_app"

def load_flask_app(factory_import: str):
    """
    Import the factory and return a created Flask app.
    factory_import format: "module:callable" or "module.sub:callable"
    """
    module_name, func_name = factory_import.split(":")
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    module = __import__(module_name, fromlist=[func_name])
    factory = getattr(module, func_name)
    app = factory()
    return app

def main():
    parser = ArgumentParser(description="Run alembic commands bound to Flask app config")
    parser.add_argument("alembic_cmd", nargs="+", help="Alembic command and its args, e.g. revision --autogenerate -m msg OR upgrade head")
    parser.add_argument("--app-factory", default=APP_FACTORY_IMPORT, help="Flask app factory import path module:callable")
    parser.add_argument("--alembic-ini", default="alembic.ini", help="Path to alembic.ini")
    args = parser.parse_args()

    # import alembic here so error shows clearly if missing
    try:
        from alembic.config import Config
        from alembic import command as alembic_command
    except Exception as e:
        print("Missing alembic. Install with: pip install alembic", file=sys.stderr)
        raise

    # create Flask app and get DB URL and metadata if available
    app = load_flask_app(args.app_factory)
    db_url = app.config.get("SQLALCHEMY_DATABASE_URI")
    if not db_url:
        print("Flask app has no SQLALCHEMY_DATABASE_URI configured.", file=sys.stderr)
        sys.exit(2)

    # prepare alembic config and set url
    alembic_cfg = Config(args.alembic_ini)
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    # If your project exposes metadata (e.g., from app import db; target_metadata = db.metadata),
    # you can also set alembic_cfg.attributes['target_metadata'] here. Alembic env.py might already handle that.
    # Execute the requested alembic command
    cmd = args.alembic_cmd
    try:
        # Map common top-level commands to alembic.command functions
        # We'll handle generic invocation by calling the function by name if available.
        name = cmd[0]
        func = getattr(alembic_command, name, None)
        if not func:
            # fallback: call alembic as subprocess if command not available via API
            import subprocess
            full = ["alembic", *cmd]
            print("Falling back to subprocess:", " ".join(full))
            subprocess.check_call(full)
            return

        # pass remaining args appropriately
        # handle simple patterns like: revision --autogenerate -m "msg"  or upgrade head
        if name == "revision":
            # possible flags: --autogenerate, -m message
            opts = cmd[1:]
            kwargs = {}
            if "--autogenerate" in opts:
                kwargs["autogenerate"] = True
            if "-m" in opts:
                i = opts.index("-m")
                kwargs["message"] = opts[i+1]
            alembic_command.revision(alembic_cfg, **kwargs)
        elif name == "upgrade":
            if len(cmd) < 2:
                print("upgrade requires a target (e.g. head)", file=sys.stderr); sys.exit(2)
            target = cmd[1]
            alembic_command.upgrade(alembic_cfg, target)
        elif name == "downgrade":
            if len(cmd) < 2:
                print("downgrade requires a target (e.g. -1)", file=sys.stderr); sys.exit(2)
            alembic_command.downgrade(alembic_cfg, cmd[1])
        else:
            # generic call: pass remaining tokens as-is (best-effort)
            alembic_command.__dict__[name](alembic_cfg, *cmd[1:])
    except Exception as e:
        print("Alembic command failed:", e, file=sys.stderr)
        raise

if __name__ == "__main__":
    import sys
    sys.exit(main())
