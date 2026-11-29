"""Remember the last authenticator time step each staff user signed in with.

A code is accepted only for a step later than the last one used (RFC 6238 §5.2), so an
older code that is still inside the ±1 step window cannot be replayed after a newer one.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('staff_users') as batch:
        batch.add_column(sa.Column('totp_last_step', sa.BigInteger(), nullable=True))


def downgrade():
    with op.batch_alter_table('staff_users') as batch:
        batch.drop_column('totp_last_step')
