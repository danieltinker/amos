"""A second person on a client's file: the partner's ID number and name (both optional), and a
`corrections.partner_suspected` flag for "probably a partner not yet entered".

The partner's number is unique among partners (`uq_clients_partner_identifier`); that it is not
also some client's own number is enforced by the application (app/people.py).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('clients') as batch:
        batch.add_column(sa.Column('partner_identifier', sa.String(), nullable=True))
        batch.add_column(sa.Column('partner_name', sa.String(), nullable=True))
        batch.create_unique_constraint('uq_clients_partner_identifier', ['partner_identifier'])
    with op.batch_alter_table('corrections') as batch:
        batch.add_column(sa.Column('partner_suspected', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table('corrections') as batch:
        batch.drop_column('partner_suspected')
    with op.batch_alter_table('clients') as batch:
        batch.drop_constraint('uq_clients_partner_identifier', type_='unique')
        batch.drop_column('partner_name')
        batch.drop_column('partner_identifier')
