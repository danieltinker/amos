"""Clients, cases and authorised contacts (spec §7 Clients and contacts)."""
from io import BytesIO
import uuid

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.analysis.types import IdentifierHit, LocalAnalysis, PageText
from app.config import Settings
from app.db import Contact, Document, Grant
from app.main import create_app
from app.pipeline import ingest


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        staff(client)
        yield app, client


def staff(client, n=1):
    client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login', params={'employee': n}).json()['csrf']


def new_client(c, **extra):
    body = {'name': 'לקוחה חדשה', 'identifier': '000000031', 'year': 2025, 'phone': '050-0000031',
            'email': 'New@Example.Invalid'} | extra
    return c.post('/api/clients', json=body)


CONTACT_KEYS = {'id', 'name', 'phone', 'email', 'active', 'can_view_documents', 'client_id', 'created_at'}


def grants(app, contact_id):
    with app.state.factory() as db:
        return {g.case_id: g.can_view_documents for g in db.query(Grant).filter_by(contact_id=contact_id)}


def test_list_clients_shape_and_summary(env):
    _, c = env
    r = c.get('/api/clients').json()
    assert r['total'] == 3 and len(r['items']) == 3
    maya = next(x for x in r['items'] if x['id'] == 'demo-maya')
    assert set(maya) == {'id', 'name', 'identifier', 'phone', 'email', 'occupation', 'sector', 'entity_type',
                         'version', 'cases', 'sector_label', 'partner_identifier', 'partner_name'}
    assert [x['year'] for x in maya['cases']] == [2025, 2024]
    assert maya['cases'][0] == {'id': 'demo-maya-2025', 'year': 2025, 'closed': False, 'total': 2, 'missing': 2,
                                'received': 0, 'approved': 0}


@pytest.mark.parametrize('q,expected', [('מאיה', ['demo-maya']), ('000000002', ['demo-noam']),
                                        ('050-0000003', ['demo-dana']), ('demo-noam@', ['demo-noam']),
                                        ('nobody', [])])
def test_client_search(env, q, expected):
    _, c = env
    assert [x['id'] for x in c.get('/api/clients', params={'q': q}).json()['items']] == expected


def test_client_list_year_and_paging(env):
    _, c = env
    new_client(c, year=2026)
    r = c.get('/api/clients?year=2026').json()
    assert r['total'] == 1 and [x['year'] for x in r['items'][0]['cases']] == [2026]
    page = c.get('/api/clients?limit=2&offset=2').json()
    assert page['total'] == 4 and len(page['items']) == 2


def test_patch_client_with_version(env):
    _, c = env
    r = c.patch('/api/clients/demo-maya', json={'version': 1, 'occupation': 'מעצבת', 'needs_capital': True})
    assert r.status_code == 200 and r.json()['occupation'] == 'מעצבת' and r.json()['version'] == 2
    assert r.json()['needs_capital'] is True and r.json()['identifier'] == '000000001'
    stale = c.patch('/api/clients/demo-maya', json={'version': 1, 'occupation': 'אחר'})
    assert stale.status_code == 409 and stale.json()['detail']['code'] == 'conflict'
    assert c.patch('/api/clients/nobody', json={'version': 1}).status_code == 404
    assert c.patch('/api/clients/demo-maya', json={'version': 2, 'identifier': '999999999'}).json()['identifier'] == '000000001'


def test_open_case_with_requirements_and_copy(env):
    app, c = env
    c.post('/api/cases/demo-maya-2025/requirements', json={'kind': '106', 'owner_identifier': '000000009',
                                                           'issuer': 'EMPLOYER-C'})
    r = c.post('/api/clients/demo-maya/cases', json={'year': 2026, 'copy_from_year': 2025,
                                                    'requirements': ['pension', '106']})
    assert r.status_code == 200, r.text
    case = r.json()
    kinds = sorted((x['kind'], x['owner_identifier'], x['issuer']) for x in case['requirements'])
    assert kinds == [('106', '000000001', ''), ('106', '000000001', 'EMPLOYER-A'), ('106', '000000009', 'EMPLOYER-C'),
                     ('pension', '000000001', ''), ('provident', '000000001', '')]
    assert all(x['status'] == 'missing' for x in case['requirements'])
    assert grants(app, 'demo-maya-contact')[case['id']] is True
    again = c.post('/api/clients/demo-maya/cases', json={'year': 2026})
    assert again.status_code == 409
    assert c.post('/api/clients/demo-maya/cases', json={'year': 2027, 'copy_from_year': 2019}).status_code == 422
    assert c.post('/api/clients/demo-maya/cases', json={'year': 2027, 'copy_from_year': 2023}).status_code == 404
    assert c.post('/api/clients/demo-maya/cases', json={'year': 2027, 'requirements': ['x']}).status_code == 422
    empty = c.post('/api/clients/demo-maya/cases', json={'year': 2027}).json()
    assert empty['requirements'] == []


def test_add_contact_grants_every_open_case(env):
    app, c = env
    with app.state.factory() as db:
        db.get(__import__('app.db', fromlist=['Case']).Case, 'demo-noam-2024').closed = True
        db.commit()
    r = c.post('/api/clients/demo-noam/contacts', json={'name': 'בן זוג', 'phone': '050-1234567',
                                                       'email': 'Partner@Example.Invalid'})
    assert r.status_code == 200, r.text
    contact = r.json()
    assert contact['phone'] == '972501234567' and contact['email'] == 'partner@example.invalid'
    assert contact['client_id'] == 'demo-noam' and contact['can_view_documents'] is False
    assert set(contact) == CONTACT_KEYS
    assert grants(app, contact['id']) == {'demo-noam-2025': False}
    listed = c.get('/api/clients/demo-noam/contacts').json()
    assert {x['id'] for x in listed} == {'demo-noam-contact', contact['id']}


