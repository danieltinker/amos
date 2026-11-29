"""Application surface: configuration, me, catalog, health, readiness, connections, staging rules."""
import hashlib
import hmac
import json

import pytest
from fastapi import Response
from fastapi.testclient import TestClient

from app.config import Settings
from app.contracts import CATALOG, KINDS
from app.main import create_app
from app.security import set_session_cookie
from app.worker import heartbeat


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        yield app, client


def staging_settings(tmp_path, **extra):
    values = dict(environment='staging', data_dir=tmp_path, workers=0, secret='k' * 40,
                  public_url='http://localhost:8102', allow_sqlite=True,
                  database_url='sqlite:///' + str(tmp_path / 'staging.sqlite'))
    values.update(extra)
    return Settings(**values)


@pytest.fixture
def staging(tmp_path):
    app = create_app(staging_settings(tmp_path))
    with TestClient(app) as client:
        yield app, client


def login(client, n=1):
    r = client.post('/api/test/staff-login', params={'employee': n})
    client.headers['X-CSRF-Token'] = r.json()['csrf']


def test_public_config_in_test(env):
    _, c = env
    assert c.get('/api/config').json() == {'environment': 'test', 'product': 'תיק', 'version': '0.2.0-dev',
                                           'test_login': True, 'portal_enabled': True, 'mfa_required': False}


def test_me_additions_for_test_employee_and_client(env):
    _, c = env
    login(c, 3)
    me = c.get('/api/me').json()
    assert me['display_name'] == 'עובדת בדיקה 3' and me['is_admin'] is True
    assert me['must_change_password'] is False and me['mfa_enabled'] is False and me['environment'] == 'test'
    challenge = c.post('/api/auth/request-code', json={'phone': '0500000001'}).json()
    c.post('/api/auth/verify', json={'challenge_id': challenge['challenge_id'], 'code': challenge['test_outbox_code']})
    me = c.get('/api/me').json()
    assert me['role'] == 'client' and me['is_admin'] is False and me['display_name'].startswith('מאיה')


def test_catalog_and_details(env):
    _, c = env
    assert c.get('/api/catalog').json() == KINDS
    details = c.get('/api/catalog/details').json()
    assert details == CATALOG
    assert {'106', 'pension', 'nii_exempt', '857', 'rent_income', 'other', 'pnl'} <= {x['id'] for x in details}
    assert all(set(x) == {'id', 'label', 'group', 'hint'} and x['hint'] for x in details)


def test_health_and_readiness(env):
    app, c = env
    assert c.get('/api/health').json()['status'] == 'ok'
    r = c.get('/api/ready')
    assert r.status_code == 503 and r.json()['checks']['worker']['ok'] is False
    assert r.json()['checks']['database']['ok'] and r.json()['checks']['storage']['ok']
    heartbeat(app.state.runtime, force=True)
    r = c.get('/api/ready')
    assert r.status_code == 200 and r.json()['ready'] and r.json()['queue_depth'] == 0


def test_connections_shape_without_secrets(tmp_path):
    cfg = Settings(data_dir=tmp_path, workers=False, imap_host='imap.example.invalid', imap_user='box',
                   imap_password='imap-secret-value', whatsapp_access_token='wa-secret-value',
                   whatsapp_graph_version='v0')
    app = create_app(cfg)
    with TestClient(app) as c:
        assert c.get('/api/connections').status_code == 401
        login(c)
        r = c.get('/api/connections')
        assert r.status_code == 200
        cards = r.json()
        assert [x['id'] for x in cards] == ['email', 'whatsapp', 'analysis', 'liram', 'storage', 'scanner']
        for card in cards:
            assert set(card) == {'id', 'label', 'state', 'detail', 'last_success_at', 'last_error', 'counts'}
        assert next(x for x in cards if x['id'] == 'liram')['state'] == 'simulator'
        assert 'secret-value' not in r.text and 'k' * 40 not in r.text


def test_connections_manual_only_by_default(env):
    _, c = env
    login(c)
    states = {x['id']: x['state'] for x in c.get('/api/connections').json()}
    assert states['email'] == 'manual_only' and states['whatsapp'] == 'manual_only'


def test_staff_password_and_user_admin_are_stubs(env):
    _, c = env
    login(c)
    for path in ['/api/auth/staff-login', '/api/auth/staff/password', '/api/auth/staff/mfa/setup',
                 '/api/staff-users']:
        r = c.post(path, json={})
        assert r.status_code == 501 and r.json()['detail']['code'] == 'not_implemented'
    assert c.get('/api/staff-users').status_code == 501


