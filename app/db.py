import logging
import time
import uuid
from pathlib import Path
from sqlalchemy import create_engine, event, inspect, text, BigInteger, Boolean, String, Integer, Float, JSON, UniqueConstraint, ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

logger = logging.getLogger(__name__)
MIGRATIONS = Path(__file__).resolve().parent.parent / 'migrations'
BASELINE_REVISION = '0001'

def uid():
    return uuid.uuid4().hex

class Base(DeclarativeBase):
    pass

class Client(Base):
    __tablename__ = 'clients'
    __table_args__ = (UniqueConstraint('partner_identifier', name='uq_clients_partner_identifier'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String)
    identifier: Mapped[str] = mapped_column(String, unique=True)
    entity_type: Mapped[str] = mapped_column(String, default='person')
    sector: Mapped[str] = mapped_column(String, default='services')
    phone: Mapped[str] = mapped_column(String, default='')
    email: Mapped[str] = mapped_column(String, default='')
    license: Mapped[str] = mapped_column(String, default='')
    occupation: Mapped[str] = mapped_column(String, default='')
    needs_capital: Mapped[bool] = mapped_column(default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # v0.3 (0008): the office's own file number, when the client list has one beside the ID.
    file_number: Mapped[str | None] = mapped_column(String, nullable=True)
    # v0.3 (0009): a second person on the client's file (a couple's file): the partner's ID number
    # and name, both optional. A number belongs to one client or one partner only (app/people.py).
    partner_identifier: Mapped[str | None] = mapped_column(String, nullable=True)
    partner_name: Mapped[str | None] = mapped_column(String, nullable=True)

class Case(Base):
    __tablename__ = 'cases'
    __table_args__ = (UniqueConstraint('client_id', 'year'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    client_id: Mapped[str] = mapped_column(ForeignKey('clients.id'))
    year: Mapped[int] = mapped_column(Integer)
    profit_agorot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profit_source: Mapped[str] = mapped_column(String, default='')
    version: Mapped[int] = mapped_column(Integer, default=1)
    closed: Mapped[bool] = mapped_column(default=False)

class Contact(Base):
    __tablename__ = 'contacts'
    __table_args__ = (UniqueConstraint('email', name='uq_contacts_email'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    phone: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String)
    active: Mapped[bool] = mapped_column(default=True)
    # Lower-case. A contact may be reachable by phone, by email or both.
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    # The client this contact was enrolled for; grants still decide access.
    client_id: Mapped[str | None] = mapped_column(
        ForeignKey('clients.id', name='fk_contacts_client_id'), nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)

class Grant(Base):
    __tablename__ = 'grants'
    __table_args__ = (UniqueConstraint('contact_id', 'case_id'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    contact_id: Mapped[str] = mapped_column(ForeignKey('contacts.id'))
    case_id: Mapped[str] = mapped_column(ForeignKey('cases.id'))
    can_view_documents: Mapped[bool] = mapped_column(default=False)

class Requirement(Base):
    __tablename__ = 'requirements'
    # v0.2 (0006): `occurrence` numbers lines of one kind, owner and issuer (1, 2, …).
    __table_args__ = (UniqueConstraint('case_id', 'kind', 'owner_identifier', 'issuer', 'occurrence',
                                       name='uq_requirements_line'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    case_id: Mapped[str] = mapped_column(ForeignKey('cases.id'))
    kind: Mapped[str] = mapped_column(String)
    label: Mapped[str] = mapped_column(String)
    owner_identifier: Mapped[str] = mapped_column(String)
    issuer: Mapped[str] = mapped_column(String, default='')
    status: Mapped[str] = mapped_column(String, default='missing')
    reason: Mapped[str] = mapped_column(String, default='')
    document_id: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # v0.2 (0003): the client's pending "I don't have this" text, until staff decide.
    client_request: Mapped[str] = mapped_column(String, default='')
    client_request_at: Mapped[float] = mapped_column(Float, default=0)
    occurrence: Mapped[int] = mapped_column(Integer, default=1)

class Document(Base):
    __tablename__ = 'documents'
    __table_args__ = (UniqueConstraint('case_id','sha256'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    case_id: Mapped[str | None] = mapped_column(ForeignKey('cases.id'), nullable=True)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey('contacts.id'), nullable=True)
    filename: Mapped[str] = mapped_column(String)
    sha256: Mapped[str] = mapped_column(String, index=True)
    mime: Mapped[str] = mapped_column(String)
    byte_count: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default='queued')
    requirement_id: Mapped[str | None] = mapped_column(ForeignKey('requirements.id'), nullable=True)
    proposal: Mapped[dict] = mapped_column(JSON, default=dict)
    explanation: Mapped[str] = mapped_column(String, default='')
    version: Mapped[int] = mapped_column(Integer, default=1)
    supersedes: Mapped[str | None] = mapped_column(ForeignKey('documents.id'), nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    # v0.2: how it arrived, who sent it, what local analysis found (staff only).
    channel: Mapped[str] = mapped_column(String, default='')
    entry: Mapped[str] = mapped_column(String, default='direct')
    sender: Mapped[str] = mapped_column(String, default='')
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    suggestion: Mapped[dict] = mapped_column(JSON, default=dict)
    assigned_by: Mapped[str] = mapped_column(String, default='')
    # v0.2 (0005): a stable code for `explanation` (app/explanations.py).
    explanation_code: Mapped[str] = mapped_column(String, default='')

class Intake(Base):
    __tablename__ = 'intakes'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    key: Mapped[str] = mapped_column(String, unique=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey('documents.id'), nullable=True)
    source: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String, default='received')
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    message_id: Mapped[str] = mapped_column(String, default='', index=True)
    sender: Mapped[str] = mapped_column(String, default='')
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[float] = mapped_column(Float, default=0)
    error: Mapped[str] = mapped_column(String, default='')
    # v0.2 (0005): when staff marked this problem as handled (0 = still open).
    acknowledged_at: Mapped[float] = mapped_column(Float, default=0)

class Job(Base):
    __tablename__ = 'jobs'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey('documents.id'), unique=True)
    status: Mapped[str] = mapped_column(String, default='pending', index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_until: Mapped[float] = mapped_column(Float, default=0)
    error: Mapped[str] = mapped_column(String, default='')

class AuthSession(Base):
    __tablename__ = 'sessions'
    digest: Mapped[str] = mapped_column(String, primary_key=True)
    role: Mapped[str] = mapped_column(String)
    actor_id: Mapped[str] = mapped_column(String)
    csrf: Mapped[str] = mapped_column(String)
    expires_at: Mapped[float] = mapped_column(Float)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)

class Challenge(Base):
    __tablename__ = 'challenges'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    contact_id: Mapped[str | None] = mapped_column(ForeignKey('contacts.id'), nullable=True)
    phone_digest: Mapped[str] = mapped_column(String, index=True)
    code_digest: Mapped[str] = mapped_column(String)
    expires_at: Mapped[float] = mapped_column(Float)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(default=False)

class Audit(Base):
    __tablename__ = 'audit'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    actor: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    object_id: Mapped[str] = mapped_column(String)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)

class Packet(Base):
    __tablename__ = 'packets'
    __table_args__ = (UniqueConstraint('case_id','digest'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    case_id: Mapped[str] = mapped_column(ForeignKey('cases.id'))
    case_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default='prepared')
    result: Mapped[dict] = mapped_column(JSON, default=dict)

class SimulatedOperation(Base):
    __tablename__ = 'simulated_operations'
    operation_id: Mapped[str] = mapped_column(String, primary_key=True)
    digest: Mapped[str] = mapped_column(String)
    result: Mapped[dict] = mapped_column(JSON)

class ImportBatch(Base):
    __tablename__ = 'import_batches'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    year: Mapped[int] = mapped_column(Integer)
    rows: Mapped[list] = mapped_column(JSON)
    diff: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String, default='preview')

class StaffUser(Base):
    __tablename__ = 'staff_users'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    username: Mapped[str] = mapped_column(String, unique=True)
    display_name: Mapped[str] = mapped_column(String, default='')
    password_hash: Mapped[str] = mapped_column(String, default='')
    role: Mapped[str] = mapped_column(String, default='staff')
    active: Mapped[bool] = mapped_column(default=True)
    must_change_password: Mapped[bool] = mapped_column(default=False)
    totp_secret: Mapped[str | None] = mapped_column(String, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(default=False)
    # v0.2 (0004): the last authenticator time step accepted; older or equal steps are refused.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[float] = mapped_column(Float, default=0)
    password_changed_at: Mapped[float] = mapped_column(Float, default=0)
    last_login_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)

class AuthEvent(Base):
    __tablename__ = 'auth_events'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    key_digest: Mapped[str] = mapped_column(String, index=True)
    kind: Mapped[str] = mapped_column(String)
    created_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)

class ConnectorState(Base):
    __tablename__ = 'connector_state'
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time)





# v0.3 (0008), office-backend: staff corrections and staff notes (spec section 5).
class Correction(Base):
    """One staff action on a document compared with what the system proposed, per field.

    Values are codes, booleans and catalog kind codes only: never text, names, issuers or ID
    numbers. For the owner only equality is stored."""
    __tablename__ = 'corrections'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey('documents.id'), index=True)
    run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    actor_id: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    at: Mapped[float] = mapped_column(Float, default=time.time, index=True)
    kind_equal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    year_equal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    owner_equal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    line_equal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    category: Mapped[str] = mapped_column(String)
    # Who had filed the document before this action: auto, staff or none.
    prior: Mapped[str] = mapped_column(String, default='none')
    # Catalog kind codes, for the confusion between the local reading, the reader and staff.
    kind_local: Mapped[str | None] = mapped_column(String, nullable=True)
    kind_reader: Mapped[str | None] = mapped_column(String, nullable=True)
    kind_staff: Mapped[str | None] = mapped_column(String, nullable=True)
    # Which stages got it wrong: local, reader, owner, filing (codes).
    wrong_stages: Mapped[list] = mapped_column(JSON, default=list)
    # v0.3 (0009): staff filed it under a client with no partner entered, and the document's person
    # ID belongs to nobody known: probably the partner, not yet entered on the client's file.
    partner_suspected: Mapped[bool] = mapped_column(Boolean, default=False)


class StaffNote(Base):
    """A staff member's own note about a document or the system. Admin-only; never in a report or log."""
    __tablename__ = 'staff_notes'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    document_id: Mapped[str | None] = mapped_column(ForeignKey('documents.id'), nullable=True, index=True)
    text: Mapped[str] = mapped_column(String(2000))
    actor_id: Mapped[str] = mapped_column(String)
    at: Mapped[float] = mapped_column(Float, default=time.time)
    status: Mapped[str] = mapped_column(String, default='open')
    closed_by: Mapped[str | None] = mapped_column(String, nullable=True)
    closed_at: Mapped[float | None] = mapped_column(Float, nullable=True)


def _alembic_config(connection=None):
    from alembic.config import Config
    config = Config()
    config.set_main_option('script_location', str(MIGRATIONS))
    config.attributes['connection'] = connection
    return config


def head_revision() -> str:
    from alembic.script import ScriptDirectory
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def current_revision(connection) -> str | None:
    from alembic.runtime.migration import MigrationContext
    return MigrationContext.configure(connection).get_current_revision()


def run_migrations(engine, revision='head'):
    """Bring the schema to `revision`.

    An empty database is upgraded from base. A database made by the v0.1.0 `create_all`
    (it has `clients` but no `alembic_version`) is stamped `0001` first, then upgraded.
    """
    from alembic import command
    sqlite = engine.dialect.name == 'sqlite'
    with engine.connect() as connection:
        if sqlite:
            # Batch mode recreates tables; foreign keys must be off while it does.
            connection.exec_driver_sql('PRAGMA foreign_keys=OFF')
            connection.commit()
        try:
            with connection.begin():
                if engine.dialect.name == 'postgresql':
                    # Two processes starting together must not migrate at the same time.
                    connection.execute(text('SELECT pg_advisory_xact_lock(724163)'))
                tables = set(inspect(connection).get_table_names())
                config = _alembic_config(connection)
                if 'clients' in tables and 'alembic_version' not in tables:
                    logger.info('Legacy v0.1.0 schema found; stamping %s', BASELINE_REVISION)
                    command.stamp(config, BASELINE_REVISION)
                command.upgrade(config, revision)
            if sqlite:
                problems = connection.exec_driver_sql('PRAGMA foreign_key_check').fetchall()
                connection.commit()
                if problems:
                    raise RuntimeError(f'Foreign key check failed after migration ({len(problems)} rows)')
        finally:
            if sqlite:
                connection.rollback()
                connection.exec_driver_sql('PRAGMA foreign_keys=ON')
                connection.commit()


def make_engine(settings):
    args = {'check_same_thread': False, 'timeout': 20} if settings.database_url.startswith('sqlite') else {}
    # hide_parameters: database errors never print row values (ID numbers, names) into logs.
    engine = create_engine(settings.database_url, connect_args=args, pool_pre_ping=True, hide_parameters=True)
    if settings.database_url.startswith('sqlite'):
        @event.listens_for(engine, 'connect')
        def pragma(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')
            connection.execute('PRAGMA journal_mode=WAL')
    return engine


def database(settings, migrate=True):
    engine = make_engine(settings)
    if migrate:
        run_migrations(engine)
    return engine, sessionmaker(engine, expire_on_commit=False)

def audit(db, actor, action, object_id, **details):
    db.add(Audit(actor=actor, action=action, object_id=object_id, details=details))


class PipelineRun(Base):
    """One row per processing attempt (v0.3, migration 0007). Codes, numbers and booleans only:
    never document text, names, issuers or ID numbers."""
    __tablename__ = 'pipeline_runs'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(String, index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[float] = mapped_column(Float, index=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    stage_ms: Mapped[dict] = mapped_column(JSON, default=dict)
    channel: Mapped[str] = mapped_column(String, default='')
    local: Mapped[dict] = mapped_column(JSON, default=dict)
    route_allowed: Mapped[bool | None] = mapped_column(nullable=True)
    route_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    reader_outcome: Mapped[str | None] = mapped_column(String, nullable=True)
    reader_model: Mapped[str | None] = mapped_column(String, nullable=True)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    judge_verdict: Mapped[str | None] = mapped_column(String, nullable=True)
    judge_checks: Mapped[list] = mapped_column(JSON, default=list)
    decision_code: Mapped[str | None] = mapped_column(String, nullable=True)
    filed: Mapped[bool] = mapped_column(default=False)
    requirement_id: Mapped[str | None] = mapped_column(String, nullable=True)
    error_stage: Mapped[str | None] = mapped_column(String, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String, nullable=True)
