"""v0.2: channels and analysis on documents, contact email, intake retries, staff users,
login throttling and connector state (docs/plan/V0_2_SPEC.md §3).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

EMPTY_JSON = sa.text("'{}'")


def _documents():
    with op.batch_alter_table('documents') as batch:
        batch.add_column(sa.Column('channel', sa.String(), nullable=False, server_default=''))
        batch.add_column(sa.Column('entry', sa.String(), nullable=False, server_default='direct'))
        batch.add_column(sa.Column('sender', sa.String(), nullable=False, server_default=''))
        batch.add_column(sa.Column('meta', sa.JSON(), nullable=False, server_default=EMPTY_JSON))
        batch.add_column(sa.Column('analysis', sa.JSON(), nullable=False, server_default=EMPTY_JSON))
        batch.add_column(sa.Column('suggestion', sa.JSON(), nullable=False, server_default=EMPTY_JSON))
        batch.add_column(sa.Column('assigned_by', sa.String(), nullable=False, server_default=''))
    # Backfill from the delivering authority (v0.1.0 WhatsApp documents came from the simulator).
    op.execute("UPDATE documents SET channel = CASE source WHEN 'portal' THEN 'portal' "
               "WHEN 'office' THEN 'paper' WHEN 'whatsapp' THEN 'whatsapp' ELSE channel END")
    op.execute("UPDATE documents SET entry = CASE source WHEN 'portal' THEN 'portal' "
               "WHEN 'office' THEN 'manual' WHEN 'whatsapp' THEN 'test' ELSE entry END")


def _contacts():
    with op.batch_alter_table('contacts') as batch:
        batch.alter_column('phone', existing_type=sa.String(), nullable=True)
        batch.add_column(sa.Column('email', sa.String(), nullable=True))
        batch.add_column(sa.Column('client_id', sa.String(), nullable=True))
        batch.create_foreign_key('fk_contacts_client_id', 'clients', ['client_id'], ['id'])
        batch.add_column(sa.Column('created_at', sa.Float(), nullable=False, server_default='0'))
        batch.create_unique_constraint('uq_contacts_email', ['email'])


def _intakes():
    with op.batch_alter_table('intakes') as batch:
        batch.add_column(sa.Column('message_id', sa.String(), nullable=False, server_default=''))
        batch.add_column(sa.Column('sender', sa.String(), nullable=False, server_default=''))
        batch.add_column(sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'))
        batch.add_column(sa.Column('next_attempt_at', sa.Float(), nullable=False, server_default='0'))
        batch.add_column(sa.Column('error', sa.String(), nullable=False, server_default=''))
        batch.create_index('ix_intakes_message_id', ['message_id'])
    op.execute("UPDATE intakes SET status = 'awaiting_media' WHERE status = 'awaiting_connector'")


def _sessions():
    with op.batch_alter_table('sessions') as batch:
        batch.add_column(sa.Column('created_at', sa.Float(), nullable=False, server_default='0'))


def _new_tables():
    op.create_table(
        'staff_users',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('username', sa.String(), nullable=False),
        sa.Column('display_name', sa.String(), nullable=False),
        sa.Column('password_hash', sa.String(), nullable=False),
        sa.Column('role', sa.String(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('must_change_password', sa.Boolean(), nullable=False),
        sa.Column('totp_secret', sa.String(), nullable=True),
        sa.Column('totp_enabled', sa.Boolean(), nullable=False),
        sa.Column('failed_attempts', sa.Integer(), nullable=False),
        sa.Column('locked_until', sa.Float(), nullable=False),
        sa.Column('password_changed_at', sa.Float(), nullable=False),
        sa.Column('last_login_at', sa.Float(), nullable=True),
        sa.Column('created_at', sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('username'),
    )
    op.create_table(
        'auth_events',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('key_digest', sa.String(), nullable=False),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('created_at', sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_auth_events_key_digest', 'auth_events', ['key_digest'])
    op.create_index('ix_auth_events_created_at', 'auth_events', ['created_at'])
    op.create_table(
        'connector_state',
        sa.Column('key', sa.String(), nullable=False),
        sa.Column('value', sa.JSON(), nullable=False),
        sa.Column('updated_at', sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )


def upgrade():
    _documents()
    _contacts()
    _intakes()
    _sessions()
    _new_tables()


def downgrade():
    op.drop_table('connector_state')
    op.drop_index('ix_auth_events_created_at', table_name='auth_events')
    op.drop_index('ix_auth_events_key_digest', table_name='auth_events')
    op.drop_table('auth_events')
    op.drop_table('staff_users')
    with op.batch_alter_table('sessions') as batch:
        batch.drop_column('created_at')
    op.execute("UPDATE intakes SET status = 'awaiting_connector' WHERE status = 'awaiting_media'")
    with op.batch_alter_table('intakes') as batch:
        batch.drop_index('ix_intakes_message_id')
        for column in ['error', 'next_attempt_at', 'attempts', 'sender', 'message_id']:
            batch.drop_column(column)
    with op.batch_alter_table('contacts') as batch:
        batch.drop_constraint('fk_contacts_client_id', type_='foreignkey')
        batch.drop_constraint('uq_contacts_email', type_='unique')
        for column in ['created_at', 'client_id', 'email']:
            batch.drop_column(column)
        batch.alter_column('phone', existing_type=sa.String(), nullable=False)
    with op.batch_alter_table('documents') as batch:
        for column in ['assigned_by', 'suggestion', 'analysis', 'meta', 'sender', 'entry', 'channel']:
            batch.drop_column(column)
