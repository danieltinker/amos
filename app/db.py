import time
import uuid
from sqlalchemy import create_engine, event, String, Integer, Float, Text, JSON, UniqueConstraint, ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

def uid():
    return uuid.uuid4().hex

class Base(DeclarativeBase):
    pass

class Client(Base):
    __tablename__ = 'clients'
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
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    phone: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    active: Mapped[bool] = mapped_column(default=True)

class Grant(Base):
    __tablename__ = 'grants'
    __table_args__ = (UniqueConstraint('contact_id', 'case_id'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    contact_id: Mapped[str] = mapped_column(ForeignKey('contacts.id'))
    case_id: Mapped[str] = mapped_column(ForeignKey('cases.id'))
    can_view_documents: Mapped[bool] = mapped_column(default=False)

class Requirement(Base):
    __tablename__ = 'requirements'
    __table_args__ = (UniqueConstraint('case_id', 'kind', 'owner_identifier', 'issuer'),)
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

class Intake(Base):
    __tablename__ = 'intakes'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    key: Mapped[str] = mapped_column(String, unique=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey('documents.id'), nullable=True)
    source: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String, default='received')
    created_at: Mapped[float] = mapped_column(Float, default=time.time)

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

def database(settings):
    args = {'check_same_thread': False, 'timeout': 20} if settings.database_url.startswith('sqlite') else {}
    engine = create_engine(settings.database_url, connect_args=args, pool_pre_ping=True)
    if settings.database_url.startswith('sqlite'):
        @event.listens_for(engine, 'connect')
        def pragma(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')
            connection.execute('PRAGMA journal_mode=WAL')
    Base.metadata.create_all(engine)
    return engine, sessionmaker(engine, expire_on_commit=False)

def audit(db, actor, action, object_id, **details):
    db.add(Audit(actor=actor, action=action, object_id=object_id, details=details))
