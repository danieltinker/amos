"""Email ingestion (spec §8.1) and the `.eml` upload endpoint (spec §7 Intake)."""
from email import policy
from email.message import EmailMessage
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import ROOT, Settings
from app.connectors import email as mail
from app.db import Contact, Document, Intake
from app.main import create_app
from app.pipeline import process_job

SAMPLES = ROOT / 'fixtures' / 'email'
FIXTURES = ROOT / 'fixtures'
PDF = (FIXTURES / '106.pdf').read_bytes()


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        staff(client)
        yield app, client


def staff(client, n=1):
    client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login', params={'employee': n}).json()['csrf']


def sample(name):
    return (SAMPLES / name).read_bytes()


def build(*attachments, sender='Tester <tester@example.invalid>', message_id=None, subject='Test'):
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = sender
    msg['To'] = 'intake@example.invalid'
    msg['Subject'] = subject
    if message_id is not False:
        msg['Message-ID'] = f'<{message_id or uuid.uuid4().hex}@example.invalid>'
    msg.set_content('see attached')
    for filename, data in attachments:
        msg.add_attachment(data, maintype='application', subtype='octet-stream', filename=filename)
    return msg.as_bytes()


def take(app, raw, entry='manual', mailbox='manual', actor='test-employee-1'):
    with app.state.factory() as db:
        result = mail.ingest_email(db, app.state.settings, raw, entry=entry, actor=actor, mailbox=mailbox)
        return {'message': result['message'], 'skipped': result['skipped'], 'duplicate': result['duplicate'],
                'documents': [(item['document'].id, item['duplicate']) for item in result['documents']]}


def intakes(app):
    with app.state.factory() as db:
        return {row.key: (row.status, row.document_id, row.error) for row in db.scalars(select(Intake))}


def document(app, doc_id):
    with app.state.factory() as db:
        return db.get(Document, doc_id)


def document_count(app):
    with app.state.factory() as db:
        return db.scalar(select(func.count()).select_from(Document))


def problems(client):
    return client.get('/api/inbox').json()['problems']


def upload(client, raw, filename='message.eml', upload_id=None):
    return client.post('/api/intake/email-file', data={'upload_id': upload_id or uuid.uuid4().hex},
                       files={'file': (filename, raw, 'message/rfc822')})


# ---------------------------------------------------------------- storing a message

def test_manual_eml_stores_its_pdf_with_email_metadata(env):
    app, _ = env
    result = take(app, sample('single-pdf.eml'))
    assert result['message'] == {'from': 'demo-maya@example.invalid', 'from_name': 'Maya Levi',
                                 'subject': 'Form 106 for 2025', 'date': '2026-11-29T09:00:00+02:00'}
    assert result['skipped'] == [] and result['duplicate'] is False
    [(doc_id, duplicate)] = result['documents']
    assert duplicate is False
    d = document(app, doc_id)
    assert (d.channel, d.source, d.entry) == ('email', 'office', 'manual')
    assert d.sender == 'demo-maya@example.invalid'
    assert d.contact_id is None   # a client's own address is a hint, not an authorised contact
    assert d.case_id is None and d.status == 'queued'
    assert d.meta == {'subject': 'Form 106 for 2025', 'from_name': 'Maya Levi',
                      'message_id': 'single-pdf@example.invalid', 'date': '2026-11-29T09:00:00+02:00',
                      'body_preview': 'Hello,\nAttached is my form 106.\nThanks'}
    rows = intakes(app)
    key = 'email:manual:single-pdf@example.invalid'
    assert rows[key][0] == 'stored' and rows[key][1] == doc_id
    assert rows[key + '#1'][:2] == ('stored', doc_id)
    assert len(rows) == 2


def test_connector_entry_uses_source_email(env):
    app, _ = env
    result = take(app, sample('single-pdf.eml'), entry='connector', mailbox='box@imap.example.invalid/INBOX')
    d = document(app, result['documents'][0][0])
    assert (d.channel, d.source, d.entry) == ('email', 'email', 'connector')
    assert 'email:box@imap.example.invalid/INBOX:single-pdf@example.invalid' in intakes(app)