def test_add_contact_links_an_existing_contact(env):
    app, c = env
    r = c.post('/api/clients/demo-dana/contacts', json={'name': 'מאיה', 'phone': '0500000001',
                                                       'can_view_documents': True})
    assert r.status_code == 200 and r.json()['id'] == 'demo-maya-contact'
    assert r.json()['client_id'] == 'demo-maya'
    assert grants(app, 'demo-maya-contact')['demo-dana-2025'] is True


def test_add_contact_validation(env):
    _, c = env
    assert c.post('/api/clients/demo-dana/contacts', json={'name': 'ללא'}).json()['detail']['code'] == 'contact_missing'
    assert c.post('/api/clients/demo-dana/contacts', json={'name': 'שגוי', 'email': 'not-an-email'}).status_code == 422
    conflict = c.post('/api/clients/demo-dana/contacts', json={'name': 'שני', 'phone': '0500000001',
                                                              'email': 'x@example.invalid'})
    assert conflict.status_code == 200
    r = c.post('/api/clients/demo-dana/contacts', json={'name': 'שלישי', 'phone': '0500000002',
                                                       'email': 'x@example.invalid'})
    assert r.status_code == 409 and r.json()['detail']['code'] == 'conflict'
    assert c.post('/api/clients/nobody/contacts', json={'name': 'אף', 'phone': '1'}).status_code == 404


def test_patch_contact(env):
    app, c = env
    r = c.patch('/api/contacts/demo-maya-contact', json={'email': 'maya@example.invalid', 'name': 'מאיה'})
    assert r.status_code == 200 and r.json()['email'] == 'maya@example.invalid'
    taken = c.patch('/api/contacts/demo-noam-contact', json={'phone': '0500000001'})
    assert taken.status_code == 409
    assert c.patch('/api/contacts/demo-noam-contact', json={'active': False}).json()['active'] is False
    assert c.patch('/api/contacts/nobody', json={'active': False}).status_code == 404
    with app.state.factory() as db:
        assert db.get(Contact, 'demo-noam-contact').phone == '972500000002'


def test_new_client_can_enrol_its_own_contact(env):
    app, c = env
    r = new_client(c, enroll_contact=True)
    assert r.status_code == 200, r.text
    case = r.json()
    with app.state.factory() as db:
        contact = db.query(Contact).filter_by(client_id=case['client_id']).one()
        assert contact.phone == '972500000031' and contact.email == 'new@example.invalid'
    assert grants(app, contact.id) == {case['id']: False}
    assert new_client(c, identifier='000000032', phone='', email='', enroll_contact=True).status_code == 422
    plain = new_client(c, identifier='000000033', phone='0500000033', email='')
    with app.state.factory() as db:
        assert db.query(Contact).filter_by(client_id=plain.json()['client_id']).count() == 0


def test_enrolled_contact_is_an_authorised_sender(env):
    """An email from a contact enrolled by email address is scoped to its granted cases."""
    app, c = env
    contact = c.post('/api/clients/demo-maya/contacts', json={'name': 'מאיה', 'email': 'maya.mail@example.invalid'}).json()
    from app.senders import resolve_sender
    with app.state.factory() as db:
        match = resolve_sender(db, 'Maya <MAYA.MAIL@example.invalid>')
        assert match.contact_id == contact['id']
        writer = PdfWriter()
        writer.add_blank_page(100, 100)
        writer.add_metadata({'/Title': uuid.uuid4().hex})
        out = BytesIO()
        writer.write(out)
        d, _ = ingest(db, app.state.settings, data=out.getvalue(), filename='a.pdf', source='email', key='e:1',
                      case_id=None, contact_id=match.contact_id, actor='t', channel='email', entry='connector',
                      sender=match.address)
        doc_id = d.id

    def fake(data, mime, filename, settings):
        return LocalAnalysis(engine='fake', pages=[PageText(1, 'x', 'pdf_text')], kind='provident', year=2025,
                             identifiers=[IdentifierHit('000000001', 1, 'person_id', False)], declared_pages=1)
    app.state.runtime.analyzer = fake
    c.post('/api/test/process-jobs')
    with app.state.factory() as db:
        assert db.get(Document, doc_id).status == 'review'


def test_import_copies_grants_from_enrolled_contacts(env):
    app, c = env
    raw = 'identifier,name\n000000001,מאיה לוי · דוגמה\n000000002,נועם כהן · דוגמה\n000000003,דנה רז · דוגמה\n'.encode()
    batch = c.post('/api/imports/preview', data={'year': '2026'}, files={'file': ('x.csv', raw)}).json()
    assert c.post(f"/api/imports/{batch['id']}/apply").status_code == 200
    maya_2026 = next(x for x in c.get('/api/cases?year=2026').json() if x['client_id'] == 'demo-maya')
    assert grants(app, 'demo-maya-contact')[maya_2026['id']] is True


def test_clients_endpoints_are_staff_only(env):
    _, c = env
    challenge = c.post('/api/auth/request-code', json={'phone': '0500000001'}).json()
    c.headers['X-CSRF-Token'] = c.post('/api/auth/verify', json={'challenge_id': challenge['challenge_id'],
                                                                 'code': challenge['test_outbox_code']}).json()['csrf']
    assert c.get('/api/clients').status_code == 403
    assert c.get('/api/clients/demo-maya/contacts').status_code == 403
    assert c.patch('/api/contacts/demo-maya-contact', json={'active': False}).status_code == 403
