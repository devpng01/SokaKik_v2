# scripts/manage_db.py
import os
import shutil
import argparse
from pathlib import Path
from datetime import datetime

from flask import Flask
from alembic.config import Config
from alembic import command

# Adjust these constants as needed
DB_PATH = Path("data/sokakik.db")
ALEMBIC_INI = Path("alembic.ini")
BACKUP_DIR = Path("backups")

def create_app():
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = f"sqlite:///{DB_PATH.as_posix()}"
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    return app

def init_db():
    if not DB_PATH.parent.exists():
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        print(f"Database already exists at {DB_PATH}")
        return
    # create empty file and let Alembic create tables
    DB_PATH.touch()
    print(f"Created sqlite db file at {DB_PATH}")

def run_migrations():
    if not ALEMBIC_INI.exists():
        raise SystemExit("alembic.ini not found. Ensure Alembic is configured in project root.")
    cfg = Config(str(ALEMBIC_INI))
    # point SQLAlchemy URL to our sqlite file
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{DB_PATH.as_posix()}")
    command.upgrade(cfg, "head")
    print("Alembic migrations applied.")

def backup_db():
    if not DB_PATH.exists():
        raise SystemExit("Database file not found to backup.")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    dest = BACKUP_DIR / f"sokakik_{ts}.db"
    shutil.copy2(DB_PATH, dest)
    print(f"Backup created: {dest}")

def restore_db(backup_file):
    src = Path(backup_file)
    if not src.exists():
        raise SystemExit(f"Backup file {backup_file} not found.")
    shutil.copy2(src, DB_PATH)
    print(f"Restored {backup_file} -> {DB_PATH}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true", help="Create sqlite file")
    parser.add_argument("--migrate", action="store_true", help="Run alembic migrations")
    parser.add_argument("--backup", action="store_true", help="Create a backup copy")
    parser.add_argument("--restore", type=str, help="Restore DB from backup file")
    args = parser.parse_args()

    if args.init:
        init_db()
    if args.migrate:
        run_migrations()
    if args.backup:
        backup_db()
    if args.restore:
        restore_db(args.restore)

if __name__ == "__main__":
    main()
