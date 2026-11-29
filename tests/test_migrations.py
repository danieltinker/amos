"""Migrations: the v0.1.0 baseline, the legacy stamp path and model/migration agreement.

Runs on SQLite and, with TIK_TEST_POSTGRES=1, on PostgreSQL (tests/conftest.py points
DATABASE_URL at a fresh database). Only the byte-for-byte schema comparison is SQLite-only.
"""
import sqlite3

import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import (Base, Contact, Document, Intake, Requirement, _alembic_config, current_revision,
                    head_revision, make_engine, run_migrations)
from app.main import create_app

# The schema v0.1.0's `Base.metadata.create_all` produced on SQLite, captured verbatim.
LEGACY_SCHEMA = [
    'CREATE TABLE clients (\n\tid VARCHAR NOT NULL, \n\tname VARCHAR NOT NULL, \n\tidentifier VARCHAR NOT NULL, \n\tentity_type VARCHAR NOT NULL, \n\tsector VARCHAR NOT NULL, \n\tphone VARCHAR NOT NULL, \n\temail VARCHAR NOT NULL, \n\tlicense VARCHAR NOT NULL, \n\toccupation VARCHAR NOT NULL, \n\tneeds_capital BOOLEAN NOT NULL, \n\tversion INTEGER NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (identifier)\n)',
    'CREATE TABLE contacts (\n\tid VARCHAR NOT NULL, \n\tphone VARCHAR NOT NULL, \n\tname VARCHAR NOT NULL, \n\tactive BOOLEAN NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (phone)\n)',
    'CREATE TABLE sessions (\n\tdigest VARCHAR NOT NULL, \n\trole VARCHAR NOT NULL, \n\tactor_id VARCHAR NOT NULL, \n\tcsrf VARCHAR NOT NULL, \n\texpires_at FLOAT NOT NULL, \n\tPRIMARY KEY (digest)\n)',
    'CREATE TABLE audit (\n\tid VARCHAR NOT NULL, \n\tactor VARCHAR NOT NULL, \n\taction VARCHAR NOT NULL, \n\tobject_id VARCHAR NOT NULL, \n\tdetails JSON NOT NULL, \n\tcreated_at FLOAT NOT NULL, \n\tPRIMARY KEY (id)\n)',
    'CREATE TABLE simulated_operations (\n\toperation_id VARCHAR NOT NULL, \n\tdigest VARCHAR NOT NULL, \n\tresult JSON NOT NULL, \n\tPRIMARY KEY (operation_id)\n)',
    'CREATE TABLE import_batches (\n\tid VARCHAR NOT NULL, \n\tyear INTEGER NOT NULL, \n\trows JSON NOT NULL, \n\tdiff JSON NOT NULL, \n\tstatus VARCHAR NOT NULL, \n\tPRIMARY KEY (id)\n)',
    'CREATE TABLE cases (\n\tid VARCHAR NOT NULL, \n\tclient_id VARCHAR NOT NULL, \n\tyear INTEGER NOT NULL, \n\tprofit_agorot INTEGER, \n\tprofit_source VARCHAR NOT NULL, \n\tversion INTEGER NOT NULL, \n\tclosed BOOLEAN NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (client_id, year), \n\tFOREIGN KEY(client_id) REFERENCES clients (id)\n)',
    'CREATE TABLE challenges (\n\tid VARCHAR NOT NULL, \n\tcontact_id VARCHAR, \n\tphone_digest VARCHAR NOT NULL, \n\tcode_digest VARCHAR NOT NULL, \n\texpires_at FLOAT NOT NULL, \n\tattempts INTEGER NOT NULL, \n\tused BOOLEAN NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(contact_id) REFERENCES contacts (id)\n)',
    'CREATE INDEX ix_challenges_phone_digest ON challenges (phone_digest)',
    'CREATE TABLE grants (\n\tid VARCHAR NOT NULL, \n\tcontact_id VARCHAR NOT NULL, \n\tcase_id VARCHAR NOT NULL, \n\tcan_view_documents BOOLEAN NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (contact_id, case_id), \n\tFOREIGN KEY(contact_id) REFERENCES contacts (id), \n\tFOREIGN KEY(case_id) REFERENCES cases (id)\n)',
    'CREATE TABLE requirements (\n\tid VARCHAR NOT NULL, \n\tcase_id VARCHAR NOT NULL, \n\tkind VARCHAR NOT NULL, \n\tlabel VARCHAR NOT NULL, \n\towner_identifier VARCHAR NOT NULL, \n\tissuer VARCHAR NOT NULL, \n\tstatus VARCHAR NOT NULL, \n\treason VARCHAR NOT NULL, \n\tdocument_id VARCHAR, \n\tversion INTEGER NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (case_id, kind, owner_identifier, issuer), \n\tFOREIGN KEY(case_id) REFERENCES cases (id)\n)',
    'CREATE TABLE packets (\n\tid VARCHAR NOT NULL, \n\tcase_id VARCHAR NOT NULL, \n\tcase_version INTEGER NOT NULL, \n\tpayload JSON NOT NULL, \n\tdigest VARCHAR NOT NULL, \n\tstatus VARCHAR NOT NULL, \n\tresult JSON NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (case_id, digest), \n\tFOREIGN KEY(case_id) REFERENCES cases (id)\n)',
    'CREATE TABLE documents (\n\tid VARCHAR NOT NULL, \n\tcase_id VARCHAR, \n\tcontact_id VARCHAR, \n\tfilename VARCHAR NOT NULL, \n\tsha256 VARCHAR NOT NULL, \n\tmime VARCHAR NOT NULL, \n\tbyte_count INTEGER NOT NULL, \n\tpages INTEGER NOT NULL, \n\tsource VARCHAR NOT NULL, \n\tstatus VARCHAR NOT NULL, \n\trequirement_id VARCHAR, \n\tproposal JSON NOT NULL, \n\texplanation VARCHAR NOT NULL, \n\tversion INTEGER NOT NULL, \n\tsupersedes VARCHAR, \n\tcreated_at FLOAT NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (case_id, sha256), \n\tFOREIGN KEY(case_id) REFERENCES cases (id), \n\tFOREIGN KEY(contact_id) REFERENCES contacts (id), \n\tFOREIGN KEY(requirement_id) REFERENCES requirements (id), \n\tFOREIGN KEY(supersedes) REFERENCES documents (id)\n)',
    'CREATE INDEX ix_documents_sha256 ON documents (sha256)',
    'CREATE TABLE intakes (\n\tid VARCHAR NOT NULL, \n\t"key" VARCHAR NOT NULL, \n\tdocument_id VARCHAR, \n\tsource VARCHAR NOT NULL, \n\tpayload JSON NOT NULL, \n\tstatus VARCHAR NOT NULL, \n\tcreated_at FLOAT NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE ("key"), \n\tFOREIGN KEY(document_id) REFERENCES documents (id)\n)',
    'CREATE TABLE jobs (\n\tid VARCHAR NOT NULL, \n\tdocument_id VARCHAR NOT NULL, \n\tstatus VARCHAR NOT NULL, \n\tattempts INTEGER NOT NULL, \n\tlease_until FLOAT NOT NULL, \n\terror VARCHAR NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (document_id), \n\tFOREIGN KEY(document_id) REFERENCES documents (id)\n)',
    'CREATE INDEX ix_jobs_status ON jobs (status)',
]

