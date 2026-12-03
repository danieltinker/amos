"""The background loop, its heartbeat and failure logging; the manage commands."""
import logging
import threading

import pytest
from fastapi.testclient import TestClient

from app import manage, worker
from app.config import ROOT, Settings
from app.db import ConnectorState, Document, current_revision, head_revision, make_engine
from app.main import create_app


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login').json()['csrf']
        yield app, client


def upload(client, name='106'):
    data = (ROOT / 'fixtures' / f'{name}.pdf').read_bytes()
    return client.post('/api/cases/demo-maya-2025/uploads', data={'upload_id': name},
                       files={'file': (f'{name}.pdf', data, 'application/pdf')}).json()['receipt_id']


def test_run_once_processes_jobs_and_beats(env):
    app, c = env
    runtime = app.state.runtime
    doc_id = upload(c)
    assert worker.run_once(runtime) is True
    with app.state.factory() as db:
        assert db.get(Document, doc_id).status == 'review'
        beat = db.get(ConnectorState, worker.HEARTBEAT_KEY)
        assert beat and beat.value['processed'] == 1 and beat.value['last_beat_at'] > 0
    assert worker.run_once(runtime) is False


def test_step_failures_are_logged_without_details(env, monkeypatch, caplog):
    app, c = env
    secret = 'imap-password-should-not-appear'

    def broken(factory, settings):
        raise RuntimeError(secret)

    monkeypatch.setattr(worker.email_connector, 'poll', broken)
    monkeypatch.setattr(worker.whatsapp_connector, 'fetch_pending', broken)
    doc_id = upload(c)
    with caplog.at_level(logging.INFO, logger='app.worker'):
        assert worker.run_once(app.state.runtime) is True
    messages = [r.getMessage() for r in caplog.records]
    assert any('email failed (RuntimeError)' in m for m in messages)
    assert any('whatsapp failed (RuntimeError)' in m for m in messages)
    assert secret not in caplog.text
    with app.state.factory() as db:
        assert db.get(Document, doc_id).status == 'review'


def test_not_implemented_connectors_are_quiet(env, monkeypatch, caplog):
    # Both connectors exist now; simulate a step that is not implemented in this checkout.
    app, _ = env

    def not_implemented(*args, **kwargs):
        raise NotImplementedError

    monkeypatch.setattr(worker.email_connector, 'poll', not_implemented)
    monkeypatch.setattr(worker.whatsapp_connector, 'fetch_pending', not_implemented)
    with caplog.at_level(logging.WARNING, logger='app.worker'):
        worker.run_once(app.state.runtime)
    assert not caplog.records


def test_a_failing_step_is_logged_by_type_only(env, monkeypatch, caplog):
    app, _ = env

    def explode(*args, **kwargs):
        raise ValueError('secret-looking detail 000000001')

    monkeypatch.setattr(worker.email_connector, 'poll', explode)
    with caplog.at_level(logging.WARNING, logger='app.worker'):
        worker.run_once(app.state.runtime)
    assert [r.getMessage() for r in caplog.records] == ['Worker step email failed (ValueError)']


def test_email_poll_respects_interval(env, monkeypatch):
    app, _ = env
    calls = []
    monkeypatch.setattr(worker.email_connector, 'poll', lambda f, s: calls.append(1) or False)
    for _ in range(3):
        worker.run_once(app.state.runtime)
    assert len(calls) == 1


def test_run_forever_stops(env):
    app, c = env
    doc_id = upload(c)
    stop = threading.Event()
    thread = threading.Thread(target=worker.run_forever, args=(stop, app.state.runtime))
    thread.start()
    for _ in range(100):
        with app.state.factory() as db:
            if db.get(Document, doc_id).status != 'queued':
                break
        stop.wait(0.05)
    stop.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    with app.state.factory() as db:
        assert db.get(Document, doc_id).status == 'review'


def test_in_process_worker_thread(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=1))
    with TestClient(app) as c:
        c.headers['X-CSRF-Token'] = c.post('/api/test/staff-login').json()['csrf']
        doc_id = upload(c)
        for _ in range(100):
            with app.state.factory() as db:
                if db.get(Document, doc_id).status == 'review':
                    break
            threading.Event().wait(0.05)
        assert c.get('/api/ready').status_code == 200
    with app.state.factory() as db:
        assert db.get(Document, doc_id).status == 'review'


def test_manage_migrate_and_seed_demo(tmp_path, capsys):
    cfg = Settings(data_dir=tmp_path, workers=False)
    assert manage.main(['migrate'], cfg) == 0
    assert 'revision' in capsys.readouterr().out
    with make_engine(cfg).connect() as connection:
        assert current_revision(connection) == head_revision()
    assert manage.main(['seed-demo'], cfg) == 0
    from sqlalchemy.orm import Session
    from app.db import Client
    with Session(make_engine(cfg)) as db:
        assert db.query(Client).count() == 3
