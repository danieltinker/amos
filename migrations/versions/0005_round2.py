"""Fix round 2: a code beside each document explanation; acknowledged intake problems.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('documents') as batch:
        batch.add_column(sa.Column('explanation_code', sa.String(), nullable=False, server_default=''))
    with op.batch_alter_table('intakes') as batch:
        batch.add_column(sa.Column('acknowledged_at', sa.Float(), nullable=False, server_default='0'))


def downgrade():
    with op.batch_alter_table('intakes') as batch:
        batch.drop_column('acknowledged_at')
    with op.batch_alter_table('documents') as batch:
        batch.drop_column('explanation_code')
