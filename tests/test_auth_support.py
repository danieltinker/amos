"""Shared helpers for the tests/test_auth_*.py files (no tests here).

All names and passwords are synthetic.
"""
import os

import pytest
from fastapi.testclient import TestClient

from app import security
from app.config import Settings
from app.main import create_app

SECRET = 's' * 40
PASSWORD = 'correct-horse-battery-7'
OTHER_PASSWORD = 'violet-lantern-orbit-42'


def staging_settings(tmp_path, **extra):
    database_url = os.getenv('DATABASE_URL') or 'sqlite:///' + str(tmp_path / 'staging.sqlite')
    values = dict(environment='staging', data_dir=tmp_path, workers=0, secret=SECRET,
                  public_url='http://localhost:8151', allow_sqlite=True, database_url=database_url)
    values.update(extra)
    return Settings(**values)


def make_client(app):
    # base_url https so that the Secure cookie is sent back by the test client.
    return TestClient(app, base_url='https://testserver')


@pytest.fixture
def staging_app(tmp_path):
    app = create_app(staging_settings(tmp_path))
    with make_client(app):
        yield app


def add_user(app, username='staff.one', password=PASSWORD, *, role='staff', display_name='עובדת לדוגמה',
             must_change=False, active=True):
    with app.state.factory() as db:
        user = security.new_staff_user(db, username, password, display_name=display_name, role=role,
                                       must_change_password=must_change)
        user.active = active
        db.commit()
        return user.id


def get_user(app, user_id):
    from app.db import StaffUser
    with app.state.factory() as db:
        return db.get(StaffUser, user_id)


def login(client, username='staff.one', password=PASSWORD, code=None):
    """Sign in and set the CSRF header. Returns the response."""
    body = {'username': username, 'password': password}
    if code is not None:
        body['code'] = code
    response = client.post('/api/auth/staff-login', json=body)
    if response.status_code == 200:
        client.headers['X-CSRF-Token'] = response.json()['csrf']
    return response


def signed_in(app, username='staff.one', password=PASSWORD):
    client = make_client(app)
    response = login(client, username, password)
    assert response.status_code == 200, response.text
    return client


def detail_code(response):
    detail = response.json().get('detail')
    return detail.get('code') if isinstance(detail, dict) else None


def current_code(app, user_id, now=None, offset_steps=0):
    """The authenticator code a phone would show for this user."""
    with app.state.factory() as db:
        from app.db import StaffUser
        user = db.get(StaffUser, user_id)
        secret = security.decrypt_secret(app.state.settings, user.totp_secret)
    step = security.totp_step(now) + offset_steps
    return security.hotp(security._b32decode(secret), step)
