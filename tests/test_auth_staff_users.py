"""Admin user management: list, create, change, guard rails and audit."""
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db import Audit
from app.main import create_app

from test_auth_support import (OTHER_PASSWORD, PASSWORD, add_user, detail_code, login, make_client, signed_in,
                               staging_app)  # noqa: F401

FIELDS = {'id', 'username', 'display_name', 'role', 'active', 'mfa_enabled', 'must_change_password',
          'last_login_at', 'created_at'}


def test_list_shape_and_admin_only(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    add_user(staging_app, 'staff.two')
    admin = signed_in(staging_app, 'admin.one')
    users = admin.get('/api/staff-users').json()
    assert [u['username'] for u in users] == ['admin.one', 'staff.two']
    assert all(set(u) == FIELDS for u in users)
    assert 'scrypt$' not in repr(users) and 'f1:' not in repr(users)
    worker = signed_in(staging_app, 'staff.two')
    r = worker.get('/api/staff-users')
    assert r.status_code == 403 and detail_code(r) == 'admin_only'
    assert worker.post('/api/staff-users', json={}).status_code in (403, 422)
    assert make_client(staging_app).get('/api/staff-users').status_code == 401


def test_create_user(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    admin = signed_in(staging_app, 'admin.one')
    r = admin.post('/api/staff-users', json={'username': 'New.Clerk', 'display_name': 'פקידה חדשה',
                                             'role': 'staff', 'password': OTHER_PASSWORD})
    assert r.status_code == 201
    body = r.json()
    assert body['username'] == 'new.clerk' and body['must_change_password'] is True and body['active'] is True
    duplicate = admin.post('/api/staff-users', json={'username': 'new.clerk', 'role': 'staff', 'password': OTHER_PASSWORD})
    assert duplicate.status_code == 409 and detail_code(duplicate) == 'username_taken'
    weak = admin.post('/api/staff-users', json={'username': 'weak.one', 'role': 'staff', 'password': 'short'})
    assert weak.status_code == 422
    bad_name = admin.post('/api/staff-users', json={'username': 'a b', 'role': 'staff', 'password': OTHER_PASSWORD})
    assert bad_name.status_code == 422
    first = login(make_client(staging_app), 'new.clerk', OTHER_PASSWORD)
    assert first.status_code == 200 and first.json()['must_change_password'] is True


def test_patch_fields(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    user_id = add_user(staging_app, 'staff.two')
    admin = signed_in(staging_app, 'admin.one')
    r = admin.patch(f'/api/staff-users/{user_id}', json={'display_name': 'שם חדש', 'role': 'admin'})
    assert r.json()['display_name'] == 'שם חדש' and r.json()['role'] == 'admin'
    r = admin.patch(f'/api/staff-users/{user_id}', json={'active': False})
    assert r.json()['active'] is False
    assert login(make_client(staging_app), 'staff.two').status_code == 401
    admin.patch(f'/api/staff-users/{user_id}', json={'active': True})
    assert login(make_client(staging_app), 'staff.two').status_code == 200
    assert admin.patch('/api/staff-users/missing', json={'active': True}).status_code == 404
    weak = admin.patch(f'/api/staff-users/{user_id}', json={'new_password': 'password1234'})
    assert weak.status_code == 422 and detail_code(weak) == 'weak_password'


def test_reset_password_and_mfa(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    user_id = add_user(staging_app, 'staff.two')
    with staging_app.state.factory() as db:
        from app.db import StaffUser
        user = db.get(StaffUser, user_id)
        user.totp_enabled = True
        user.totp_secret = 'f1:placeholder'
        user.locked_until = 9e12
        db.commit()
    admin = signed_in(staging_app, 'admin.one')
    r = admin.patch(f'/api/staff-users/{user_id}', json={'new_password': OTHER_PASSWORD, 'reset_mfa': True})
    assert r.json()['mfa_enabled'] is False and r.json()['must_change_password'] is True
    assert login(make_client(staging_app), 'staff.two', OTHER_PASSWORD).status_code == 200


def test_last_active_admin_cannot_be_deactivated_or_demoted(staging_app):
    admin_id = add_user(staging_app, 'admin.one', role='admin')
    admin = signed_in(staging_app, 'admin.one')
    demote = admin.patch(f'/api/staff-users/{admin_id}', json={'role': 'staff'})
    assert demote.status_code == 409 and detail_code(demote) == 'last_admin'
    second_id = add_user(staging_app, 'admin.two', role='admin', active=False)
    # An inactive admin does not count.
    assert detail_code(admin.patch(f'/api/staff-users/{admin_id}', json={'role': 'staff'})) == 'last_admin'
    admin.patch(f'/api/staff-users/{second_id}', json={'active': True})
    assert admin.patch(f'/api/staff-users/{admin_id}', json={'role': 'staff'}).status_code == 200


def test_last_admin_rule_with_the_test_employee(tmp_path):
    """In the test environment a test employee (who counts as admin) can manage users, but the last
    real admin is still protected."""
    app = create_app(Settings(data_dir=tmp_path, workers=0))
    with TestClient(app) as client:
        admin_id = add_user(app, 'admin.one', role='admin')
        client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login').json()['csrf']
        assert client.get('/api/staff-users').status_code == 200
        r = client.patch(f'/api/staff-users/{admin_id}', json={'active': False})
        assert detail_code(r) == 'last_admin'


def test_admin_cannot_deactivate_themself(staging_app):
    admin_id = add_user(staging_app, 'admin.one', role='admin')
    add_user(staging_app, 'admin.two', role='admin')
    admin = signed_in(staging_app, 'admin.one')
    r = admin.patch(f'/api/staff-users/{admin_id}', json={'active': False})
    assert r.status_code == 409 and detail_code(r) == 'cannot_deactivate_self'


def test_changes_are_audited_without_passwords(staging_app):
    add_user(staging_app, 'admin.one', role='admin')
    admin = signed_in(staging_app, 'admin.one')
    created = admin.post('/api/staff-users', json={'username': 'staff.two', 'role': 'staff', 'password': OTHER_PASSWORD}).json()
    admin.patch(f"/api/staff-users/{created['id']}", json={'role': 'admin', 'new_password': 'quiet-meadow-river-8'})
    with staging_app.state.factory() as db:
        rows = db.scalars(select(Audit).where(Audit.action.like('staff_user.%')).order_by(Audit.created_at)).all()
        stored = repr([(r.action, r.details) for r in rows])
    assert [r.action for r in rows] == ['staff_user.created', 'staff_user.updated']
    assert rows[1].details['role'] == {'from': 'staff', 'to': 'admin'} and rows[1].details['password_reset'] is True
    for secret in [OTHER_PASSWORD, 'quiet-meadow-river-8', PASSWORD]:
        assert secret not in stored
