"""Session checks on every request, revocation, forced steps across routers, password change and MFA."""
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import security
from app.config import Settings
from app.db import AuthSession, StaffUser
from app.main import create_app

from test_auth_support import (OTHER_PASSWORD, PASSWORD, add_user, current_code, detail_code, get_user,
                               login, make_client, signed_in, staging_app, staging_settings)  # noqa: F401


# ---- live checks and revocation

def test_deactivated_user_loses_sessions_immediately(staging_app):
    user_id = add_user(staging_app)
    client = signed_in(staging_app)
    assert client.get('/api/cases').status_code == 200
    with staging_app.state.factory() as db:
        db.get(StaffUser, user_id).active = False
        db.commit()
    # Even with the session row still there, the live check refuses it.
    assert client.get('/api/cases').status_code == 401


def test_session_older_than_a_password_change_is_refused(staging_app):
    user_id = add_user(staging_app)
    client = signed_in(staging_app)
    with staging_app.state.factory() as db:
        db.get(StaffUser, user_id).password_changed_at = time.time() + 1
        db.commit()
    assert client.get('/api/me').status_code == 401


def test_password_change_ends_other_sessions_and_rotates_this_one(staging_app):
    user_id = add_user(staging_app)
    laptop = signed_in(staging_app)
    phone = signed_in(staging_app)
    old_cookie = laptop.cookies.get('tik_session')
    r = laptop.post('/api/auth/staff/password', json={'current': PASSWORD, 'new': OTHER_PASSWORD})
    assert r.status_code == 200 and r.json()['ok'] is True
    laptop.headers['X-CSRF-Token'] = r.json()['csrf']
    assert laptop.cookies.get('tik_session') != old_cookie
    assert laptop.get('/api/me').status_code == 200
    assert phone.get('/api/me').status_code == 401
    with staging_app.state.factory() as db:
        assert len(db.scalars(select(AuthSession).where(AuthSession.actor_id == user_id)).all()) == 1
    assert login(make_client(staging_app), password=PASSWORD).status_code == 401
    assert login(make_client(staging_app), password=OTHER_PASSWORD).status_code == 200


def test_password_change_checks(staging_app):
    add_user(staging_app)
    client = signed_in(staging_app)
    wrong = client.post('/api/auth/staff/password', json={'current': 'not-the-password-1', 'new': OTHER_PASSWORD})
    assert wrong.status_code == 403 and detail_code(wrong) == 'invalid'
    weak = client.post('/api/auth/staff/password', json={'current': PASSWORD, 'new': 'password1234'})
    assert weak.status_code == 422 and detail_code(weak) == 'weak_password'
    assert weak.json()['detail']['message']
    same = client.post('/api/auth/staff/password', json={'current': PASSWORD, 'new': PASSWORD})
    assert same.status_code == 422 and detail_code(same) == 'same_password'
    no_csrf = make_client(staging_app)
    login(no_csrf)
    no_csrf.headers.pop('X-CSRF-Token')
    assert no_csrf.post('/api/auth/staff/password', json={'current': PASSWORD, 'new': OTHER_PASSWORD}).status_code == 403


def test_wrong_current_password_five_times_locks_and_signs_out(staging_app):
    user_id = add_user(staging_app)
    client = signed_in(staging_app)
    for _ in range(5):
        client.post('/api/auth/staff/password', json={'current': 'not-the-password-1', 'new': OTHER_PASSWORD})
    assert client.get('/api/me').status_code == 401
    assert get_user(staging_app, user_id).locked_until > time.time()