def test_staging_has_no_test_routes_or_docs(staging):
    _, c = staging
    for method, path in [('post', '/api/test/staff-login'), ('post', '/api/test/process-jobs'),
                         ('post', '/api/test/whatsapp'), ('get', '/api/test/fixtures')]:
        assert getattr(c, method)(path).status_code == 404
    for path in ['/docs', '/redoc', '/openapi.json']:
        assert c.get(path).status_code == 404


def test_test_environment_keeps_docs(env):
    _, c = env
    assert c.get('/openapi.json').status_code == 200


def test_staging_headers_config_and_seed(staging):
    app, c = staging
    r = c.get('/api/config')
    assert r.headers['Strict-Transport-Security'].startswith('max-age=')
    assert r.json() | {} == {'environment': 'staging', 'product': 'תיק', 'version': '0.2.0-dev',
                             'test_login': False, 'portal_enabled': False, 'mfa_required': False}
    assert c.get('/api/health').json()['environment'] == 'staging'
    from app.db import Client
    with app.state.factory() as db:
        assert db.query(Client).count() == 0


def test_staging_portal_disabled_without_delivery(staging):
    _, c = staging
    r = c.post('/api/auth/request-code', json={'phone': '0500000001'})
    assert r.status_code == 404 and r.json()['detail']['code'] == 'portal_disabled'


def test_staging_never_returns_an_otp(tmp_path):
    cfg = staging_settings(tmp_path, seed=True, smtp_host='smtp.example.invalid', smtp_from='o@example.invalid')
    with TestClient(create_app(cfg)) as c:
        r = c.post('/api/auth/request-code', json={'phone': '0500000001'})
        assert r.status_code == 200
        assert 'test_outbox_code' not in r.json() and 'test_only' not in r.json()


def test_cookie_secure_outside_test(tmp_path):
    response = Response()
    set_session_cookie(response, staging_settings(tmp_path).prepare(), 'token')
    cookie = response.headers['set-cookie'].lower()
    assert 'secure' in cookie and 'httponly' in cookie and 'samesite=strict' in cookie
    response = Response()
    set_session_cookie(response, Settings(data_dir=tmp_path / 't').prepare(), 'token')
    assert 'secure' not in response.headers['set-cookie'].lower()


def test_staging_webhook_needs_its_own_secret(staging):
    _, c = staging
    r = c.post('/api/whatsapp/webhook', content=b'{}')
    assert r.status_code == 503 and r.json()['detail']['code'] == 'not_configured'


def test_whatsapp_verification_handshake(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, workers=False, whatsapp_verify_token='verify-me'))) as c:
        ok = c.get('/api/whatsapp/webhook', params={'hub.mode': 'subscribe', 'hub.verify_token': 'verify-me',
                                                    'hub.challenge': '12345'})
        assert ok.status_code == 200 and ok.text == '12345'
        bad = c.get('/api/whatsapp/webhook', params={'hub.mode': 'subscribe', 'hub.verify_token': 'nope',
                                                     'hub.challenge': '12345'})
        assert bad.status_code == 403


def test_webhook_records_awaiting_media(env):
    app, c = env
    payload = {'entry': [{'changes': [{'value': {'metadata': {'phone_number_id': 'test'}, 'messages': [
        {'id': 'm-1', 'from': '0500000001', 'type': 'image', 'image': {'id': 'media-1'}}]}}]}]}
    raw = json.dumps(payload).encode()
    signature = 'sha256=' + hmac.new(app.state.settings.webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
    assert c.post('/api/whatsapp/webhook', content=raw, headers={'X-Hub-Signature-256': signature}).status_code == 200
    from app.db import Intake
    with app.state.factory() as db:
        intake = db.query(Intake).one()
        assert intake.status == 'awaiting_media' and intake.sender == '972500000001' and intake.message_id == 'm-1'


def test_email_file_endpoint_reports_not_implemented(env):
    _, c = env
    login(c)
    r = c.post('/api/intake/email-file', data={'upload_id': 'e1'},
               files={'file': ('m.eml', b'From: a@example.invalid\r\n\r\nhi', 'message/rfc822')})
    assert r.status_code == 501 and r.json()['detail']['code'] == 'not_implemented'