def test_every_sample_message(env):
    app, _ = env
    stored = {}
    for path in sorted(SAMPLES.glob('*.eml')):
        result = take(app, path.read_bytes())
        stored[path.name] = (len(result['documents']), [s['reason'] for s in result['skipped']])
    assert stored == {
        'forwarded.eml': (1, []),
        'hebrew-names.eml': (1, []),
        'no-attachments.eml': (0, []),
        'photo-and-logo.eml': (1, ['inline_image']),
        'several-with-unsupported.eml': (2, ['word_document']),
        'single-pdf.eml': (1, []),
    }
    with app.state.factory() as db:
        names = sorted(db.scalars(select(Document.filename)))
    assert names == ['106-employer-b.pdf', '106.pdf', 'IMG_0001.jpg', 'provident.pdf', 'receipt.pdf',
                     'חשבונית מס 2025.pdf']


def test_same_message_twice_is_idempotent(env):
    app, _ = env
    raw = sample('several-with-unsupported.eml')
    first = take(app, raw)
    before = intakes(app)
    again = take(app, raw)
    assert again['duplicate'] is True
    assert again['documents'] == [(doc_id, True) for doc_id, _ in first['documents']]
    assert again['skipped'] == first['skipped']
    assert intakes(app) == before
    assert document_count(app) == 2


def test_message_without_message_id_is_idempotent_by_hash(env):
    app, _ = env
    raw = build(('a.pdf', PDF), message_id=False)
    take(app, raw)
    assert take(app, raw)['duplicate'] is True
    assert document_count(app) == 1
    assert any(key.startswith('email:manual:sha256:') for key in intakes(app))


def test_same_attachment_in_two_different_messages_is_one_document(env):
    app, _ = env
    first = take(app, build(('first.pdf', PDF)))
    second = take(app, build(('second-copy.pdf', PDF)))
    assert second['duplicate'] is False
    assert second['documents'] == [(first['documents'][0][0], True)]
    assert document_count(app) == 1
    statuses = sorted(status for status, _, _ in intakes(app).values())
    assert statuses == ['duplicate', 'duplicate', 'stored', 'stored']


def test_same_attachment_twice_in_one_message(env):
    app, _ = env
    result = take(app, build(('a.pdf', PDF), ('b.pdf', PDF)))
    assert [dup for _, dup in result['documents']] == [False, True]
    assert document_count(app) == 1


# ---------------------------------------------------------------- partial failure

def test_a_corrupt_attachment_does_not_stop_the_others(env):
    app, client = env
    corrupt = b'%PDF-1.4\nthis is not really a pdf\n'
    result = take(app, build(('broken.pdf', corrupt), ('good.pdf', PDF), ('notes.zip', b'PK\x03\x04junk')))
    assert len(result['documents']) == 1
    assert [(s['filename'], s['reason']) for s in result['skipped']] == [
        ('notes.zip', 'archive'), ('broken.pdf', 'invalid_file')]
    listed = problems(client)
    assert sorted(p['reason'] for p in listed) == ['failed', 'non_document']
    assert all(p['channel'] == 'email' for p in listed)
    details = ' '.join(p['detail'] for p in listed)
    assert 'broken.pdf' in details and 'notes.zip' in details


def test_an_unexpected_storage_error_is_contained(env, monkeypatch):
    app, client = env
    real = mail.ingest
    calls = []

    def flaky(db, settings, **kwargs):
        calls.append(kwargs['filename'])
        if kwargs['filename'] == 'first.pdf':
            raise OSError('disk trouble')
        return real(db, settings, **kwargs)

    monkeypatch.setattr(mail, 'ingest', flaky)
    second = (FIXTURES / 'provident.pdf').read_bytes()
    result = take(app, build(('first.pdf', PDF), ('second.pdf', second)))
    assert calls == ['first.pdf', 'second.pdf']
    assert len(result['documents']) == 1
    assert result['skipped'][0]['reason'] == 'store_failed'
    assert [p['reason'] for p in problems(client)] == ['failed']


class Crash(BaseException):
    """Stands in for the process dying (not an ordinary exception the code would catch)."""


def test_a_crash_half_way_is_completed_without_duplicates(env, monkeypatch):
    app, _ = env
    real = mail.ingest
    raw = sample('several-with-unsupported.eml')

    def dies_on_second(db, settings, **kwargs):
        if kwargs['filename'] == 'receipt.pdf':
            raise Crash()
        return real(db, settings, **kwargs)

    monkeypatch.setattr(mail, 'ingest', dies_on_second)
    with pytest.raises(Crash):
        take(app, raw)
    assert document_count(app) == 1
    assert 'email:manual:several@example.invalid' not in intakes(app)
    monkeypatch.setattr(mail, 'ingest', real)
    result = take(app, raw)
    assert result['duplicate'] is False
    assert [dup for _, dup in result['documents']] == [True, False]
    assert document_count(app) == 2
    assert take(app, raw)['duplicate'] is True


