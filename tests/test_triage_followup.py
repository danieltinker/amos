"""Follow-up endpoints: client detail, history, restore, names, requirement options, contacts."""
from io import BytesIO
import uuid

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.analysis.types import IdentifierHit, LocalAnalysis, PageText
from app.config import Settings
from app.db import Case, Client, Requirement
from app.main import create_app
from app.pipeline import ingest

CASE = 'demo-maya-2025'
MAYA = '000000001'
CONTACT_KEYS = {'id', 'name', 'phone', 'email', 'active', 'can_view_documents', 'client_id', 'created_at'}


def make_pdf():
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.add_metadata({'/Title': uuid.uuid4().hex})
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def analyzer(kind='106', year=2025, ids=(MAYA,), issuer=None):
    def run(data, mime, filename, settings):
        return LocalAnalysis(engine='fake', engine_version='9.9', pages=[PageText(1, 'synthetic', 'pdf_text')],
                             kind=kind, year=year, identifiers=[IdentifierHit(v, 1, 'person_id', False) for v in ids],
                             issuer=issuer, declared_pages=1)
    return run


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        staff(client)
        yield app, client


def staff(client, n=1):
    client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login', params={'employee': n}).json()['csrf']


def connector_doc(app, source='email', channel='email'):
    with app.state.factory() as db:
        d, _ = ingest(db, app.state.settings, data=make_pdf(), filename='mail.pdf', source=source,
                      key='t:' + uuid.uuid4().hex, case_id=None, contact_id=None, actor='connector',
                      channel=channel, entry='connector', sender='someone@example.invalid')
        return d.id


def process(app, client, fake=None):
    app.state.runtime.analyzer = fake or analyzer()
    client.post('/api/test/process-jobs')


def detail(client, doc_id):
    return client.get(f'/api/documents/{doc_id}').json()


# ---------------------------------------------------------------- GET /api/clients/{id}

def test_client_detail(env):
    _, c = env
    r = c.get('/api/clients/demo-maya')
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {'client', 'cases', 'contacts'}
    listed = next(x for x in c.get('/api/clients').json()['items'] if x['id'] == 'demo-maya')
    assert body['client'] == listed
    assert [x['year'] for x in body['cases']] == [2025, 2024]
    assert body['cases'][0]['requirements'] and 'client' in body['cases'][0]
    assert [x['id'] for x in body['contacts']] == ['demo-maya-contact']
    assert set(body['contacts'][0]) == CONTACT_KEYS and body['contacts'][0]['can_view_documents'] is True
    assert c.get('/api/clients/nobody').status_code == 404


def test_client_detail_without_cases(env):
    app, c = env
    with app.state.factory() as db:
        db.add(Client(id='lonely', name='לקוח ללא תיק', identifier='000000055'))
        db.commit()
    body = c.get('/api/clients/lonely').json()
    assert body['cases'] == [] and body['contacts'] == [] and body['client']['cases'] == []


def test_contact_shape_everywhere(env):
    _, c = env
    added = c.post('/api/clients/demo-dana/contacts', json={'name': 'נציג', 'email': 'rep@example.invalid',
                                                           'can_view_documents': True}).json()
    patched = c.patch(f"/api/contacts/{added['id']}", json={'name': 'נציג חדש'}).json()
    listed = c.get('/api/clients/demo-dana/contacts').json()
    for contact in [added, patched, *listed]:
        assert set(contact) == CONTACT_KEYS
    assert added['can_view_documents'] is True and patched['can_view_documents'] is True


# ---------------------------------------------------------------- history

