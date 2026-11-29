"""The client's "I don't have this" request leaves a trace until staff decide (migration 0003)."""
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Audit
from app.main import create_app

CASE = 'demo-maya-2025'
REQ = CASE + '-106'


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        yield app, client


def staff(client):
    client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login').json()['csrf']


def portal(client):
    challenge = client.post('/api/auth/request-code', json={'phone': '0500000001'}).json()
    r = client.post('/api/auth/verify', json={'challenge_id': challenge['challenge_id'],
                                              'code': challenge['test_outbox_code']})
    client.headers['X-CSRF-Token'] = r.json()['csrf']


def requirement(client, req_id=REQ):
    return next(r for r in client.get(f'/api/cases/{CASE}').json()['requirements'] if r['id'] == req_id)


def client_asks(client, text='לא עבדתי השנה אצל מעסיק'):
    portal(client)
    r = client.post(f'/api/requirements/{REQ}/not-required', json={'version': 1, 'reason': text})
    assert r.status_code == 200 and r.json() == {'ok': True, 'pending_office_review': True}


def test_client_request_is_stored_and_visible_to_both(env):
    app, c = env
    client_asks(c)
    mine = requirement(c)
    assert mine['pending_client_request']['text'] == 'לא עבדתי השנה אצל מעסיק'
    assert mine['pending_client_request']['at'] > 0 and mine['status'] == 'missing'
    assert 'owner_identifier' not in mine
    staff(c)
    theirs = requirement(c)
    assert theirs['pending_client_request'] == mine['pending_client_request']
    assert requirement(c, CASE + '-provident')['pending_client_request'] is None
    with app.state.factory() as db:
        assert db.query(Audit).filter_by(action='not_required_requested', object_id=REQ).count() == 1


def test_staff_waiver_clears_the_request(env):
    _, c = env
    client_asks(c)
    staff(c)
    r = c.post(f'/api/requirements/{REQ}/not-required', json={'version': requirement(c)['version'],
                                                              'reason': 'אושר בשיחה'})
    assert r.status_code == 200
    after = requirement(c)
    assert after['status'] == 'not_required' and after['pending_client_request'] is None


def test_resolve_keeps_the_requirement_and_shows_the_note(env):
    _, c = env
    client_asks(c)
    staff(c)
    version = requirement(c)['version']
    r = c.post(f'/api/requirements/{REQ}/client-request/resolve',
               json={'version': version, 'note': 'הטופס נדרש; אפשר לבקש אותו מהמעסיק'})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['status'] == 'missing' and body['pending_client_request'] is None
    assert body['reason'] == 'הטופס נדרש; אפשר לבקש אותו מהמעסיק' and body['version'] == version + 1
    assert body['case_id'] == CASE
    again = c.post(f'/api/requirements/{REQ}/client-request/resolve', json={'version': version + 1})
    assert again.status_code == 409 and again.json()['detail']['code'] == 'no_request'
    portal(c)
    assert requirement(c)['reason'] == 'הטופס נדרש; אפשר לבקש אותו מהמעסיק'


def test_resolve_without_note_keeps_reason(env):
    _, c = env
    client_asks(c)
    staff(c)
    r = c.post(f'/api/requirements/{REQ}/client-request/resolve', json={'version': requirement(c)['version']})
    assert r.status_code == 200 and r.json()['reason'] == ''


def test_resolve_errors(env):
    _, c = env
    client_asks(c)
    r = c.post(f'/api/requirements/{REQ}/client-request/resolve', json={'version': 1})
    assert r.status_code == 403
    staff(c)
    stale = c.post(f'/api/requirements/{REQ}/client-request/resolve', json={'version': 99})
    assert stale.status_code == 409 and stale.json()['detail']['code'] == 'conflict'
    missing = c.post('/api/requirements/nope/client-request/resolve', json={'version': 1})
    assert missing.status_code == 404
