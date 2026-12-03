"""Spec §13 item 2 end to end: a staging-configured app has no test routes and no OTP in any
response, needs a real staff sign-in, and then takes documents into the inbox with the real
engine running in its isolated child process.
"""
import os

import pytest
from fastapi.testclient import TestClient

from app import otp_delivery, security, worker
from app.config import Settings
from app.db import Contact
from app.main import create_app
from e2e_support import MAYA, MAYA_EMPLOYER, he_bytes, mime_of

SECRET = 'staging-secret-' + 's' * 32
PASSWORD = 'indigo-harbour-lantern-58'


def staging_app(tmp_path, **extra):
    database_url = os.getenv('DATABASE_URL') or 'sqlite:///' + str(tmp_path / 'staging.sqlite')
    values = dict(environment='staging', data_dir=tmp_path, workers=0, secret=SECRET, seed=True,
                  public_url='http://localhost:8161', allow_sqlite=True, database_url=database_url,
                  smtp_host='smtp.example.invalid', smtp_from='office@example.invalid')
    values.update(extra)
    return create_app(Settings(**values))


@pytest.fixture
def staging(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(otp_delivery, 'deliver_code', lambda settings, contact, code, **kw: sent.append(code) or True)
    app = staging_app(tmp_path)
    with app.state.factory() as db:
        security.new_staff_user(db, 'clerk.one', PASSWORD, display_name='פקידה לדוגמה', must_change_password=False)
        db.get(Contact, 'demo-maya-contact').email = 'demo-maya@example.invalid'
        db.commit()
    responses = []
    client = TestClient(app, base_url='https://testserver')
    original = client.request

    def recording(*args, **kwargs):
        response = original(*args, **kwargs)
        responses.append(response)
        return response

    client.request = recording
    with client:
        yield app, client, sent, responses


def test_staging_end_to_end(staging):
    app, client, sent, responses = staging
    # No back doors, no interactive docs.
    for method, path in [('post', '/api/test/staff-login'), ('post', '/api/test/process-jobs'),
                         ('post', '/api/test/whatsapp'), ('get', '/api/test/fixtures'),
                         ('get', '/docs'), ('get', '/redoc'), ('get', '/openapi.json')]:
        assert getattr(client, method)(path).status_code == 404, path
    config = client.get('/api/config').json()
    assert config['environment'] == 'staging' and config['test_login'] is False
    assert config['portal_enabled'] is True
    # Nothing works without a real sign-in.
    assert client.get('/api/inbox').status_code == 401
    # The portal code goes by email only: never in a response.
    challenge = client.post('/api/auth/request-code', json={'phone': '050-0000001'})
    assert challenge.status_code == 200 and 'test_outbox_code' not in challenge.json()
    assert len(sent) == 1
    # Real staff sign-in.
    assert client.post('/api/auth/staff-login', json={'username': 'clerk.one', 'password': 'wrong-' + PASSWORD}
                       ).json()['detail']['code'] == 'invalid'
    login = client.post('/api/auth/staff-login', json={'username': 'clerk.one', 'password': PASSWORD})
    assert login.status_code == 200
    assert 'secure' in login.headers['set-cookie'].lower()
    client.headers['X-CSRF-Token'] = login.json()['csrf']
    case = client.post('/api/cases/demo-maya-2025/requirements',
                       json={'kind': '106', 'owner_identifier': MAYA, 'issuer': MAYA_EMPLOYER})
    assert case.status_code == 200
    r = client.post('/api/intake/uploads', data={'upload_id': 'stg-1', 'channel': 'email'},
                    files={'file': ('106.pdf', he_bytes('106-maya-2025.pdf'), mime_of('106-maya-2025.pdf'))})
    assert r.status_code == 200
    # Staging has no test processing endpoint: the worker does the work (analysis in a child process).
    assert app.state.settings.analysis_isolation == 'process'
    worker.run_once(app.state.runtime)
    inbox = client.get('/api/inbox', params={'tab': 'review'}).json()
    assert [(i['filename'], i['status'], i['client']['id']) for i in inbox['items']] == [('106.pdf', 'review', 'demo-maya')]
    assert client.get('/api/ready').status_code == 200
    # The OTP never appeared in any response body or header.
    code = sent[0]
    for response in responses:
        assert code not in response.text
        assert all(code not in value for value in response.headers.values())


def test_staging_refuses_to_start_without_its_settings(tmp_path):
    with pytest.raises(RuntimeError) as refused:
        create_app(Settings(environment='staging', data_dir=tmp_path, database_url='', secret='', public_url=''))
    for name in ('TIK_SECRET_KEY', 'DATABASE_URL', 'TIK_PUBLIC_URL'):
        assert name in str(refused.value)


def test_test_employee_sessions_and_test_behaviour_are_unreachable_in_staging(staging):
    """A session row for a synthetic test employee (as the test env creates) is refused."""
    app, client, _, _ = staging
    with app.state.factory() as db:
        token, csrf = security.issue_session(db, app.state.settings, 'staff', 'test-employee-1')
    client.cookies.set('tik_session', token)
    assert client.get('/api/inbox').status_code == 401
    assert app.state.extractor.__class__.__name__ == 'NullExtractor'