# The v0.1.0 models, frozen as plain tables. `create_all` on this metadata is what a v0.1.0
# installation did at startup, on any dialect.
LEGACY = sa.MetaData()
S, I, F, B, J = sa.String, sa.Integer, sa.Float, sa.Boolean, sa.JSON


def _col(name, kind, nullable=False, **kw):
    return sa.Column(name, kind(), nullable=nullable, **kw)


sa.Table('clients', LEGACY, _col('id', S, primary_key=True), _col('name', S), _col('identifier', S, unique=True),
         _col('entity_type', S), _col('sector', S), _col('phone', S), _col('email', S), _col('license', S),
         _col('occupation', S), _col('needs_capital', B), _col('version', I))
sa.Table('contacts', LEGACY, _col('id', S, primary_key=True), _col('phone', S, unique=True), _col('name', S),
         _col('active', B))
sa.Table('sessions', LEGACY, _col('digest', S, primary_key=True), _col('role', S), _col('actor_id', S),
         _col('csrf', S), _col('expires_at', F))
sa.Table('audit', LEGACY, _col('id', S, primary_key=True), _col('actor', S), _col('action', S),
         _col('object_id', S), _col('details', J), _col('created_at', F))
sa.Table('simulated_operations', LEGACY, _col('operation_id', S, primary_key=True), _col('digest', S),
         _col('result', J))
