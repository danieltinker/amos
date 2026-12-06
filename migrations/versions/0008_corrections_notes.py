"""v0.3 office records: staff corrections, staff notes and the client's file number.

- `corrections`: one row per staff action that files, moves, reassigns, removes, marks not
  relevant or approves a document, comparing the system's proposal with what the person did.
  Codes and booleans only (spec section 5).
- `staff_notes`: the office's feedback channel; admin-only, never in the learning report.
- `clients.file_number`: the office's own file number when the client list has one beside the ID.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'corrections',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('document_id', sa.String(), sa.ForeignKey('documents.id'), nullable=False),
        sa.Column('run_id', sa.String(), nullable=True),
        sa.Column('actor_id', sa.String(), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('at', sa.Float(), nullable=False),
        sa.Column('kind_equal', sa.Boolean(), nullable=True),
        sa.Column('year_equal', sa.Boolean(), nullable=True),
        sa.Column('owner_equal', sa.Boolean(), nullable=True),
        sa.Column('line_equal', sa.Boolean(), nullable=True),
        sa.Column('category', sa.String(), nullable=False),
        sa.Column('prior', sa.String(), nullable=False),
        sa.Column('kind_local', sa.String(), nullable=True),
        sa.Column('kind_reader', sa.String(), nullable=True),
        sa.Column('kind_staff', sa.String(), nullable=True),
        sa.Column('wrong_stages', sa.JSON(), nullable=False),
    )
    op.create_index('ix_corrections_document_id', 'corrections', ['document_id'])
    op.create_index('ix_corrections_at', 'corrections', ['at'])
    op.create_table(
        'staff_notes',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('document_id', sa.String(), sa.ForeignKey('documents.id'), nullable=True),
        sa.Column('text', sa.String(2000), nullable=False),
        sa.Column('actor_id', sa.String(), nullable=False),
        sa.Column('at', sa.Float(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('closed_by', sa.String(), nullable=True),
        sa.Column('closed_at', sa.Float(), nullable=True),
    )
    op.create_index('ix_staff_notes_document_id', 'staff_notes', ['document_id'])
    with op.batch_alter_table('clients') as batch:
        batch.add_column(sa.Column('file_number', sa.String(), nullable=True))


def downgrade():
    with op.batch_alter_table('clients') as batch:
        batch.drop_column('file_number')
    op.drop_index('ix_staff_notes_document_id', table_name='staff_notes')
    op.drop_table('staff_notes')
    op.drop_index('ix_corrections_at', table_name='corrections')
    op.drop_index('ix_corrections_document_id', table_name='corrections')
    op.drop_table('corrections')
