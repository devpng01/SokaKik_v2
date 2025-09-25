# alembic/versions/0001_create_sokakik_tables.py
"""create sokakik base tables

Revision ID: 0001_create_sokakik_tables
Revises: 
Create Date: 2025-09-24 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = '0001_create_sokakik_tables'
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        'matches',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('league', sa.String(32), nullable=False, index=True),
        sa.Column('season', sa.String(16), nullable=False, index=True),
        sa.Column('round_number', sa.Integer, index=True),
        sa.Column('home_team', sa.String(128), nullable=False, index=True),
        sa.Column('away_team', sa.String(128), nullable=False, index=True),
        sa.Column('scheduled_utc', sa.DateTime, index=True),
        sa.Column('home_score', sa.Integer),
        sa.Column('away_score', sa.Integer),
        sa.Column('result', sa.String(4)),
        sa.Column('odds_home', sa.Float),
        sa.Column('odds_draw', sa.Float),
        sa.Column('odds_away', sa.Float),
        sa.Column('odds_over_2_5', sa.Float),
        sa.Column('odds_under_2_5', sa.Float),
        sa.Column('ah_line', sa.Float),
        sa.Column('odds_ah_home', sa.Float),
        sa.Column('odds_ah_away', sa.Float),
        sa.Column('source', sa.String(64)),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now())
    )
    op.create_table(
        'understat_stats',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('league', sa.String(32), nullable=False, index=True),
        sa.Column('season', sa.String(16), nullable=False, index=True),
        sa.Column('team', sa.String(128), nullable=False, index=True),
        sa.Column('m', sa.Integer),
        sa.Column('w', sa.Integer),
        sa.Column('d', sa.Integer),
        sa.Column('l', sa.Integer),
        sa.Column('g', sa.Integer),
        sa.Column('ga', sa.Integer),
        sa.Column('pts', sa.Integer),
        sa.Column('xg', sa.Float),
        sa.Column('xga', sa.Float),
        sa.Column('xpts', sa.Float),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now())
    )
    op.create_table(
        'predictions',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('match_id', sa.Integer, sa.ForeignKey('matches.id', ondelete='CASCADE'), index=True, nullable=False),
        sa.Column('market', sa.String(32), nullable=False, index=True),
        sa.Column('model_version', sa.String(64), nullable=False),
        sa.Column('prob_home', sa.Float),
        sa.Column('prob_draw', sa.Float),
        sa.Column('prob_away', sa.Float),
        sa.Column('prob_yes', sa.Float),
        sa.Column('confidence', sa.String(16), index=True),
        sa.Column('notes', sa.String(512)),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now())
    )
    op.create_table(
        'value_bets',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('match_id', sa.Integer, sa.ForeignKey('matches.id', ondelete='CASCADE'), index=True, nullable=False),
        sa.Column('market', sa.String(32), nullable=False),
        sa.Column('selection', sa.String(64), nullable=False),
        sa.Column('odds', sa.Float, nullable=False),
        sa.Column('implied', sa.Float, nullable=False),
        sa.Column('model_prob', sa.Float, nullable=False),
        sa.Column('ev', sa.Float, nullable=False),
        sa.Column('stake', sa.Float),
        sa.Column('result', sa.String(16)),
        sa.Column('profit', sa.Float),
        sa.Column('round_number', sa.Integer, index=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
        sa.Column('resolved_at', sa.DateTime)
    )
    op.create_table(
        'model_versions',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('name', sa.String(64), nullable=False, unique=True),
        sa.Column('market', sa.String(32), nullable=False),
        sa.Column('metadata_json', sa.String(1024)),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now())
    )
    op.create_table(
        'event_logs',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('level', sa.String(16), nullable=False, index=True),
        sa.Column('message', sa.String(1024), nullable=False),
        sa.Column('meta', sa.String(2048)),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now(), index=True)
    )

def downgrade():
    op.drop_table('event_logs')
    op.drop_table('model_versions')
    op.drop_table('value_bets')
    op.drop_table('predictions')
    op.drop_table('understat_stats')
    op.drop_table('matches')