def test_admin_reset_ends_the_users_sessions(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    user_id = add_user(staging_app, 'staff.two')
    admin = signed_in(staging_app, 'admin.one')
    worker = signed_in(staging_app, 'staff.two')
    r = admin.patch(f'/api/staff-users/{user_id}', json={'new_password': OTHER_PASSWORD})
    assert r.status_code == 200 and r.json()['must_change_password'] is True
    assert worker.get('/api/me').status_code == 401


def test_admin_deactivation_deletes_sessions(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    user_id = add_user(staging_app, 'staff.two')
    admin = signed_in(staging_app, 'admin.one')
    signed_in(staging_app, 'staff.two')
    admin.patch(f'/api/staff-users/{user_id}', json={'active': False})
    with staging_app.state.factory() as db:
        assert db.scalars(select(AuthSession).where(AuthSession.actor_id == user_id)).all() == []


def test_role_change_takes_effect_on_the_next_request(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    other_id = add_user(staging_app, 'admin.two', role='admin')
    other = signed_in(staging_app, 'admin.two')
    assert other.get('/api/staff-users').status_code == 200
    signed_in(staging_app, 'admin.one').patch(f'/api/staff-users/{other_id}', json={'role': 'staff'})
    assert other.get('/api/staff-users').status_code == 403


def test_test_employee_sessions_work_only_in_test(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / 't', workers=0))
    with TestClient(app) as client:
        r = client.post('/api/test/staff-login', params={'employee': 2})
        assert r.status_code == 200
        assert client.get('/api/cases').status_code == 200
        assert client.get('/api/me').json()['display_name'] == 'עובדת בדיקה 2'
    staging = create_app(staging_settings(tmp_path))
    with make_client(staging) as client:
        token, _ = None, None
        with staging.state.factory() as db:
            token, _ = security.issue_session(db, staging.state.settings, 'staff', 'test-employee-1')
        client.cookies.set('tik_session', token)
        assert client.get('/api/cases').status_code == 401
        assert client.post('/api/test/staff-login').status_code == 404


# ---- forced steps

SAMPLE_ENDPOINTS = [  # at least one from every router that takes a session
    ('get', '/api/cases', {}),
    ('get', '/api/clients', {}),
    ('post', '/api/clients', {'json': {'name': 'לקוח לדוגמה', 'identifier': '000000018', 'year': 2025}}),
    ('get', '/api/inbox', {}),
    ('post', '/api/intake/uploads', {'files': {'file': ('a.pdf', b'%PDF-1.4', 'application/pdf')},
                                     'data': {'upload_id': 'u-1', 'channel': 'paper'}}),
    ('post', '/api/intake/email-file', {'files': {'file': ('a.eml', b'From: x', 'message/rfc822')},
                                        'data': {'upload_id': 'u-2'}}),
    ('get', '/api/documents', {}),
    ('get', '/api/audit', {}),
    ('post', '/api/imports/preview', {'files': {'file': ('a.csv', b'name', 'text/csv')}}),
    ('get', '/api/packets', {}),
    ('get', '/api/connections', {}),
    ('get', '/api/staff-users', {}),
]


def _call(client, method, path, kwargs):
    return getattr(client, method)(path, **kwargs)


@pytest.mark.parametrize('method, path, kwargs', SAMPLE_ENDPOINTS)
def test_password_change_required_blocks_everything_else(staging_app, method, path, kwargs):
    add_user(staging_app, role='admin', must_change=True)
    client = signed_in(staging_app)
    r = _call(client, method, path, kwargs)
    assert r.status_code == 403 and detail_code(r) == 'password_change_required'


def test_password_change_required_allows_me_password_and_logout(staging_app):
    add_user(staging_app, must_change=True)
    client = signed_in(staging_app)
    me = client.get('/api/me')
    assert me.status_code == 200 and me.json()['must_change_password'] is True
    assert detail_code(client.post('/api/auth/staff/mfa/setup')) == 'password_change_required'
    r = client.post('/api/auth/staff/password', json={'current': PASSWORD, 'new': OTHER_PASSWORD})
    assert r.status_code == 200
    client.headers['X-CSRF-Token'] = r.json()['csrf']
    assert client.get('/api/cases').status_code == 200
    assert client.post('/api/auth/logout').status_code == 200


@pytest.fixture
def mfa_app(tmp_path):
    app = create_app(staging_settings(tmp_path, require_mfa=True))
    with make_client(app):
        yield app


def test_config_reports_mfa_required(staging_app, mfa_app):
    assert make_client(staging_app).get('/api/config').json()['mfa_required'] is False
    assert make_client(mfa_app).get('/api/config').json()['mfa_required'] is True


@pytest.mark.parametrize('method, path, kwargs', SAMPLE_ENDPOINTS)
def test_mfa_enrolment_required_blocks_everything_else(mfa_app, method, path, kwargs):
    add_user(mfa_app, role='admin')
    client = signed_in(mfa_app)
    r = _call(client, method, path, kwargs)
    assert r.status_code == 403 and detail_code(r) == 'mfa_enrollment_required'


def test_mfa_enrolment_flow_unlocks_the_account(mfa_app):
    user_id = add_user(mfa_app)
    client = signed_in(mfa_app)
    assert client.get('/api/me').status_code == 200
    setup = client.post('/api/auth/staff/mfa/setup')
    assert setup.status_code == 200
    assert client.get('/api/cases').status_code == 403
    enable = client.post('/api/auth/staff/mfa/enable', json={'code': current_code(mfa_app, user_id)})
    assert enable.status_code == 200
    assert client.get('/api/cases').status_code == 200
    assert client.get('/api/me').json()['mfa_enabled'] is True


def test_password_step_comes_before_mfa_enrolment(mfa_app):
    add_user(mfa_app, must_change=True)
    client = signed_in(mfa_app)
    assert detail_code(client.get('/api/cases')) == 'password_change_required'
    assert detail_code(client.post('/api/auth/staff/mfa/setup')) == 'password_change_required'


def test_client_sessions_are_unaffected_by_forced_steps(mfa_app):
    with mfa_app.state.factory() as db:
        from app.db import Contact
        contact = Contact(phone='972500000099', name='איש קשר לדוגמה')
        db.add(contact)
        db.commit()
        token, csrf = security.issue_session(db, mfa_app.state.settings, 'client', contact.id)
    client = make_client(mfa_app)
    client.cookies.set('tik_session', token)
    assert client.get('/api/cases').status_code == 200


# ---- authenticator endpoints

def test_setup_stores_the_secret_encrypted(staging_app):
    user_id = add_user(staging_app)
    client = signed_in(staging_app)
    body = client.post('/api/auth/staff/mfa/setup').json()
    assert body['otpauth_uri'].startswith('otpauth://totp/Tik%3Astaff.one?') and 'issuer=Tik' in body['otpauth_uri']
    stored = get_user(staging_app, user_id).totp_secret
    assert body['secret'] not in stored and stored.startswith('f1:')
    assert security.decrypt_secret(staging_app.state.settings, stored) == body['secret']
    assert get_user(staging_app, user_id).totp_enabled is False


def test_enable_refuses_a_wrong_or_replayed_code(staging_app):
    user_id = add_user(staging_app)
    client = signed_in(staging_app)
    assert detail_code(client.post('/api/auth/staff/mfa/enable', json={'code': '123456'})) in ('mfa_not_started', 'invalid_code')
    client.post('/api/auth/staff/mfa/setup')
    assert detail_code(client.post('/api/auth/staff/mfa/enable', json={'code': 'abcdef'})) == 'invalid_code'
    code = current_code(staging_app, user_id)
    assert client.post('/api/auth/staff/mfa/enable', json={'code': code}).status_code == 200
    assert detail_code(client.post('/api/auth/staff/mfa/setup')) == 'mfa_already_enabled'
    # The same code cannot also be used to sign in.
    assert detail_code(login(make_client(staging_app), code=code)) == 'invalid'


def test_disable_needs_password_and_code(staging_app):
    user_id = add_user(staging_app)
    client = signed_in(staging_app)
    client.post('/api/auth/staff/mfa/setup')
    client.post('/api/auth/staff/mfa/enable', json={'code': current_code(staging_app, user_id, offset_steps=-1)})
    code = current_code(staging_app, user_id)
    bad_password = client.post('/api/auth/staff/mfa/disable', json={'password': 'not-the-password-1', 'code': code})
    assert bad_password.status_code == 403
    bad_code = client.post('/api/auth/staff/mfa/disable', json={'password': PASSWORD, 'code': 'abcdef'})
    assert bad_code.status_code == 403
    ok = client.post('/api/auth/staff/mfa/disable', json={'password': PASSWORD, 'code': code})
    assert ok.status_code == 200
    user = get_user(staging_app, user_id)
    assert user.totp_enabled is False and user.totp_secret is None


def test_test_employees_have_no_password_or_authenticator(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=0))
    with TestClient(app) as client:
        csrf = client.post('/api/test/staff-login').json()['csrf']
        client.headers['X-CSRF-Token'] = csrf
        r = client.post('/api/auth/staff/mfa/setup')
        assert r.status_code == 403 and detail_code(r) == 'not_available'
        r = client.post('/api/auth/staff/password', json={'current': 'x', 'new': OTHER_PASSWORD})
        assert detail_code(r) == 'not_available'