sa.Table('import_batches', LEGACY, _col('id', S, primary_key=True), _col('year', I), _col('rows', J),
         _col('diff', J), _col('status', S))
sa.Table('cases', LEGACY, _col('id', S, primary_key=True), sa.Column('client_id', S(), sa.ForeignKey('clients.id'), nullable=False),
         _col('year', I), _col('profit_agorot', I, nullable=True), _col('profit_source', S), _col('version', I),
         _col('closed', B), sa.UniqueConstraint('client_id', 'year'))
sa.Table('challenges', LEGACY, _col('id', S, primary_key=True),
         sa.Column('contact_id', S(), sa.ForeignKey('contacts.id'), nullable=True),
         _col('phone_digest', S, index=True), _col('code_digest', S), _col('expires_at', F), _col('attempts', I),
         _col('used', B))
sa.Table('grants', LEGACY, _col('id', S, primary_key=True),
         sa.Column('contact_id', S(), sa.ForeignKey('contacts.id'), nullable=False),
         sa.Column('case_id', S(), sa.ForeignKey('cases.id'), nullable=False), _col('can_view_documents', B),
         sa.UniqueConstraint('contact_id', 'case_id'))
sa.Table('requirements', LEGACY, _col('id', S, primary_key=True),
         sa.Column('case_id', S(), sa.ForeignKey('cases.id'), nullable=False), _col('kind', S), _col('label', S),
         _col('owner_identifier', S), _col('issuer', S), _col('status', S), _col('reason', S),
         _col('document_id', S, nullable=True), _col('version', I),
         sa.UniqueConstraint('case_id', 'kind', 'owner_identifier', 'issuer'))
sa.Table('packets', LEGACY, _col('id', S, primary_key=True),
         sa.Column('case_id', S(), sa.ForeignKey('cases.id'), nullable=False), _col('case_version', I),
         _col('payload', J), _col('digest', S), _col('status', S), _col('result', J),
         sa.UniqueConstraint('case_id', 'digest'))
sa.Table('documents', LEGACY, _col('id', S, primary_key=True),
         sa.Column('case_id', S(), sa.ForeignKey('cases.id'), nullable=True),
         sa.Column('contact_id', S(), sa.ForeignKey('contacts.id'), nullable=True), _col('filename', S),
         _col('sha256', S, index=True), _col('mime', S), _col('byte_count', I), _col('pages', I), _col('source', S),
         _col('status', S), sa.Column('requirement_id', S(), sa.ForeignKey('requirements.id'), nullable=True),
         _col('proposal', J), _col('explanation', S), _col('version', I),
         sa.Column('supersedes', S(), sa.ForeignKey('documents.id'), nullable=True), _col('created_at', F),
         sa.UniqueConstraint('case_id', 'sha256'))
sa.Table('intakes', LEGACY, _col('id', S, primary_key=True), _col('key', S, unique=True),
         sa.Column('document_id', S(), sa.ForeignKey('documents.id'), nullable=True), _col('source', S),
         _col('payload', J), _col('status', S), _col('created_at', F))
sa.Table('jobs', LEGACY, _col('id', S, primary_key=True),
         sa.Column('document_id', S(), sa.ForeignKey('documents.id'), nullable=False, unique=True),
         _col('status', S, index=True), _col('attempts', I), _col('lease_until', F), _col('error', S))


def _rows(table, *rows):
    return [dict(zip([c.name for c in LEGACY.tables[table].columns], row)) for row in rows]


