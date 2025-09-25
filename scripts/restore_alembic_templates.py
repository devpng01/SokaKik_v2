#!/usr/bin/env python3
# scripts/restore_alembic_templates.py
"""
Restore missing Alembic template files (e.g. script.py.mako) into the project's alembic directory.

Usage (from repo root, venv active):
  python scripts/restore_alembic_templates.py

After running:
  python scripts/alembic_runner.py -- revision --autogenerate -m "create job_runs table"
"""

import sys
import os
from pathlib import Path
import shutil

def find_alembic_package():
    try:
        import alembic
    except Exception as e:
        print("alembic package not importable. Install it in the venv: pip install alembic", file=sys.stderr)
        raise SystemExit(1)
    pkg_path = Path(alembic.__file__).resolve().parent
    return pkg_path

def copy_templates(target_alembic_dir: Path):
    pkg_path = find_alembic_package()
    # Common locations in alembic package for templates
    candidate_templates = [
        pkg_path / "templates" / "script.py.mako",
        pkg_path / "script.py.mako",               # fallback older structure
    ]
    found = None
    for p in candidate_templates:
        if p.exists():
            found = p
            break
    if not found:
        print("Could not find script.py.mako in installed alembic package; please reinstall alembic.", file=sys.stderr)
        raise SystemExit(2)

    target_alembic_dir.mkdir(parents=True, exist_ok=True)
    dest = target_alembic_dir / "script.py.mako"
    shutil.copyfile(found, dest)
    print(f"Copied {found} -> {dest}")

    # also copy other commonly missing template files if present
    extra = ["env.py.mako", "script.py.mako"]
    templates_dir = found.parent
    for fname in ("env.py.mako", "script.py.mako", "alembic.ini.mako"):
        src = templates_dir / fname
        if src.exists():
            dst = target_alembic_dir / fname
            if not dst.exists():
                shutil.copyfile(src, dst)
                print(f"Copied {src} -> {dst}")

def main():
    repo_root = Path.cwd()
    project_alembic = repo_root / "alembic"
    # If user has project alembic dir but missing template, we still place file there
    if not project_alembic.exists():
        print(f"No project alembic/ directory found. Creating {project_alembic}")
        project_alembic.mkdir(parents=True, exist_ok=True)
    copy_templates(project_alembic)
    print("Templates restored. Re-run your alembic revision command now.")

if __name__ == "__main__":
    main()
