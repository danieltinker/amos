"""Fix round 4: whose document it is and who may see it (verification2 V1a/b, N1–N7, V11–V18).

Real analysis engine over fixtures/he/, synthetic data only, no network.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import Document, Requirement
from e2e_support import (DANA, MAYA, NOAM, add_requirement, assign, detail, he_bytes, make_app, mime_of,
                         process, staff_client, upload)

REASON = 'נבדק מול הלקוח בטלפון'


@pytest.fixture
def office(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    yield app, client
    client.__exit__(None, None, None)


def portal_client(app, phone):
    portal = TestClient(app)
    code = portal.post('/api/auth/request-code', json={'phone': phone}).json()
    portal.headers['X-CSRF-Token'] = portal.post('/api/auth/verify', json={
        'challenge_id': code['challenge_id'], 'code': code['test_outbox_code']}).json()['csrf']
    return portal


def portal_upload(portal, case_id, name):
    r = portal.post(f'/api/cases/{case_id}/uploads', data={'upload_id': uuid.uuid4().hex},
                    files={'file': (name, he_bytes(name), mime_of(name))})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def approve(client, doc_id, requirement_id, **extra):
    doc = detail(client, doc_id)
    return client.post(f'/api/documents/{doc_id}/review', json={
        'version': doc['version'], 'requirement_id': requirement_id, 'decision': 'approve',
        'confirm_complete': True} | extra)


def assign_body(doc, **values):
    return {'version': doc['version'], **values}


# ---------------------------------------------------------------- A. identity evidence (V1a, N3)

@pytest.mark.skipif(__import__('shutil').which('tesseract') is None, reason='tesseract is not installed')
def test_a_scan_whose_id_has_no_label_is_still_checked(office):
    app, client = office
    dana = portal_client(app, '050-0000003')
    doc_id = portal_upload(dana, 'demo-dana-2025', '867-maya-2025-scan.png')
    process(client)
    doc = detail(client, doc_id)
    body = assign_body(doc, client_id='demo-dana', year=2025, kind='867', owner_identifier=DANA,
                       new_line=True, requirement_id=None)
    refused = client.post(f'/api/documents/{doc_id}/assign', json=body)
    assert refused.status_code == 409 and refused.json()['detail']['code'] == 'identity_mismatch'
    assert MAYA in refused.json()['detail']['identifiers']
    ok = client.post(f'/api/documents/{doc_id}/assign', json=body | {'override_reason': REASON})
    assert ok.status_code == 200, ok.text
    warning = detail(client, doc_id)['identity_warning']
    assert warning and warning['override']['reason'] == REASON
    line = ok.json()['requirement']['id']
    assert approve(client, doc_id, line).json()['detail']['code'] == 'identity_mismatch'
    assert approve(client, doc_id, line, override_reason=REASON).status_code == 200
    assert detail(client, doc_id)['identity_warning']['override']['reason'] == REASON   # kept after approval


def test_an_unlabelled_known_number_counts_as_evidence(office, monkeypatch):
    from app import analysis
    from app.analysis.types import IdentifierHit
    real = analysis.analyze

    def unlabelled(data, mime, filename='', settings=None):
        result = real(data, mime, filename, settings)
        result.identifiers = [IdentifierHit(MAYA, 1, 'unknown', False)]
        return result

    app, client = office
    app.state.runtime.analyzer = unlabelled
    doc_id = upload(client, '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    r = client.post(f'/api/documents/{doc_id}/assign', json=assign_body(
        doc, client_id='demo-noam', year=2025, kind='867'))
    assert r.status_code == 409 and r.json()['detail']['identifiers'] == [MAYA]


def test_no_evidence_is_not_blocked_and_says_so(office):
    _, client = office
    doc_id = upload(client, 'irrelevant-flyer.pdf')
    process(client)
    assert detail(client, doc_id)['identity_note'] == 'no_id_found'
    r = assign(client, detail(client, doc_id), client_id='demo-noam', year=2025, kind='other', owner_identifier=NOAM)
    assert r.status_code == 200
    assert detail(client, doc_id)['identity_note'] == 'no_id_found'
    with_ids = upload(client, 'provident-dana-2025.pdf')
    process(client)
    assert detail(client, with_ids)['identity_note'] is None


# ---------------------------------------------------------------- B. another person's name (V1b, N5)

def test_a_new_line_for_another_owner_needs_a_reason(office):
    _, client = office
    doc_id = upload(client, '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    body = assign_body(doc, client_id='demo-noam', year=2025, kind='867', owner_identifier=MAYA,
                       new_line=True)
    refused = client.post(f'/api/documents/{doc_id}/assign', json=body)
    assert refused.status_code == 409 and refused.json()['detail']['code'] == 'other_owner'
    ok = client.post(f'/api/documents/{doc_id}/assign', json=body | {'other_owner_reason': 'חשבון משותף של בני הזוג'})
    assert ok.status_code == 200, ok.text
    actions = [h['action'] for h in detail(client, doc_id)['history']]
    assert 'other_owner_line' in actions


def test_an_existing_line_for_another_owner_needs_no_reason(office):
    _, client = office
    line = add_requirement(client, 'demo-noam-2025', '867', MAYA)
    doc_id = upload(client, '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    r = client.post(f'/api/documents/{doc_id}/assign', json=assign_body(
        doc, client_id='demo-noam', year=2025, kind='867', owner_identifier=MAYA, requirement_id=line['id']))
    assert r.status_code == 200, r.text


def test_a_line_of_another_kind_does_not_make_its_case_a_candidate(office):
    _, client = office
    add_requirement(client, 'demo-noam-2025', 'pension', MAYA)      # Noam's case holds a Maya line
    doc_id = upload(client, '867-maya-2025.pdf')
    process(client)
    s = detail(client, doc_id)['suggestion']
    assert [c['id'] for c in s['candidates']] == ['demo-maya']
    assert not any(h['client']['id'] == 'demo-noam' for h in s['hints'])


def test_a_line_of_the_same_kind_and_year_is_a_hint_not_a_candidate(office):
    app, client = office
    add_requirement(client, 'demo-noam-2025', '867', MAYA)
    # From an unknown mail sender: a suggestion only, so we can read it.
    from app.pipeline import ingest
    with app.state.factory() as db:
        doc, _ = ingest(db, app.state.settings, data=he_bytes('867-maya-2025.pdf'), filename='bank.pdf',
                        source='email', key='email:t:1#1', case_id=None, contact_id=None, actor='connector',
                        channel='email', entry='connector', sender='stranger@example.invalid')
        doc_id = doc.id
    process(client)
    s = detail(client, doc_id)['suggestion']
    assert [c['id'] for c in s['candidates']] == ['demo-maya']
    assert {'client': {'id': 'demo-noam', 'name': 'נועם כהן · דוגמה', 'identifier': NOAM},
            'reason': 'line_owner'} in s['hints']


def test_an_existing_line_with_that_owner_files_without_questions(office):
    _, client = office
    line = add_requirement(client, 'demo-noam-2025', '867', MAYA)
    doc_id = upload(client, '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    assert doc['requirement_id'] == line['id'] and doc['identity_warning'] is None


# ---------------------------------------------------------------- C. what a client can see (N2)

def test_a_staff_hint_is_not_visible_to_the_client_until_filed_and_approved(office):
    app, client = office
    r = client.post('/api/intake/uploads', data={'upload_id': 'h', 'channel': 'paper', 'client_id': 'demo-noam',
                                                  'year': '2025'},
                    files={'file': ('m.pdf', he_bytes('106-maya-2025.pdf'), 'application/pdf')})
    assert r.status_code == 200
    doc_id = r.json()['receipt_id']
    assert r.json()['document']['case_id'] is None and r.json()['case_id'] == 'demo-noam-2025'
    noam = portal_client(app, '050-0000002')
    assert doc_id not in noam.get('/api/cases/demo-noam-2025').text
    assert noam.get(f'/api/documents/{doc_id}/content').status_code == 403
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['identity_warning']
    assert noam.get(f'/api/documents/{doc_id}/content').status_code == 403


def test_the_portal_lists_only_own_uploads_and_approved_filed_documents(office):
    app, client = office
    review_doc = upload(client, 'provident-dana-2025.pdf')
    process(client)
    dana = portal_client(app, '050-0000003')
    own = portal_upload(dana, 'demo-dana-2025', 'life-insurance-dana-2025.pdf')
    listed = {d['id'] for d in dana.get('/api/cases/demo-dana-2025').json()['documents']}
    assert listed == {own}
    assert dana.get(f'/api/documents/{review_doc}/content').status_code == 403
    assert approve(client, review_doc, 'demo-dana-2025-provident').status_code == 200
    listed = {d['id'] for d in dana.get('/api/cases/demo-dana-2025').json()['documents']}
    assert listed == {own, review_doc}
    assert dana.get(f'/api/documents/{review_doc}/content').status_code == 200
    assert dana.get(f'/api/documents/{own}/content').status_code == 200


# ---------------------------------------------------------------- D. copies and moving (N1, N6)

def test_a_clients_wrong_upload_does_not_block_the_offices_copy(office):
    app, client = office
    noam = portal_client(app, '050-0000002')
    portal_doc = portal_upload(noam, 'demo-noam-2025', '106-maya-2025.pdf')
    office_copy = client.post('/api/intake/uploads', data={'upload_id': 'o', 'channel': 'paper'},
                              files={'file': ('106.pdf', he_bytes('106-maya-2025.pdf'), 'application/pdf')})
    assert office_copy.status_code == 200 and office_copy.json()['duplicate'] is False
    assert office_copy.json()['receipt_id'] != portal_doc


def test_a_dismissed_copy_does_not_block(office):
    _, client = office
    first = upload(client, 'irrelevant-flyer.pdf')
    process(client)
    doc = detail(client, first)
    client.post(f'/api/documents/{first}/dismiss', json={'version': doc['version'], 'reason': 'פרסומת לא קשורה'})
    again = client.post('/api/intake/uploads', data={'upload_id': 'a', 'channel': 'paper'},
                        files={'file': ('f.pdf', he_bytes('irrelevant-flyer.pdf'), 'application/pdf')})
    assert again.json()['duplicate'] is False


def test_an_unfiled_office_copy_still_counts(office):
    _, client = office
    first = upload(client, 'irrelevant-flyer.pdf')
    again = client.post('/api/intake/uploads', data={'upload_id': 'b', 'channel': 'email'},
                        files={'file': ('f.pdf', he_bytes('irrelevant-flyer.pdf'), 'application/pdf')})
    assert again.json()['duplicate'] is True and again.json()['receipt_id'] == first


def test_staff_move_a_portal_upload_with_a_reason(office):
    app, client = office
    noam = portal_client(app, '050-0000002')
    doc_id = portal_upload(noam, 'demo-noam-2025', '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    body = assign_body(doc, client_id='demo-maya', year=2025, kind='867', new_line=True)
    refused = client.post(f'/api/documents/{doc_id}/assign', json=body)
    assert refused.status_code == 409 and refused.json()['detail']['code'] == 'move_needs_reason'
    moved = client.post(f'/api/documents/{doc_id}/assign', json=body | {'move_reason': 'הלקוח שלח מסמך של אחר'})
    assert moved.status_code == 200, moved.text
    assert moved.json()['document']['case_id'] == 'demo-maya-2025'
    portal = noam.get('/api/cases/demo-noam-2025').json()
    receipts = [d for d in portal['documents'] if d['id'] == doc_id]
    assert receipts and receipts[0]['status'] == 'moved'
    assert 'מאיה' not in str(receipts) and MAYA not in str(receipts)
    assert any(h['action'] == 'document_moved' for h in detail(client, doc_id)['history'])


# ---------------------------------------------------------------- 1. a line the filing created (N4)

def test_a_line_created_by_filing_can_be_removed_on_unassign(office):
    app, client = office
    doc_id = upload(client, '106-noam-2025-visual.pdf')
    process(client)
    r = assign(client, detail(client, doc_id))
    assert r.status_code == 200 and r.json()['created']['requirement'] is True
    line = r.json()['requirement']['id']
    doc = detail(client, doc_id)
    assert doc['created_line'] == {'requirement_id': line, 'label': 'טופס 106'}
    r = client.post(f'/api/documents/{doc_id}/unassign', json={'version': doc['version'], 'remove_created_line': True})
    assert r.status_code == 200, r.text
    with app.state.factory() as db:
        assert db.get(Requirement, line) is None
    assert detail(client, doc_id)['created_line'] is None


# ---------------------------------------------------------------- 2. reasons of at least 5 characters (N7)

def test_recorded_reasons_need_five_characters(office):
    _, client = office
    doc_id = upload(client, '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    for extra in [{'override_reason': 'xxxx'}, {'other_owner_reason': 'abcd'}, {'move_reason': 'abcd'}]:
        r = client.post(f'/api/documents/{doc_id}/assign', json=assign_body(
            doc, client_id='demo-noam', year=2025, kind='867') | extra)
        assert r.status_code == 422, extra
    assert client.post(f'/api/documents/{doc_id}/dismiss', json={'version': doc['version'], 'reason': 'abcd'}).status_code == 422
    assert client.post(f'/api/documents/{doc_id}/reopen', json={'version': doc['version'], 'reason': 'abcd'}).status_code == 422


# ---------------------------------------------------------------- 3. true sentences (V11)

def test_one_named_client_with_a_staff_hint_is_not_several(office):
    _, client = office
    doc_id = upload(client, '106-maya-2025.pdf', client_id='demo-noam')
    process(client)
    s = detail(client, doc_id)['suggestion']
    assert [c['id'] for c in s['candidates']] == ['demo-maya']
    assert {'client': {'id': 'demo-noam', 'name': 'נועם כהן · דוגמה', 'identifier': NOAM},
            'reason': 'staff_hint'} in s['hints']
    assert not any('כמה לקוחות' in r for r in s['reasons'])
    reasons = ' '.join(s['reasons'])
    assert reasons.count(MAYA) <= 1


def test_page_note_agrees_with_the_explanation(office, monkeypatch):
    from app import analysis
    real = analysis.analyze

    def fewer_declared(data, mime, filename='', settings=None):
        result = real(data, mime, filename, settings)
        result.declared_pages = 1
        result.warnings.append('document says 1 pages; file has 2')
        return result

    app, client = office
    app.state.runtime.analyzer = fewer_declared
    doc_id = upload(client, '106-maya-2025.pdf', sender='x@example.invalid')
    process(client)
    doc = detail(client, doc_id)
    assert not any('חסר עמוד' in n for n in doc['notes'])
    assert any('יותר עמודים' in n for n in doc['notes'])


# ---------------------------------------------------------------- 4. GIF wording; email not retriable (V13)

def test_gif_wording_and_email_without_attachment_is_not_retriable(office):
    from io import BytesIO
    from PIL import Image
    _, client = office
    out = BytesIO()
    Image.new('RGB', (20, 20)).save(out, 'GIF')
    r = client.post('/api/intake/uploads', data={'upload_id': 'g', 'channel': 'paper'},
                    files={'file': ('a.jpg', out.getvalue(), 'image/jpeg')})
    assert r.json()['detail']['message'].startswith('זוהי תמונת GIF')
    from email.message import EmailMessage
    from email import policy
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = 'a@example.invalid'
    msg['Message-ID'] = '<n@example.invalid>'
    msg.set_content('ריק')
    e = client.post('/api/intake/email-file', data={'upload_id': 'e'},
                    files={'file': ('m.eml', msg.as_bytes(), 'message/rfc822')})
    assert e.status_code == 200 and e.json()['retriable'] is False
    problem = client.get('/api/inbox').json()['problems'][0]
    assert problem['retriable'] is False


# ---------------------------------------------------------------- 5. upload from a line (V14)

def test_an_upload_from_a_line_answers_with_its_case(office):
    _, client = office
    r = client.post('/api/intake/uploads', data={'upload_id': 'l', 'channel': 'paper',
                                                  'requirement_id': 'demo-dana-2025-provident'},
                    files={'file': ('p.pdf', he_bytes('provident-dana-2025.pdf'), 'application/pdf')})
    assert r.status_code == 200 and r.json()['case_id'] == 'demo-dana-2025'
    process(client)
    assert detail(client, r.json()['receipt_id'])['requirement_id'] == 'demo-dana-2025-provident'


# ---------------------------------------------------------------- 6. storage full (V17)

def test_uploads_refuse_when_storage_is_full(tmp_path):
    app = make_app(tmp_path, min_free_mb=10 ** 12)
    client = staff_client(app)
    r = client.post('/api/intake/uploads', data={'upload_id': 's', 'channel': 'paper'},
                    files={'file': ('p.pdf', he_bytes('provident-dana-2025.pdf'), 'application/pdf')})
    assert r.status_code == 507 and r.json()['detail']['code'] == 'storage_full'
    assert r.json()['detail']['message']
    with app.state.factory() as db:
        assert db.query(Document).count() == 0


# ---------------------------------------------------------------- 7. Hebrew without gender traps (V18)

def test_not_on_list_sentence_and_neutral_sectors(office):
    _, client = office
    doc_id = upload(client, 'receipt-noam-2025.pdf')
    process(client)
    reasons = detail(client, doc_id)['suggestion']['reasons']
    assert any(r.startswith('ברשימת החומרים של התיק אין ') for r in reasons)
    assert not any('אינו ברשימת' in r for r in reasons)
    clients = {c['id']: c for c in client.get('/api/clients').json()['items']}
    assert clients['demo-dana']['sector_label'] == 'מתן שירותים'
    assert clients['demo-noam']['sector_label'] == 'חנות'
    assert clients['demo-dana']['occupation'] == 'מתן שירותים'


# ---------------------------------------------------------------- after the UI's final walk

def test_a_lines_document_id_is_hidden_unless_the_client_may_open_it(office):
    app, client = office
    doc_id = upload(client, 'provident-dana-2025.pdf')
    process(client)
    assert detail(client, doc_id)['requirement_id'] == 'demo-dana-2025-provident'
    dana = portal_client(app, '050-0000003')
    line = next(r for r in dana.get('/api/cases/demo-dana-2025').json()['requirements']
                if r['id'] == 'demo-dana-2025-provident')
    assert line['document_id'] is None and line['status'] == 'received'
    assert approve(client, doc_id, 'demo-dana-2025-provident').status_code == 200
    line = next(r for r in dana.get('/api/cases/demo-dana-2025').json()['requirements']
                if r['id'] == 'demo-dana-2025-provident')
    assert line['document_id'] == doc_id


def test_storage_full_is_not_retriable_and_says_who_frees_space(tmp_path):
    app = make_app(tmp_path, min_free_mb=10 ** 12)
    client = staff_client(app)
    r = client.post('/api/intake/uploads', data={'upload_id': 's2', 'channel': 'paper'},
                    files={'file': ('p.pdf', he_bytes('provident-dana-2025.pdf'), 'application/pdf')})
    detail_ = r.json()['detail']
    assert r.status_code == 507 and detail_['retriable'] is False
    assert 'לפנות מקום' in detail_['message']
    e = client.post('/api/intake/email-file', data={'upload_id': 'e2'},
                    files={'file': ('m.eml', b'From: a@example.invalid\r\nMessage-ID: <s@x.invalid>\r\n'
                                    b'Content-Type: application/pdf; name="a.pdf"\r\n'
                                    b'Content-Disposition: attachment; filename="a.pdf"\r\n'
                                    b'Content-Transfer-Encoding: base64\r\n\r\n'
                                    + __import__('base64').encodebytes(he_bytes('provident-dana-2025.pdf')),
                                    'message/rfc822')})
    assert e.status_code == 507 and e.json()['detail']['retriable'] is False
    assert 'לפנות מקום' in e.json()['detail']['message']