def _populate_legacy(connection):
    """One row of every kind that matters, written through SQLAlchemy like v0.1.0 did."""
    t = LEGACY.tables
    connection.execute(t['clients'].insert(), _rows('clients', (
        'c1', 'לקוח בדיקה', '000000001', 'person', 'services', '972500000001', 'c1@example.invalid', '', '',
        False, 1)))
    connection.execute(t['cases'].insert(), _rows('cases', ('c1-2025', 'c1', 2025, None, '', 1, False)))
    connection.execute(t['contacts'].insert(), _rows('contacts', ('k1', '972500000001', 'איש קשר', True)))
    connection.execute(t['grants'].insert(), _rows('grants', ('g1', 'k1', 'c1-2025', True)))
    connection.execute(t['requirements'].insert(), _rows('requirements', (
        'r1', 'c1-2025', '106', 'טופס 106', '000000001', '', 'received', '', 'd1', 2)))
    documents = [(doc_id, case, None, f'{doc_id}.pdf', '0' * 63 + doc_id[1], 'application/pdf', 10, 1, source,
                  'review', requirement, {}, '', 1, None, 1.0)
                 for doc_id, source, case, requirement in [('d1', 'portal', 'c1-2025', 'r1'),
                                                           ('d2', 'office', None, None),
                                                           ('d3', 'whatsapp', None, None)]]
    connection.execute(t['documents'].insert(), _rows('documents', *documents))
    connection.execute(t['intakes'].insert(), _rows('intakes', (
        'i1', 'wa:x:1', None, 'whatsapp', {'media_id': 'm1'}, 'awaiting_connector', 1.0)))
    connection.execute(t['sessions'].insert(), _rows('sessions', (
        's1', 'staff', 'test-employee-1', 'csrf', 9999999999.0)))


def _settings(tmp_path, **extra):
    """Settings on this test's database: SQLite in tmp_path, or the PostgreSQL one from conftest."""
    return Settings(data_dir=tmp_path, workers=False, seed=False, **extra).prepare()


def _legacy_engine(tmp_path):
    engine = make_engine(_settings(tmp_path))
    LEGACY.create_all(engine)
    with engine.begin() as connection:
        _populate_legacy(connection)
    return engine


def _no_diff(connection):
    context = MigrationContext.configure(connection, opts={'compare_type': True})
    return compare_metadata(context, Base.metadata) == []


def _downgrade(engine, revision):
    with engine.connect() as connection:
        if engine.dialect.name == 'sqlite':
            connection.exec_driver_sql('PRAGMA foreign_keys=OFF')
            connection.commit()
        with connection.begin():
            command.downgrade(_alembic_config(connection), revision)


def _sqlite_schema(path):
    with sqlite3.connect(path) as c:
        rows = c.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name != 'alembic_version'")
        return dict(rows.fetchall())


def test_baseline_is_exactly_the_v0_1_0_schema(tmp_path):
    """SQLite only, whatever DATABASE_URL says: compares the stored CREATE statements."""
    legacy = tmp_path / 'legacy.sqlite'
    with sqlite3.connect(legacy) as c:
        for statement in LEGACY_SCHEMA:
            c.execute(statement)
    migrated = tmp_path / 'migrated.sqlite'
    run_migrations(make_engine(_settings(tmp_path, database_url=f'sqlite:///{migrated}')), '0001')
    assert _sqlite_schema(migrated) == _sqlite_schema(legacy)
    frozen = tmp_path / 'frozen.sqlite'
    LEGACY.create_all(sa.create_engine(f'sqlite:///{frozen}'))
    assert _sqlite_schema(frozen) == _sqlite_schema(legacy)


def test_baseline_matches_the_frozen_v0_1_0_models(tmp_path):
    """On the active dialect: revision 0001 and v0.1.0's create_all agree (no autogenerate diff)."""
    engine = make_engine(_settings(tmp_path))
    run_migrations(engine, '0001')
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={'compare_type': True})
        assert compare_metadata(context, LEGACY) == []


def test_head_and_models_agree(tmp_path):
    engine = make_engine(_settings(tmp_path))
    run_migrations(engine)
    with engine.connect() as connection:
        assert current_revision(connection) == head_revision()
        assert _no_diff(connection)


