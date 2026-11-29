"""Fix round 1: dismissal reason staff-only, issuer choice when filing, plain connection cards,
document history shape, isolated page previews. Real analysis engine, synthetic documents."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.analysis import engine
from e2e_support import (MAYA, MAYA_EMPLOYER, add_requirement, assign, detail, he_bytes, make_app, process,
                         staff_client, upload)

JARGON = ['webhook', 'imap', 'connector', 'fixture', 'סימולטור', 'smtp', 'graph', '.eml', 'tik_', 'whatsapp_',
          'api', 'token', 'clamav']


@pytest.fixture
def office(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    yield app, client
    client.__exit__(None, None, None)


def portal_client(app, phone='050-0000001'):
    portal = TestClient(app)
    code = portal.post('/api/auth/request-code', json={'phone': phone}).json()
    portal.headers['X-CSRF-Token'] = portal.post('/api/auth/verify', json={
        'challenge_id': code['challenge_id'], 'code': code['test_outbox_code']}).json()['csrf']
    return portal


def maya_106(client):
    doc_id = upload(client, '106-maya-2025.pdf', 'paper')
    process(client)
    return detail(client, doc_id)


# ---------------------------------------------------------------- 2. dismissal reason

def test_dismissal_reason_is_staff_only(office):
    app, client = office
    portal = portal_client(app)
    uploaded = portal.post('/api/cases/demo-maya-2025/uploads', data={'upload_id': uuid.uuid4().hex},
                           files={'file': ('x.pdf', he_bytes('irrelevant-flyer.pdf'), 'application/pdf')})
    doc_id = uploaded.json()['receipt_id']
    process(client)
    reason = 'פרסומת של נועם כהן, לא קשור'
    doc = detail(client, doc_id)
    r = client.post(f'/api/documents/{doc_id}/dismiss', json={'version': doc['version'], 'reason': reason})
    assert r.status_code == 200
    staff_view = detail(client, doc_id)
    assert staff_view['dismiss_reason'] == reason
    assert staff_view['explanation'] == 'המשרד טיפל במסמך זה; אין צורך בפעולה נוספת'
    assert 'סומן כלא רלוונטי' not in staff_view['explanation']
    done = client.get('/api/inbox', params={'tab': 'done'}).json()['items']
    assert [item['dismiss_reason'] for item in done if item['id'] == doc_id] == [reason]
    for body in (portal.get('/api/cases').text, portal.get('/api/cases/demo-maya-2025').text):
        assert reason not in body and 'נועם' not in body
    restored = client.post(f'/api/documents/{doc_id}/restore', json={'version': staff_view['version']})
    assert restored.status_code == 200 and restored.json()['dismiss_reason'] is None


def test_an_old_dismissal_explanation_never_reaches_the_portal(office):
    app, client = office
    portal = portal_client(app)
    uploaded = portal.post('/api/cases/demo-maya-2025/uploads', data={'upload_id': uuid.uuid4().hex},
                           files={'file': ('x.pdf', he_bytes('irrelevant-flyer.pdf'), 'application/pdf')})
    with app.state.factory() as db:
        from app.db import Document
        row = db.get(Document, uploaded.json()['receipt_id'])
        row.status = 'dismissed'
        row.explanation = 'סומן כלא רלוונטי: סיבה ישנה עם שם'
        db.commit()
    assert 'סיבה ישנה' not in portal.get('/api/cases/demo-maya-2025').text


# ---------------------------------------------------------------- 3. issuer choice

def test_suggestion_offers_the_lines_when_the_issuer_differs(office):
    _, client = office
    doc = maya_106(client)
    s = doc['suggestion']
    assert s['document_issuer'] == MAYA_EMPLOYER
    assert [(o['issuer'], o['requirement_id']) for o in s['requirement_options']] == [
        ('EMPLOYER-A', 'demo-maya-2025-106')]


def test_assign_without_a_line_asks_to_choose(office):
    _, client = office
    doc = maya_106(client)
    r = assign(client, doc, requirement_id=None)
    assert r.status_code == 409
    body = r.json()['detail']
    assert body['code'] == 'choose_requirement' and body['message']
    assert [o['requirement_id'] for o in body['options']] == ['demo-maya-2025-106']


def test_assign_to_a_chosen_line_of_another_issuer_records_the_correction(office):
    app, client = office
    doc = maya_106(client)
    r = assign(client, doc, requirement_id='demo-maya-2025-106')
    assert r.status_code == 200, r.text
    assert r.json()['requirement']['status'] == 'received'
    correction = detail(client, doc['id'])['proposal']['staff_correction']
    assert correction['issuer'] == 'EMPLOYER-A'
    filed = detail(client, doc['id'])
    approve = client.post(f"/api/documents/{doc['id']}/review", json={
        'version': filed['version'], 'requirement_id': 'demo-maya-2025-106', 'decision': 'approve',
        'confirm_complete': True})
    assert approve.status_code == 200, approve.text       # the correction is not a contradiction


def test_assign_with_new_line_creates_one_with_the_document_issuer(office):
    _, client = office
    doc = maya_106(client)
    r = assign(client, doc, requirement_id=None, new_line=True)
    assert r.status_code == 200, r.text
    assert r.json()['created'] == {'case': False, 'requirement': True}
    assert r.json()['requirement']['issuer'] == MAYA_EMPLOYER


def test_assign_with_new_line_uses_the_given_issuer(office):
    _, client = office
    doc = maya_106(client)
    r = assign(client, doc, requirement_id=None, new_line=True, issuer='מעסיק אחר דוגמה')
    assert r.status_code == 200 and r.json()['requirement']['issuer'] == 'מעסיק אחר דוגמה'


def test_a_free_line_with_a_fitting_issuer_is_used(office):
    _, client = office
    slot = add_requirement(client, 'demo-maya-2025', '106', MAYA, 'אור ים דוגמה בע״מ')   # other quote mark
    doc_id = upload(client, '106-maya-2025.pdf', 'paper')
    process(client)
    assert detail(client, doc_id)['requirement_id'] == slot['id']     # filed automatically
    client.post(f'/api/documents/{doc_id}/unassign', json={'version': detail(client, doc_id)['version']})
    r = assign(client, detail(client, doc_id), client_id='demo-maya', year=2025, kind='106', requirement_id=None)
    assert r.status_code == 200, r.text
    assert r.json()['requirement']['id'] == slot['id']


def test_two_fitting_free_lines_ask_to_choose(office):
    _, client = office
    add_requirement(client, 'demo-maya-2025', '106', MAYA, '')
    doc_id = upload(client, 'irrelevant-flyer.pdf')
    process(client)
    doc = detail(client, doc_id)
    r = client.post(f"/api/documents/{doc['id']}/assign", json={'version': doc['version'], 'client_id': 'demo-maya',
                                                               'year': 2025, 'kind': '106'})
    assert r.status_code == 409 and r.json()['detail']['code'] == 'choose_requirement'
    assert len(r.json()['detail']['options']) == 2


# ---------------------------------------------------------------- 4. connection cards in plain words

def test_connection_cards_use_plain_words(tmp_path):
    app = make_app(tmp_path, imap_host='imap.example.invalid', imap_user='box@example.invalid', imap_password='x',
                   whatsapp_access_token='t', whatsapp_graph_version='v0', webhook_secret='')
    client = staff_client(app)
    cards = client.get('/api/connections').json()
    for card in cards:
        visible = ' '.join(str(card[k] or '') for k in ('label', 'detail', 'last_error')).lower()
        assert not [word for word in JARGON if word in visible], card
        assert card['detail']
    liram = next(c for c in cards if c['id'] == 'liram')
    assert liram['detail'] == 'לירם עדיין לא מחובר. שום דבר לא נשלח ללירם.'
    whatsapp = next(c for c in cards if c['id'] == 'whatsapp')
    assert whatsapp['state'] == 'error' and 'WHATSAPP_' in whatsapp['technical']['last_error']


def test_technical_detail_is_for_admins_only(tmp_path):
    from app import security
    from test_auth_support import PASSWORD, staging_settings
    from app.main import create_app
    app = create_app(staging_settings(tmp_path))
    with app.state.factory() as db:
        security.new_staff_user(db, 'clerk.two', PASSWORD, must_change_password=False)
        db.commit()
    with TestClient(app, base_url='https://testserver') as client:
        client.post('/api/auth/staff-login', json={'username': 'clerk.two', 'password': PASSWORD})
        cards = client.get('/api/connections').json()
    assert all(card['technical'] is None for card in cards)


# ---------------------------------------------------------------- 5. history shape

def test_document_history_has_the_history_item_shape(office):
    _, client = office
    doc = maya_106(client)
    history = detail(client, doc['id'])['history']
    listed = client.get('/api/history', params={'document_id': doc['id']}).json()['items']
    assert [h['id'] for h in history] == [h['id'] for h in reversed(listed)]
    assert history == list(reversed(listed))
    assert set(history[0]) == {'id', 'time', 'action', 'actor', 'actor_name', 'object_id', 'client', 'document',
                               'year', 'details'}


# ---------------------------------------------------------------- 6. isolated previews

def test_preview_renders_in_the_isolated_process(tmp_path, monkeypatch):
    app = make_app(tmp_path, analysis_isolation='process')
    client = staff_client(app)
    calls = []
    real = engine.render_page_isolated
    monkeypatch.setattr(engine, 'render_page_isolated', lambda *a, **k: calls.append(1) or real(*a, **k))
    monkeypatch.setattr(engine, 'render_page', lambda *a, **k: pytest.fail('rendered in the web process'))
    doc_id = upload(client, '106-maya-2025.pdf')
    r = client.get(f'/api/documents/{doc_id}/preview', params={'page': 2})
    assert r.status_code == 200 and r.content.startswith(b'\x89PNG') and calls == [1]


def test_isolated_preview_failure_and_timeout_are_clear(tmp_path, monkeypatch):
    app = make_app(tmp_path, analysis_isolation='process')
    client = staff_client(app)
    doc_id = upload(client, '106-maya-2025.pdf')

    def failing(*args, **kwargs):
        raise engine.PreviewFailed('renderer failed (exit 1)')

    monkeypatch.setattr(engine, 'render_page_isolated', failing)
    r = client.get(f'/api/documents/{doc_id}/preview')
    assert r.status_code == 422 and r.json()['detail']['code'] == 'preview_failed'

    def slow(*args, **kwargs):
        raise engine.PreviewFailed('time limit exceeded', timed_out=True)

    monkeypatch.setattr(engine, 'render_page_isolated', slow)
    r = client.get(f'/api/documents/{doc_id}/preview')
    assert r.status_code == 504 and r.json()['detail']['code'] == 'preview_timeout'


def test_isolated_renderer_enforces_its_time_limit():
    with pytest.raises(engine.PreviewFailed) as failed:
        engine.render_page_isolated(he_bytes('106-maya-2025.pdf'), 'application/pdf', 1, 200, wall_seconds=0.001)
    assert failed.value.timed_out


def test_isolated_renderer_refuses_a_bad_page_and_keeps_the_pixel_cap():
    data = he_bytes('106-maya-2025.pdf')
    with pytest.raises(engine.PreviewFailed):
        engine.render_page_isolated(data, 'application/pdf', 9, 200)
    from PIL import Image
    from io import BytesIO
    png = engine.render_page_isolated(data, 'application/pdf', 1, 10_000)
    assert max(Image.open(BytesIO(png)).size) <= 4000
