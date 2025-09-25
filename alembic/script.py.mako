## Auto-generated migration template for Alembic
"""${message if message else ""}

Revision ID: ${rev_id}
Revises: ${down_revision if down_revision else None}
Create Date: ${create_date}
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "${rev_id}"
down_revision = ${repr(down_revision) if down_revision else None}
branch_labels = None
depends_on = None


def upgrade():
% if upgrades:
${upgrades}
% else:
    pass
% endif


def downgrade():
% if downgrades:
${downgrades}
% else:
    pass
% endif
