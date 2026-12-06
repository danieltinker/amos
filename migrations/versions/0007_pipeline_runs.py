"""pipeline_runs: one row per processing attempt, codes, numbers and booleans only (v0.3 §4).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'pipeline_runs',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('document_id', sa.String(), nullable=False),
        sa.Column('attempt', sa.Integer(), nullable=False),
        sa.Column('started_at', sa.Float(), nullable=False),
        sa.Column('finished_at', sa.Float(), nullable=True),
        sa.Column('stage_ms', sa.JSON(), nullable=False),
        sa.Column('channel', sa.String(), nullable=False),
        sa.Column('local', sa.JSON(), nullable=False),
        sa.Column('route_allowed', sa.Boolean(), nullable=True),
        sa.Column('route_reason', sa.String(), nullable=True),
        sa.Column('reader_outcome', sa.String(), nullable=True),
        sa.Column('reader_model', sa.String(), nullable=True),
        sa.Column('tokens_in', sa.Integer(), nullable=False),
        sa.Column('tokens_out', sa.Integer(), nullable=False),
        sa.Column('judge_verdict', sa.String(), nullable=True),
        sa.Column('judge_checks', sa.JSON(), nullable=False),
        sa.Column('decision_code', sa.String(), nullable=True),
        sa.Column('filed', sa.Boolean(), nullable=False),
        sa.Column('requirement_id', sa.String(), nullable=True),
        sa.Column('error_stage', sa.String(), nullable=True),
        sa.Column('error_type', sa.String(), nullable=True),
    )
    op.create_index('ix_pipeline_runs_document_id', 'pipeline_runs', ['document_id'])
    op.create_index('ix_pipeline_runs_started_at', 'pipeline_runs', ['started_at'])


def downgrade():
    op.drop_index('ix_pipeline_runs_started_at', table_name='pipeline_runs')
    op.drop_index('ix_pipeline_runs_document_id', table_name='pipeline_runs')
    op.drop_table('pipeline_runs')
