"""Keep the client's "I don't have this" request on the requirement until staff decide.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('requirements') as batch:
        batch.add_column(sa.Column('client_request', sa.String(), nullable=False, server_default=''))
        batch.add_column(sa.Column('client_request_at', sa.Float(), nullable=False, server_default='0'))


def downgrade():
    with op.batch_alter_table('requirements') as batch:
        batch.drop_column('client_request_at')
        batch.drop_column('client_request')
