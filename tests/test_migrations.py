"""Migrations: the v0.1.0 baseline, the legacy stamp path and model/migration agreement."""
import json
import sqlite3

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.config import Settings
from app.db import Base, _alembic_config, current_revision, head_revision, make_engine, run_migrations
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


def _schema(path):
    with sqlite3.connect(path) as c:
        rows = c.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL AND name != 'alembic_version'")
        return dict(rows.fetchall())


def _settings(tmp_path):
    return Settings(data_dir=tmp_path, workers=False, seed=False).prepare()


def _legacy_database(path):
    """A database exactly as v0.1.0 left it, with one row of every kind that matters."""
    with sqlite3.connect(path) as c:
        for statement in LEGACY_SCHEMA:
            c.execute(statement)
        c.execute("INSERT INTO clients VALUES ('c1','לקוח בדיקה','000000001','person','services','972500000001',"
                  "'c1@example.invalid','','',0,1)")
        c.execute("INSERT INTO cases VALUES ('c1-2025','c1',2025,NULL,'',1,0)")
        c.execute("INSERT INTO contacts VALUES ('k1','972500000001','איש קשר',1)")
        c.execute("INSERT INTO grants VALUES ('g1','k1','c1-2025',1)")
        c.execute("INSERT INTO requirements VALUES ('r1','c1-2025','106','טופס 106','000000001','','received','',"
                  "'d1',2)")
        for doc_id, source, case in [('d1', 'portal', "'c1-2025'"), ('d2', 'office', 'NULL'), ('d3', 'whatsapp', 'NULL')]:
            c.execute(f"INSERT INTO documents VALUES ('{doc_id}',{case},NULL,'{doc_id}.pdf','{'0' * 63}{doc_id[1]}',"
                      f"'application/pdf',10,1,'{source}','review','{'r1' if doc_id == 'd1' else ''}' ,"
                      f"'{{}}','',1,NULL,1.0)")
        c.execute("UPDATE documents SET requirement_id=NULL WHERE requirement_id=''")
        c.execute("INSERT INTO intakes VALUES ('i1','wa:x:1',NULL,'whatsapp',?,'awaiting_connector',1.0)",
                  (json.dumps({'media_id': 'm1'}),))
        c.execute("INSERT INTO sessions VALUES ('s1','staff','test-employee-1','csrf',9999999999.0)")
        c.commit()


def test_baseline_is_exactly_the_v0_1_0_schema(tmp_path):
    legacy = tmp_path / 'legacy.sqlite'
    with sqlite3.connect(legacy) as c:
        for statement in LEGACY_SCHEMA:
            c.execute(statement)
    cfg = _settings(tmp_path)
    run_migrations(make_engine(cfg), '0001')
    assert _schema(tmp_path / 'test.sqlite') == _schema(legacy)


def test_head_and_models_agree(tmp_path):
    engine = make_engine(_settings(tmp_path))
    run_migrations(engine)
    with engine.connect() as connection:
        assert current_revision(connection) == head_revision()
        context = MigrationContext.configure(connection, opts={'compare_type': True})
        assert compare_metadata(context, Base.metadata) == []


def test_legacy_create_all_database_is_stamped_and_upgraded(tmp_path):
    cfg = _settings(tmp_path)
    _legacy_database(tmp_path / 'test.sqlite')
    engine = make_engine(cfg)
    run_migrations(engine)
    with engine.connect() as connection:
        assert current_revision(connection) == head_revision()
        rows = connection.exec_driver_sql(
            'SELECT id, channel, entry, sender, meta, analysis, suggestion, assigned_by FROM documents ORDER BY id')
        documents = {r[0]: r[1:] for r in rows}
        assert documents['d1'] == ('portal', 'portal', '', '{}', '{}', '{}', '')
        assert documents['d2'][:2] == ('paper', 'manual')
        assert documents['d3'][:2] == ('whatsapp', 'test')
        contact = connection.exec_driver_sql('SELECT phone, email, client_id, created_at FROM contacts').one()
        assert tuple(contact) == ('972500000001', None, None, 0.0)
        intake = connection.exec_driver_sql(
            'SELECT status, message_id, sender, attempts, next_attempt_at, error FROM intakes').one()
        assert tuple(intake) == ('awaiting_media', '', '', 0, 0.0, '')
        assert connection.exec_driver_sql('SELECT created_at FROM sessions').scalar() == 0.0
        assert connection.exec_driver_sql("SELECT status, document_id FROM requirements").one() == ('received', 'd1')
        assert connection.exec_driver_sql('SELECT count(*) FROM grants').scalar() == 1
        assert {'staff_users', 'auth_events', 'connector_state'} <= set(inspect(connection).get_table_names())
        context = MigrationContext.configure(connection, opts={'compare_type': True})
        assert compare_metadata(context, Base.metadata) == []
        assert connection.exec_driver_sql('PRAGMA foreign_keys').scalar() == 1


def test_populated_0001_database_upgrades_with_defaults(tmp_path):
    cfg = _settings(tmp_path)
    engine = make_engine(cfg)
    run_migrations(engine, '0001')
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO clients VALUES ('c1','א','000000001','person','services','','',"
                                   "'','',0,1)")
        connection.exec_driver_sql("INSERT INTO cases VALUES ('c1-2025','c1',2025,NULL,'',1,0)")
        connection.exec_driver_sql("INSERT INTO documents VALUES ('d1','c1-2025',NULL,'a.pdf','ab',"
                                   "'application/pdf',1,1,'office','queued',NULL,'{}','',1,NULL,1.0)")
    run_migrations(engine)
    with engine.connect() as connection:
        row = connection.exec_driver_sql('SELECT channel, entry, case_id FROM documents').one()
        assert tuple(row) == ('paper', 'manual', 'c1-2025')


def test_upgraded_legacy_database_serves_the_application(tmp_path):
    _legacy_database(tmp_path / 'test.sqlite')
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as c:
        csrf = c.post('/api/test/staff-login').json()['csrf']
        c.headers['X-CSRF-Token'] = csrf
        cases = c.get('/api/cases').json()
        assert [x['id'] for x in cases] == ['c1-2025']
        assert c.get('/api/inbox?tab=review').json()['counts']['review'] == 3


def test_migrations_are_idempotent_and_reversible(tmp_path):
    engine = make_engine(_settings(tmp_path))
    run_migrations(engine)
    run_migrations(engine)
    with engine.connect() as connection:
        connection.exec_driver_sql('PRAGMA foreign_keys=OFF')
        connection.commit()
        with connection.begin():
            command.downgrade(_alembic_config(connection), '0001')
        assert current_revision(connection) == '0001'
    run_migrations(engine)
    with engine.connect() as connection:
        assert current_revision(connection) == head_revision()