# ---------------------------------------------------------------- nothing usable

def test_message_without_attachments_is_a_visible_non_document(env):
    app, client = env
    result = take(app, sample('no-attachments.eml'))
    assert result['documents'] == [] and result['skipped'] == []
    [problem] = problems(client)
    assert problem['reason'] == 'non_document' and problem['channel'] == 'email'
    assert problem['detail'] == mail.MSG_NO_ATTACHMENTS
    assert problem['sender_label'] == 'דנה רז · דוגמה'   # the client whose address it is (a hint)


def test_message_with_only_unsupported_files_is_one_problem(env):
    app, client = env
    result = take(app, build(('scan.heic', b'\x00\x00\x00\x18ftypheic' + b'\x00' * 40),
                             ('notes.docx', b'PK\x03\x04junk')))
    assert result['documents'] == []
    [problem] = problems(client)
    assert problem['reason'] == 'non_document'
    assert 'scan.heic' in problem['detail'] and 'HEIC' in problem['detail']
    assert 'notes.docx' in problem['detail']
    statuses = sorted(status for status, _, _ in intakes(app).values())
    assert statuses == ['ignored', 'ignored', 'non_document']


def test_signature_logo_is_not_a_problem(env):
    app, client = env
    take(app, sample('photo-and-logo.eml'))
    assert problems(client) == []
    assert 'ignored' in [status for status, _, _ in intakes(app).values()]


def test_unsupported_attachment_beside_a_document_is_its_own_problem(env):
    app, client = env
    take(app, sample('several-with-unsupported.eml'))
    [problem] = problems(client)
    assert problem['reason'] == 'non_document'
    assert problem['detail'].startswith('notes.docx: קובץ Word')


def test_oversize_message_is_rejected_before_parsing(env):
    app, _ = env
    app.state.settings.email_max_bytes = 1000
    with pytest.raises(mail.EmailRejected) as caught:
        take(app, build(('a.pdf', PDF)))
    assert caught.value.code == 'too_large'


# ---------------------------------------------------------------- who sent it

def add_contact(client, client_id='demo-maya', email='maya.private@example.invalid'):
    r = client.post(f'/api/clients/{client_id}/contacts', json={'name': 'מאיה', 'email': email,
                                                                 'can_view_documents': False})
    assert r.status_code == 200, r.text
    return r.json()['id']


def test_authorised_contact_is_resolved_from_the_from_address(env):
    app, client = env
    contact_id = add_contact(client)
    result = take(app, build(('a.pdf', PDF), sender='Maya <Maya.Private@Example.Invalid>'))
    d = document(app, result['documents'][0][0])
    assert d.contact_id == contact_id and d.sender == 'maya.private@example.invalid'


def test_inactive_contact_is_not_authorised(env):
    app, client = env
    contact_id = add_contact(client)
    with app.state.factory() as db:
        db.get(Contact, contact_id).active = False
        db.commit()
    result = take(app, build(('a.pdf', PDF), sender='maya.private@example.invalid'))
    assert document(app, result['documents'][0][0]).contact_id is None


def test_unknown_sender_is_kept_as_a_hint_only(env):
    app, _ = env
    result = take(app, build(('a.pdf', PDF), sender='Stranger <stranger@example.invalid>'))
    d = document(app, result['documents'][0][0])
    assert d.contact_id is None and d.sender == 'stranger@example.invalid'


def test_missing_or_broken_from_leaves_the_sender_empty(env):
    app, _ = env
    result = take(app, build(('a.pdf', PDF), sender='not an address'))
    assert document(app, result['documents'][0][0]).sender == ''


def process_all(app):
    while process_job(app.state.factory, app.state.settings, app.state.extractor):
        pass