def test_legacy_create_all_database_is_stamped_and_upgraded(tmp_path):
    engine = _legacy_engine(tmp_path)
    run_migrations(engine)
    with engine.connect() as connection:
        assert current_revision(connection) == head_revision()
        assert {'staff_users', 'auth_events', 'connector_state'} <= set(inspect(connection).get_table_names())
        assert _no_diff(connection)
        if engine.dialect.name == 'sqlite':
            assert connection.exec_driver_sql('PRAGMA foreign_keys').scalar() == 1
    with Session(engine) as db:
        documents = {d.id: d for d in db.scalars(sa.select(Document))}
        d1 = documents['d1']
        assert (d1.channel, d1.entry, d1.sender, d1.meta, d1.analysis, d1.suggestion, d1.assigned_by) == \
            ('portal', 'portal', '', {}, {}, {}, '')
        assert (documents['d2'].channel, documents['d2'].entry) == ('paper', 'manual')
        assert (documents['d3'].channel, documents['d3'].entry) == ('whatsapp', 'test')
        contact = db.get(Contact, 'k1')
        assert (contact.phone, contact.email, contact.client_id, contact.created_at) == ('972500000001', None, None, 0.0)
        intake = db.get(Intake, 'i1')
        assert (intake.status, intake.message_id, intake.sender, intake.attempts, intake.next_attempt_at,
                intake.error, intake.payload) == ('awaiting_media', '', '', 0, 0.0, '', {'media_id': 'm1'})
        req = db.get(Requirement, 'r1')
        assert (req.status, req.document_id, req.client_request, req.client_request_at) == ('received', 'd1', '', 0.0)
        assert db.execute(sa.text('SELECT created_at FROM sessions')).scalar() == 0.0
        assert db.execute(sa.text('SELECT count(*) FROM grants')).scalar() == 1


def test_populated_0001_database_upgrades_with_defaults(tmp_path):
    engine = make_engine(_settings(tmp_path))
    run_migrations(engine, '0001')
    t = LEGACY.tables
    with engine.begin() as connection:
        connection.execute(t['clients'].insert(), _rows('clients', ('c1', 'א', '000000001', 'person', 'services',
                                                                    '', '', '', '', False, 1)))
        connection.execute(t['cases'].insert(), _rows('cases', ('c1-2025', 'c1', 2025, None, '', 1, False)))
        connection.execute(t['documents'].insert(), _rows('documents', (
            'd1', 'c1-2025', None, 'a.pdf', 'ab', 'application/pdf', 1, 1, 'office', 'queued', None, {}, '', 1,
            None, 1.0)))
    run_migrations(engine)
    with Session(engine) as db:
        d = db.get(Document, 'd1')
        assert (d.channel, d.entry, d.case_id, d.meta, d.suggestion) == ('paper', 'manual', 'c1-2025', {}, {})


def test_upgraded_legacy_database_serves_the_application(tmp_path):
    engine = _legacy_engine(tmp_path)
    url = engine.url.render_as_string(hide_password=False)
    engine.dispose()
    app = create_app(Settings(data_dir=tmp_path, workers=False, database_url=url))
    with TestClient(app) as c:
        c.headers['X-CSRF-Token'] = c.post('/api/test/staff-login').json()['csrf']
        assert [x['id'] for x in c.get('/api/cases').json()] == ['c1-2025']
        assert c.get('/api/inbox?tab=review').json()['counts']['review'] == 3
        assert c.get('/api/documents/d1').json()['channel'] == 'portal'


def test_migrations_are_idempotent_and_reversible(tmp_path):
    engine = make_engine(_settings(tmp_path))
    run_migrations(engine)
    run_migrations(engine)
    _downgrade(engine, '0001')
    with engine.connect() as connection:
        assert current_revision(connection) == '0001'
        context = MigrationContext.configure(connection, opts={'compare_type': True})
        assert compare_metadata(context, LEGACY) == []
    run_migrations(engine)
    with engine.connect() as connection:
        assert current_revision(connection) == head_revision()
        assert _no_diff(connection)
