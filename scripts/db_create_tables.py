#!/usr/bin/env python3
"""
scripts/db_create_tables.py

Creates DB tables via SQLAlchemy models. Safe to run from repo root.
Usage:
    python scripts/db_create_tables.py
    or
    python -m scripts.db_create_tables
"""
import sys
from pathlib import Path

# ensure repo root is on sys.path so 'import app' resolves when running the script directly
repo_root = Path(__file__).resolve().parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from app import create_app, db

def main():
    app = create_app()
    with app.app_context():
        db.create_all()
        print("DB tables created/verified")

if __name__ == "__main__":
    main()