def test_history_resolves_names(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    staff(c, 2)
    d = detail(c, doc_id)
    c.post(f'/api/documents/{doc_id}/assign', json={'version': d['version'], 'client_id': 'demo-maya',
                                                    'year': 2025, 'kind': '106'})
    body = c.get('/api/history', params={'document_id': doc_id}).json()
    assert body['total'] == 3
    assigned, processed, stored = body['items']
    assert set(assigned) == {'id', 'time', 'action', 'actor', 'actor_name', 'object_id', 'client', 'document',
                             'year', 'details'}
    assert (assigned['action'], assigned['actor_name']) == ('document_assigned', 'עובדת בדיקה 2')
    assert processed['actor_name'] == 'המערכת' and stored['actor'] == 'connector'
    assert assigned['client'] == {'id': 'demo-maya', 'name': 'מאיה לוי · דוגמה'}
    assert assigned['document'] == {'id': doc_id, 'filename': 'mail.pdf', 'kind_label': 'טופס 106'}
    assert assigned['year'] == 2025
    assert c.get('/api/audit').status_code == 200 and isinstance(c.get('/api/audit').json(), list)


def test_history_by_client_and_paging(env):
    _, c = env
    c.post(f'/api/cases/{CASE}/requirements', json={'kind': '867', 'owner_identifier': MAYA})
    c.post('/api/requirements/demo-noam-2025-867/not-required', json={'version': 1, 'reason': 'סגר חשבון'})
    maya = c.get('/api/history', params={'client_id': 'demo-maya'}).json()
    assert maya['total'] == 1 and maya['items'][0]['action'] == 'requirement_added'
    assert maya['items'][0]['client']['id'] == 'demo-maya' and maya['items'][0]['year'] == 2025
    noam = c.get('/api/history', params={'client_id': 'demo-noam'}).json()
    assert [x['action'] for x in noam['items']] == ['requirement_waived']
    page = c.get('/api/history', params={'limit': 1, 'offset': 1}).json()
    assert page['total'] == 2 and len(page['items']) == 1


def test_history_names_a_client_actor(env):
    _, c = env
    challenge = c.post('/api/auth/request-code', json={'phone': '0500000001'}).json()
    c.headers['X-CSRF-Token'] = c.post('/api/auth/verify', json={'challenge_id': challenge['challenge_id'],
                                                                 'code': challenge['test_outbox_code']}).json()['csrf']
    c.post(f'/api/requirements/{CASE}-106/not-required', json={'version': 1, 'reason': 'אין לי'})
    assert c.get('/api/history').status_code == 403
    staff(c)
    item = c.get('/api/history').json()['items'][0]
    assert item['actor_name'] == 'מאיה לוי · דוגמה' and item['client']['id'] == 'demo-maya'


# ---------------------------------------------------------------- restore

def test_restore_returns_dismissed_document_with_its_suggestion(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    d = detail(c, doc_id)
    suggestion = d['suggestion']
    c.post(f'/api/documents/{doc_id}/dismiss', json={'version': d['version'], 'reason': 'פרסומת'})
    version = detail(c, doc_id)['version']
    r = c.post(f'/api/documents/{doc_id}/restore', json={'version': version})
    assert r.status_code == 200
    assert r.json()['status'] == 'needs_matching' and r.json()['suggestion'] == suggestion
    again = c.post(f'/api/documents/{doc_id}/restore', json={'version': version + 1})
    assert again.status_code == 409 and again.json()['detail']['code'] == 'not_assignable'
    assert detail(c, doc_id)['history'][-1]['action'] == 'document_restored'


def test_restore_after_assignment_rebuilds_the_suggestion(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    d = detail(c, doc_id)
    c.post(f'/api/documents/{doc_id}/assign', json={'version': d['version'], 'client_id': 'demo-maya',
                                                    'year': 2025, 'kind': '106'})
    d = detail(c, doc_id)
    assert d['suggestion'] is None
    c.post(f'/api/documents/{doc_id}/dismiss', json={'version': d['version'], 'reason': 'מסמך כפול'})
    stale = c.post(f'/api/documents/{doc_id}/restore', json={'version': d['version']})
    assert stale.status_code == 409 and stale.json()['detail']['code'] == 'conflict'
    r = c.post(f'/api/documents/{doc_id}/restore', json={'version': d['version'] + 1}).json()
    assert r['status'] == 'needs_matching' and r['case_id'] is None and r['requirement_id'] is None
    assert r['suggestion']['action'] == 'assign' and r['suggestion']['client']['id'] == 'demo-maya'


def test_restored_whatsapp_material_stays_restricted(env):
    app, c = env
    doc_id = connector_doc(app, source='whatsapp', channel='whatsapp')
    process(app, c)
    d = detail(c, doc_id)
    assert d['status'] == 'restricted'
    c.post(f'/api/documents/{doc_id}/dismiss', json={'version': d['version'], 'reason': 'לא שלנו'})
    r = c.post(f'/api/documents/{doc_id}/restore', json={'version': d['version'] + 1})
    assert r.json()['status'] == 'restricted'


# ---------------------------------------------------------------- names and requirement options

def test_assigned_and_reviewed_names(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    staff(c, 3)
    d = detail(c, doc_id)
    c.post(f'/api/documents/{doc_id}/assign', json={'version': d['version'], 'client_id': 'demo-maya',
                                                    'year': 2025, 'kind': '106'})
    d = detail(c, doc_id)
    assert d['assigned_by_name'] == 'עובדת בדיקה 3' and d['reviewed_by_name'] is None
    staff(c, 4)
    c.post(f'/api/documents/{doc_id}/review', json={'version': d['version'], 'requirement_id': CASE + '-106'})
    d = detail(c, doc_id)
    assert d['reviewed_by_name'] == 'עובדת בדיקה 4' and d['readable_pages'] == [1]


def test_readable_pages_null_without_analysis(env):
    app, c = env
    doc_id = connector_doc(app)
    assert detail(c, doc_id)['readable_pages'] is None


def test_requirement_options_for_two_employers(env):
    app, c = env
    c.post(f'/api/cases/{CASE}/requirements', json={'kind': '106', 'owner_identifier': MAYA, 'issuer': 'EMPLOYER-B'})
    doc_id = connector_doc(app)
    process(app, c, analyzer(issuer='EMPLOYER-A'))
    options = detail(c, doc_id)['suggestion']['requirement_options']
    assert detail(c, doc_id)['suggestion']['document_issuer'] == 'EMPLOYER-A'
    assert [(o['issuer'], o['status'], o['case_id']) for o in options] == [('EMPLOYER-A', 'missing', CASE),
                                                                         ('EMPLOYER-B', 'missing', CASE)]
    assert set(options[0]) == {'requirement_id', 'label', 'issuer', 'status', 'case_id', 'occurrence'}
    with app.state.factory() as db:
        db.get(Requirement, CASE + '-106').status = 'not_required'
        db.commit()
    # One line left, but it expects another issuer than the document names: still a choice.
    suggestion = detail(c, doc_id)['suggestion']
    assert [o['issuer'] for o in suggestion['requirement_options']] == ['EMPLOYER-B']
    with app.state.factory() as db:
        db.get(Requirement, CASE + '-106').status = 'missing'
        db.get(Requirement, [o['requirement_id'] for o in options if o['issuer'] == 'EMPLOYER-B'][0]).status = 'not_required'
        db.commit()
    # One line left whose issuer fits: nothing to choose.
    assert detail(c, doc_id)['suggestion']['requirement_options'] == []
    inbox_item = c.get('/api/inbox').json()['items'][0]
    assert inbox_item['suggestion']['requirement_options'] == []


def test_assign_created_flags(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c, analyzer(kind=None))
    with app.state.factory() as db:
        assert db.get(Case, CASE)
    d = detail(c, doc_id)
    r = c.post(f'/api/documents/{doc_id}/assign', json={'version': d['version'], 'client_id': 'demo-maya',
                                                        'year': 2025, 'kind': 'pension'})
    assert r.json()['created'] == {'case': False, 'requirement': True}
