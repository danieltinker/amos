"""A line counter on requirements: two lines of one kind from one issuer for one person
(two accounts at one bank, two employers with one name). Existing rows get 1.

The unique key becomes (case_id, kind, owner_identifier, issuer, occurrence), named
`uq_requirements_line`. The old key was created unnamed in 0001, so it is found by its columns.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

OLD_COLUMNS = ['case_id', 'kind', 'owner_identifier', 'issuer']
NEW_NAME = 'uq_requirements_line'


def _old_constraint_name(bind):
    for constraint in sa.inspect(bind).get_unique_constraints('requirements'):
        if list(constraint['column_names']) == OLD_COLUMNS:
            return constraint['name']
    return None


def _reflected_with_named_key(bind, name):
    """SQLite: the reflected table, with the unnamed old key given a name batch mode can drop."""
    table = sa.Table('requirements', sa.MetaData(), autoload_with=bind)
    for constraint in list(table.constraints):
        if isinstance(constraint, sa.UniqueConstraint) and [c.name for c in constraint.columns] == OLD_COLUMNS:
            constraint.name = name
    return table


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite':
        table = _reflected_with_named_key(bind, 'uq_requirements_old')
        with op.batch_alter_table('requirements', copy_from=table, recreate='always') as batch:
            batch.drop_constraint('uq_requirements_old', type_='unique')
            batch.add_column(sa.Column('occurrence', sa.Integer(), nullable=False, server_default='1'))
            batch.create_unique_constraint(NEW_NAME, OLD_COLUMNS + ['occurrence'])
        return
    op.add_column('requirements', sa.Column('occurrence', sa.Integer(), nullable=False, server_default='1'))
    name = _old_constraint_name(bind)
    if name:
        op.drop_constraint(name, 'requirements', type_='unique')
    op.create_unique_constraint(NEW_NAME, 'requirements', OLD_COLUMNS + ['occurrence'])


def downgrade():
    # Fails if a second line of the same kind, owner and issuer exists: remove it first.
    bind = op.get_bind()
    if bind.dialect.name == 'sqlite':
        with op.batch_alter_table('requirements', recreate='always') as batch:
            batch.drop_constraint(NEW_NAME, type_='unique')
            batch.drop_column('occurrence')
            batch.create_unique_constraint('uq_requirements_old', OLD_COLUMNS)
        return
    op.drop_constraint(NEW_NAME, 'requirements', type_='unique')
    op.drop_column('requirements', 'occurrence')
    op.create_unique_constraint('requirements_case_id_kind_owner_identifier_issuer_key', 'requirements', OLD_COLUMNS)
