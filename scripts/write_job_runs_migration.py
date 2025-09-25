#!/usr/bin/env python3
# scripts/write_job_runs_migration.py
"""
Create a correctly-named Alembic migration file that creates job_runs table.

Usage (from repo root, venv active):
  python scripts/write_job_runs_migration.py

Then apply it:
  python scripts/alembic_runner.py -- upgrade head
"""

import os
import uuid
from datetime import datetime
from pathlib import Path

REV_PREFIX = datetime.utcnow().strftime("%Y%m%d%H%M%S")
# You can also use a UUID if you prefer:
rev_id = REV_PREFIX + "_" + uuid.uuid4().hex[:8]
fname = f"{rev_id}_create_job_runs_table.py"
out_dir = Path("migrations") / "versions"
out_dir.mkdir(parents=True, exist_ok=True)
path = out_dir / fname

content = f'''"""create job_runs table

Revision ID: {rev_id}
Revises: 
Create Date: {datetime.utcnow().isoformat()}
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "{rev_id}"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "job_runs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("task", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="queued"),
        sa.Column("meta_json", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.text("(CURRENT_TIMESTAMP)")),
        sa.Column("started_at", sa.DateTime, nullable=True),
        sa.Column("finished_at", sa.DateTime, nullable=True),
    )


def downgrade():
    op.drop_table("job_runs")
'''

if path.exists():
    print("Migration file already exists:", path)
else:
    path.write_text(content, encoding="utf-8")
    print("Wrote migration file:", path)

print("\nNext steps:")
print("  1) Run: python scripts/alembic_runner.py -- upgrade head")
print("  2) Verify: python - <<'PY'\nimport sqlite3\nc=sqlite3.connect('data/sokakik.db')\nprint([r for r in c.execute(\"SELECT name FROM sqlite_master WHERE type='table' AND name='job_runs'\")])\nc.close()\nPY")