def test_connector_mail_from_a_client_address_is_only_a_suggestion(env):
    """The From header can be forged: a connector message from a non-contact never files itself."""
    app, _ = env
    result = take(app, sample('single-pdf.eml'), entry='connector', mailbox='box')
    process_all(app)
    d = document(app, result['documents'][0][0])
    assert d.status == 'needs_matching' and d.case_id is None
    assert d.suggestion['client_id'] == 'demo-maya'


def test_manual_eml_is_filed_like_any_office_upload(env):
    app, _ = env
    result = take(app, sample('single-pdf.eml'))
    process_all(app)
    d = document(app, result['documents'][0][0])
    assert d.status == 'review' and d.case_id == 'demo-maya-2025' and d.assigned_by == 'auto'


def test_forged_contact_address_still_needs_the_document_identity(env):
    """An authorised contact only narrows the cases; another client's form is not filed to them."""
    app, client = env
    add_contact(client, 'demo-noam', 'noam.private@example.invalid')
    result = take(app, build(('maya.pdf', PDF), sender='noam.private@example.invalid'), entry='connector',
                  mailbox='box')
    process_all(app)
    d = document(app, result['documents'][0][0])
    assert d.case_id is None or not d.case_id.startswith('demo-noam')
    assert d.status != 'review'


# ---------------------------------------------------------------- the endpoint

def test_endpoint_stores_a_saved_message(env):
    app, client = env
    r = upload(client, sample('several-with-unsupported.eml'))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['message']['subject'] == 'Documents for the annual report'
    assert [item['document']['filename'] for item in body['documents']] == ['provident.pdf', 'receipt.pdf']
    assert all(item['duplicate'] is False for item in body['documents'])
    assert body['documents'][0]['document']['channel'] == 'email'
    assert body['documents'][0]['document']['entry'] == 'manual'
    assert body['skipped'] == [{'filename': 'notes.docx', 'reason': 'word_document',
                                'detail': mail.REASONS['word_document']}]
    assert body['duplicate'] is False
    again = upload(client, sample('several-with-unsupported.eml')).json()
    assert again['duplicate'] is True and all(item['duplicate'] for item in again['documents'])


def test_endpoint_explains_outlook_msg_files(env):
    _, client = env
    r = upload(client, b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 200, 'message.msg')
    assert r.status_code == 422
    detail = r.json()['detail']
    assert detail['code'] == 'outlook_msg'
    assert '.eml' in detail['message'] and 'הוספת מסמכים' in detail['message']


def test_endpoint_refuses_a_file_that_is_not_an_email(env):
    _, client = env
    r = upload(client, PDF, 'form.pdf')
    assert r.status_code == 422 and r.json()['detail']['code'] == 'not_email'
    assert 'הוספת מסמכים' in r.json()['detail']['message']


def test_endpoint_size_cap(env):
    app, client = env
    app.state.settings.email_max_bytes = 2000
    r = upload(client, build(('a.pdf', PDF)))
    assert r.status_code == 413 and r.json()['detail']['code'] == 'too_large'


def test_endpoint_needs_csrf(env):
    _, client = env
    del client.headers['X-CSRF-Token']
    assert upload(client, sample('single-pdf.eml')).status_code == 403


def test_endpoint_needs_a_session(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        assert upload(client, sample('single-pdf.eml')).status_code == 401


def test_endpoint_is_staff_only(env):
    _, client = env
    client.cookies.clear()
    challenge = client.post('/api/auth/request-code', json={'phone': '0500000001'}).json()
    r = client.post('/api/auth/verify', json={'challenge_id': challenge['challenge_id'],
                                              'code': challenge['test_outbox_code']})
    client.headers['X-CSRF-Token'] = r.json()['csrf']
    r = upload(client, sample('single-pdf.eml'))
    assert r.status_code == 403 and r.json()['detail']['code'] == 'staff_only'


def test_endpoint_validates_upload_id(env):
    _, client = env
    assert upload(client, sample('single-pdf.eml'), upload_id='x' * 101).status_code == 422


def test_body_preview_is_staff_only(env):
    app, client = env
    result = take(app, sample('single-pdf.eml'))
    process_all(app)
    doc_id = result['documents'][0][0]
    staff_view = client.get(f'/api/documents/{doc_id}').json()
    assert staff_view['meta']['body_preview'].startswith('Hello')
    case = client.get('/api/cases/demo-maya-2025').json()
    portal_doc = [d for d in case['documents'] if d['id'] == doc_id]
    assert portal_doc and 'meta' not in portal_doc[0]
