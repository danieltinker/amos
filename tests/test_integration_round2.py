"""Fix round 2: the verifier's findings V1–V19, each reproduced first and then fixed.

Real analysis engine over fixtures/he/, synthetic data only, no network.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import Document, Intake, Requirement
from e2e_support import (DANA, MAYA, MAYA_EMPLOYER, NOAM, add_requirement, assign, detail, he_bytes, make_app,
                         mime_of, process, staff_client, upload)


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
    body = {'version': doc['version'], 'requirement_id': requirement_id, 'decision': 'approve',
            'confirm_complete': True} | extra
    return client.post(f'/api/documents/{doc_id}/review', json=body)


# ---------------------------------------------------------------- V1: another person's document

def test_v1_portal_upload_naming_another_client_tells_staff_the_truth(office):
    app, client = office
    noam = portal_client(app, '050-0000002')
    doc_id = portal_upload(noam, 'demo-noam-2025', '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    s = doc['suggestion']
    assert doc['status'] == 'needs_matching'
    assert s['action'] == 'choose_client' and s['confidence'] == 'low'
    assert s['client']['id'] == 'demo-maya'                         # the client the document names, first
    # Fix round 4 (V11): candidates are only clients the document names; Noam is a sender hint.
    assert [c['id'] for c in s['candidates']] == ['demo-maya']
    assert any(h['client']['id'] == 'demo-noam' and h['reason'] == 'sender' for h in s['hints'])
    assert any('ת״ז של לקוח אחר' in reason and MAYA in reason for reason in s['reasons'])
    warning = doc['identity_warning']
    assert warning and warning['identifiers'] == [{'value': MAYA, 'client': {'id': 'demo-maya', 'name': 'מאיה לוי · דוגמה'}}]
    assert doc['sender_label'] == 'נועם כהן · דוגמה'
    # The client sees nothing about Maya.
    body = noam.get('/api/cases/demo-noam-2025').text
    assert MAYA not in body and 'מאיה' not in body


def test_v1_assign_and_approve_against_the_document_identity_need_an_override(office):
    app, client = office
    noam = portal_client(app, '050-0000002')
    doc_id = portal_upload(noam, 'demo-noam-2025', '867-maya-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    body = {'version': doc['version'], 'client_id': 'demo-noam', 'year': 2025, 'kind': '867'}
    refused = client.post(f'/api/documents/{doc_id}/assign', json=body)
    assert refused.status_code == 409
    detail_ = refused.json()['detail']
    assert detail_['code'] == 'identity_mismatch' and detail_['identifiers'] == [MAYA] and detail_['message']
    forced = client.post(f'/api/documents/{doc_id}/assign', json=body | {'override_reason': 'הלקוח אישר בטלפון'})
    assert forced.status_code == 200, forced.text
    filed = detail(client, doc_id)
    assert filed['identity_warning']['identifiers'][0]['value'] == MAYA
    assert approve(client, doc_id, 'demo-noam-2025-867').json()['detail']['code'] == 'identity_mismatch'
    ok = approve(client, doc_id, 'demo-noam-2025-867', override_reason='נבדק מול הלקוח')
    assert ok.status_code == 200, ok.text
    actions = {h['action']: h['details'] for h in detail(client, doc_id)['history']}
    assert actions['identity_override']['identifiers'] == [MAYA]


def test_v1_documents_without_readable_ids_are_not_blocked(office):
    _, client = office
    doc_id = upload(client, 'irrelevant-flyer.pdf')
    process(client)
    r = assign(client, detail(client, doc_id), client_id='demo-noam', year=2025, kind='other', owner_identifier=NOAM)
    assert r.status_code == 200, r.text
    assert detail(client, doc_id)['identity_warning'] is None


def test_v1_no_warning_when_the_document_names_the_owner(office):
    _, client = office
    doc_id = upload(client, 'provident-dana-2025.pdf')
    process(client)
    assert detail(client, doc_id)['identity_warning'] is None


# ---------------------------------------------------------------- V3: a taken line

def test_v3_taken_line_is_reported_not_offered_as_assign(office):
    _, client = office
    first = upload(client, 'provident-dana-2025.pdf')
    process(client)
    assert detail(client, first)['status'] == 'review'
    second = upload(client, 'provident-dana-2025-scan.pdf')
    process(client)
    s = detail(client, second)['suggestion']
    assert s['action'] == 'slot_taken' and s['requirement_id'] == 'demo-dana-2025-provident'
    assert s['existing']['document_id'] == first and s['existing']['status'] == 'review'
    assert set(s['existing']) == {'document_id', 'filename', 'status', 'created_at'}
    return client, first, second


def test_v3_replace_supersedes_an_unapproved_document(office):
    client, first, second = test_v3_taken_line_is_reported_not_offered_as_assign(office)
    doc = detail(client, second)
    r = assign(client, doc, replace=True)
    assert r.status_code == 200, r.text
    assert r.json()['replaced'] == {'document_id': first, 'status': 'superseded'}
    assert detail(client, first)['status'] == 'superseded'
    assert detail(client, second)['requirement_id'] == 'demo-dana-2025-provident'


def test_v3_replace_of_an_approved_document_waits_for_approval(office):
    client, first, second = test_v3_taken_line_is_reported_not_offered_as_assign(office)
    assert approve(client, first, 'demo-dana-2025-provident').status_code == 200
    r = assign(client, detail(client, second), replace=True)
    assert r.status_code == 200, r.text
    assert r.json()['replaced'] == {'document_id': first, 'status': 'approved'}
    assert detail(client, first)['status'] == 'approved'
    assert detail(client, second)['status'] == 'review'
    assert approve(client, second, 'demo-dana-2025-provident').status_code == 200
    assert detail(client, first)['status'] == 'superseded'


def test_v3_new_line_keeps_both(office):
    client, first, second = test_v3_taken_line_is_reported_not_offered_as_assign(office)
    r = assign(client, detail(client, second), new_line=True, requirement_id=None)
    assert r.status_code == 200, r.text
    assert r.json()['created']['requirement'] is True
    assert detail(client, first)['status'] == 'review'


def test_v3_plain_assign_on_a_taken_line_still_says_slot_taken(office):
    client, _, second = test_v3_taken_line_is_reported_not_offered_as_assign(office)
    r = assign(client, detail(client, second))
    assert r.status_code == 409 and r.json()['detail']['code'] == 'slot_taken'


# ---------------------------------------------------------------- V4: reopen an approval

def test_v4_reopen_an_approved_document(office):
    app, client = office
    doc_id = upload(client, 'provident-dana-2025.pdf')
    process(client)
    assert approve(client, doc_id, 'demo-dana-2025-provident').status_code == 200
    packet = client.post('/api/cases/demo-dana-2025/packets')
    doc = detail(client, doc_id)
    r = client.post(f'/api/documents/{doc_id}/reopen', json={'version': doc['version'], 'reason': 'אושר בטעות'})
    assert r.status_code == 200, r.text
    assert r.json()['status'] == 'review'
    with app.state.factory() as db:
        assert db.get(Requirement, 'demo-dana-2025-provident').status == 'received'
    if packet.status_code == 200:
        assert client.get('/api/packets').json()[0]['status'] in ('stale', 'draft')
    actions = [h['action'] for h in detail(client, doc_id)['history']]
    assert 'document_approve' in actions and actions[-1] == 'document_reopened'
    stale = client.post(f'/api/documents/{doc_id}/reopen', json={'version': doc['version'], 'reason': 'שוב פעם נוספת'})
    assert stale.status_code == 409


def test_v4_reopen_needs_a_reason_and_an_approved_document(office):
    _, client = office
    doc_id = upload(client, 'provident-dana-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    assert client.post(f'/api/documents/{doc_id}/reopen', json={'version': doc['version'], 'reason': ''}).status_code == 422
    r = client.post(f'/api/documents/{doc_id}/reopen', json={'version': doc['version'], 'reason': 'סיבה כלשהי'})
    assert r.status_code == 409 and r.json()['detail']['code'] == 'not_approved'


# ---------------------------------------------------------------- V5: duplicates across the office

def test_v5_same_bytes_already_filed_are_a_duplicate_for_staff(office):
    _, client = office
    first = upload(client, 'provident-dana-2025.pdf')
    process(client)
    again = client.post('/api/intake/uploads', data={'upload_id': 'again', 'channel': 'email'},
                        files={'file': ('copy.pdf', he_bytes('provident-dana-2025.pdf'), 'application/pdf')})
    assert again.status_code == 200
    body = again.json()
    assert body['duplicate'] is True and body['receipt_id'] == first
    assert body['duplicate_of'] == {'document_id': first, 'status': 'review',
                                    'client': {'id': 'demo-dana', 'name': 'דנה רז · דוגמה'}, 'year': 2025}


def test_v5_portal_keeps_the_case_scoped_rule(office):
    app, client = office
    upload(client, '867-maya-2025.pdf')
    process(client)
    noam = portal_client(app, '050-0000002')
    r = noam.post('/api/cases/demo-noam-2025/uploads', data={'upload_id': 'p'},
                  files={'file': ('a.pdf', he_bytes('867-maya-2025.pdf'), 'application/pdf')})
    assert r.status_code == 200 and r.json()['duplicate'] is False
    assert 'duplicate_of' not in r.json()


# ---------------------------------------------------------------- V6: reasons kept after filing

def test_v6_reasons_are_kept_after_automatic_filing(office):
    _, client = office
    doc_id = upload(client, 'provident-dana-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review'
    assert any(DANA in r for r in doc['filed_reasons']) and any('2025' in r for r in doc['filed_reasons'])
    item = client.get('/api/inbox', params={'tab': 'review'}).json()['items'][0]
    assert item['filed_reasons'] == doc['filed_reasons']


def test_v6_reasons_name_the_person_who_filed(office):
    _, client = office
    doc_id = upload(client, '106-noam-2025-visual.pdf')
    process(client)
    assert detail(client, doc_id)['filed_reasons'] == []
    assign(client, detail(client, doc_id))
    assert detail(client, doc_id)['filed_reasons'] == ['שויך לתיק על ידי עובדת בדיקה 1']


# ---------------------------------------------------------------- V9: model-only kind

def test_v9_a_kind_only_the_model_supplied_never_files(tmp_path, monkeypatch):
    from app.contracts import Proposal
    from app import analysis

    class Model:
        def extract(self, sha256, data, mime):
            return Proposal(kind='provident', year=2025, owner_identifier=DANA, pages_covered=[1], complete=True,
                            provider='claude')

    app = make_app(tmp_path, external_extractor='claude', anthropic_api_key='k', claude_model='m',
                   provider_privacy_approved='yes', external_channels=frozenset({'paper'}),
                   external_allow_unclassified=True)
    real = analysis.analyze

    def unclassified(data, mime, filename='', settings=None):
        result = real(data, mime, filename, settings)
        result.kind = None
        return result

    app.state.runtime.analyzer = unclassified
    app.state.runtime.external = Model()
    client = staff_client(app)
    doc_id = upload(client, 'provident-dana-2025.pdf')
    process(client)
    doc = detail(client, doc_id)
    assert doc['proposal']['kind'] == 'provident' and doc['status'] == 'needs_matching'
    assert doc['explanation_code'] == 'model_kind'


# ---------------------------------------------------------------- V12: candidates

def test_v12_several_clients_are_named(office):
    _, client = office
    doc_id = upload(client, '867-joint-maya-noam-2025.pdf')
    process(client)
    s = detail(client, doc_id)['suggestion']
    assert sorted(c['id'] for c in s['candidates']) == ['demo-maya', 'demo-noam']
    assert set(s['candidates'][0]) == {'id', 'name', 'identifier'}


# ---------------------------------------------------------------- V10: problems in plain words

def eml_without_attachment():
    from email.message import EmailMessage
    from email import policy
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = 'someone@example.invalid'
    msg['Subject'] = 'שלום'
    msg['Message-ID'] = f'<{uuid.uuid4().hex}@example.invalid>'
    msg.set_content('אין קובץ')
    return msg.as_bytes()


def test_v10_problems_have_a_code_a_sentence_and_can_be_acknowledged(office):
    _, client = office
    r = client.post('/api/intake/email-file', data={'upload_id': 'e'},
                    files={'file': ('m.eml', eml_without_attachment(), 'message/rfc822')})
    assert r.status_code == 200
    problem = client.get('/api/inbox').json()['problems'][0]
    assert problem['reason'] == 'email_no_attachments' and problem['status'] == 'non_document'
    assert 'בלי קובץ מצורף' in problem['reason_text']
    ack = client.post(f"/api/intake/{problem['id']}/acknowledge")
    assert ack.status_code == 200 and ack.json()['acknowledged_at'] > 0
    inbox = client.get('/api/inbox').json()
    assert inbox['problems'] == [] and inbox['counts']['problems'] == 0
    assert client.post('/api/intake/nope/acknowledge').status_code == 404


# ---------------------------------------------------------------- V11: true sentences, portal list

@pytest.mark.parametrize('name, code', [
    ('106-unknown-person-2025.pdf', 'owner_unknown'),
    ('867-joint-maya-noam-2025.pdf', 'several_candidates'),
    ('106-noam-2025-visual.pdf', 'not_on_list'),
    ('106-maya-2025-reversed-layer.pdf', 'pages_missing'),
    ('vehicle-license-dana.pdf', 'year_unknown'),
    ('irrelevant-flyer.pdf', 'unrecognised'),
])
def test_v11_explanation_codes_say_what_is_true(office, name, code):
    _, client = office
    doc_id = upload(client, name)
    process(client)
    doc = detail(client, doc_id)
    assert doc['explanation_code'] == code, (doc['explanation'], doc['suggestion'])
    from app.explanations import TEXT
    assert doc['explanation'] == TEXT[code]


def test_v11_one_weak_hint_is_not_called_several(office):
    _, client = office
    doc_id = upload(client, 'email-signature.png', client_id='demo-noam')
    process(client)
    doc = detail(client, doc_id)
    assert doc['explanation_code'] in ('weak_hint', 'unrecognised')
    assert doc['explanation_code'] != 'several_candidates'


def test_v11_extra_pages_are_not_called_missing(office, monkeypatch):
    from app import analysis
    real = analysis.analyze

    def fewer_declared(data, mime, filename='', settings=None):
        result = real(data, mime, filename, settings)
        result.declared_pages = 1
        return result

    app, client = office
    app.state.runtime.analyzer = fewer_declared
    add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    doc_id = upload(client, '106-maya-2025.pdf')
    process(client)
    assert detail(client, doc_id)['explanation_code'] == 'pages_extra'


def test_v11_a_contact_without_view_rights_sees_only_its_own_uploads(office):
    app, client = office
    with app.state.factory() as db:
        from app.db import Grant
        for grant in db.query(Grant).filter(Grant.contact_id == 'demo-maya-contact'):
            grant.can_view_documents = False
        db.commit()
    # Fix round 4 (principle C): office documents reach the portal only once filed and approved.
    office_doc = upload(client, '106-maya-2025-employer-a.pdf')
    process(client)
    assert approve(client, office_doc, 'demo-maya-2025-106').status_code == 200
    maya = portal_client(app, '050-0000001')
    own = portal_upload(maya, 'demo-maya-2025', '867-maya-2025.pdf')
    listed = [d['id'] for d in maya.get('/api/cases/demo-maya-2025').json()['documents']]
    assert listed == [own] and office_doc not in listed
    with app.state.factory() as db:
        from app.db import Grant
        for grant in db.query(Grant).filter(Grant.contact_id == 'demo-maya-contact'):
            grant.can_view_documents = True
        db.commit()
    listed = {d['id'] for d in maya.get('/api/cases/demo-maya-2025').json()['documents']}
    assert {own, office_doc} <= listed


# ---------------------------------------------------------------- V13: upload errors name the cause

def _png(width, height):
    from io import BytesIO
    from PIL import Image
    out = BytesIO()
    Image.new('1', (width, height)).save(out, 'PNG')
    return out.getvalue()


def _gif():
    from io import BytesIO
    from PIL import Image
    out = BytesIO()
    Image.new('RGB', (20, 20)).save(out, 'GIF')
    return out.getvalue()


@pytest.mark.parametrize('data, code, words', [
    (b'PK\x03\x04 word', 'unsupported_type', 'Word'),
    (None, 'unsupported_type', 'GIF'),
    (b'', 'empty', 'ריק'),
    (b'%PDF-1.4 broken', 'corrupt_pdf', 'פגום'),
    ('pixels', 'too_many_pixels', 'פיקסלים'),
    (b'\x00\x00\x00\x18ftypheic' + b'\x00' * 40, 'unsupported_type', 'HEIC'),
])
def test_v13_upload_errors_name_the_real_cause(office, data, code, words):
    _, client = office
    if data is None:
        data = _gif()
    if data == 'pixels':
        data = _png(6000, 6000)
    r = client.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper'},
                    files={'file': ('x.jpg', data, 'image/jpeg')})
    assert r.status_code == 422, r.text
    detail_ = r.json()['detail']
    assert detail_['code'] == code and words in detail_['message'] and detail_['retriable'] is False


def test_v13_encrypted_and_long_pdfs(office):
    from io import BytesIO
    from pypdf import PdfWriter
    _, client = office
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.encrypt('x')
    out = BytesIO()
    writer.write(out)
    long_writer = PdfWriter()
    for _ in range(60):
        long_writer.add_blank_page(100, 100)
    long_out = BytesIO()
    long_writer.write(long_out)
    for data, code in [(out.getvalue(), 'encrypted_pdf'), (long_out.getvalue(), 'too_many_pages')]:
        r = client.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper'},
                        files={'file': ('x.pdf', data, 'application/pdf')})
        assert r.status_code == 422 and r.json()['detail']['code'] == code


def test_v13_size_errors_are_json_with_a_code(tmp_path):
    app = make_app(tmp_path, max_bytes=1024, email_max_bytes=1024)
    client = staff_client(app)
    r = client.post('/api/intake/uploads', data={'upload_id': 'big', 'channel': 'paper'},
                    files={'file': ('x.pdf', b'%PDF-' + b'x' * 5000, 'application/pdf')})
    assert r.status_code == 413 and r.json()['detail']['code'] == 'too_large'
    huge = client.post('/api/intake/uploads', content=b'x' * (3 * 1024 * 1024),
                       headers={'content-type': 'multipart/form-data; boundary=b'})
    assert huge.status_code == 413
    assert huge.json()['detail'] == {'code': 'too_large', 'message': 'הקובץ או הבקשה גדולים מדי', 'retriable': False}


# ---------------------------------------------------------------- V14: the line staff chose

def test_v14_a_chosen_line_is_preferred_after_the_identity_check(office):
    app, client = office
    doc_id = upload(client, '106-maya-2025.pdf', requirement_id='demo-maya-2025-106')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review' and doc['requirement_id'] == 'demo-maya-2025-106'   # issuer differs: chosen
    assert doc['assigned_by'] == 'test-employee-1'


def test_v14_an_identity_conflict_sends_it_to_the_inbox_with_the_warning(office):
    _, client = office
    doc_id = upload(client, '106-maya-2025.pdf', requirement_id='demo-dana-2025-106')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['requirement_id'] is None and doc['case_id'] is None
    assert doc['explanation_code'] == 'identity_conflict'
    assert doc['identity_warning']['identifiers'][0]['value'] == MAYA
    assert doc['suggestion']['client']['id'] == 'demo-maya'


# ---------------------------------------------------------------- V16: one meaning for card counts

def test_v16_cards_count_documents_by_channel_and_open_problems(office):
    app, client = office
    upload(client, 'provident-dana-2025.pdf', 'email')
    upload(client, 'irrelevant-flyer.pdf', 'whatsapp')
    with app.state.factory() as db:
        db.add(Intake(key='wa:x:waiting', source='whatsapp', status='awaiting_media'))
        db.add(Intake(key='wa:x:failed', source='whatsapp', status='failed'))
        db.commit()
    process(client)
    cards = {c['id']: c for c in client.get('/api/connections').json()}
    assert cards['email']['counts'] == {'today': 1, 'week': 1, 'pending': 0, 'failed': 0}
    assert cards['whatsapp']['counts'] == {'today': 1, 'week': 1, 'pending': 2, 'failed': 1}
    assert 'עדיין לא מחובר' in cards['email']['detail'] and 'עדיין לא מחובר' in cards['whatsapp']['detail']
    problem = client.get('/api/inbox').json()['problems'][0]
    client.post(f"/api/intake/{problem['id']}/acknowledge")
    cards = {c['id']: c for c in client.get('/api/connections').json()}
    assert cards['whatsapp']['counts']['failed'] == 0


# ---------------------------------------------------------------- V17 / V19: deployment

def test_v17_ready_reports_free_space_and_fails_below_the_minimum(tmp_path):
    app = make_app(tmp_path, workers=1)
    with TestClient(app) as client:
        import time
        for _ in range(50):
            body = client.get('/api/ready').json()
            if body['checks']['worker']['ok']:
                break
            time.sleep(0.1)
        disk = body['checks']['disk']
        assert disk['ok'] is True and disk['free_mb'] > 0 and disk['min_mb'] == 1024
        app.state.settings.min_free_mb = 10 ** 12
        r = client.get('/api/ready')
        assert r.status_code == 503 and r.json()['checks']['disk']['ok'] is False


def test_v19_one_hsts_value():
    import re
    from app.config import ROOT
    from app import main
    caddy = (ROOT / 'deploy/Caddyfile').read_text()
    values = re.findall(r'Strict-Transport-Security "([^"]+)"', caddy)
    assert values == [main.HSTS]


def test_v17_caddy_offers_a_commented_trial_restriction():
    from app.config import ROOT
    caddy = (ROOT / 'deploy/Caddyfile').read_text()
    assert '# @not_office {' in caddy and '# basic_auth @trial {' in caddy
    assert 'not path /api/whatsapp/webhook' in caddy


def test_v17_nightly_backup_streams_instead_of_copying():
    from app.config import ROOT
    script = (ROOT / 'deploy/backup-staging.sh').read_text()
    assert 'backup.py backup - ' in script and '$compose cp' not in script


@pytest.mark.skipif(__import__('os').getenv('TIK_TEST_POSTGRES') != '1', reason='needs TIK_TEST_POSTGRES=1')
def test_v17_streamed_backup_restores(tmp_path, extra_postgres_database):
    import io
    import os
    from scripts import backup as pgbackup
    from test_backup_postgres import pg_bin, populated
    data, document = populated(tmp_path)
    stream = io.BytesIO()
    manifest = pgbackup.backup(os.environ['DATABASE_URL'], data, tmp_path / '-', pg_bin(), stream=stream,
                               work_dir=tmp_path / 'work')
    assert not list((tmp_path / 'work').iterdir())           # the staged dump is gone
    archive = tmp_path / 'streamed.tar'
    archive.write_bytes(stream.getvalue())
    restored = pgbackup.restore(archive, extra_postgres_database(), tmp_path / 'restored', pg_bin())
    assert restored['objects'] == manifest['objects']


def test_env_example_explains_the_graph_version_has_no_default():
    from app.config import ROOT
    text = (ROOT / '.env.staging.example').read_text(encoding='utf-8')
    block = text[text.index('WHATSAPP_GRAPH_VERSION') - 400:text.index('# WHATSAPP_GRAPH_VERSION=')]
    assert 'NO default' in block and 'not downloaded' in block
    assert '# TIK_MIN_FREE_MB=1024' in text


# ---------------------------------------------------------------- 14: a demo 106 that files in the seeded environment

def test_seeded_demo_files_the_employer_a_106_automatically(office):
    app, client = office
    doc_id = upload(client, '106-maya-2025-employer-a.pdf')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review' and doc['requirement_id'] == 'demo-maya-2025-106'
    assert doc['analysis']['issuer'] == 'EMPLOYER-A סניף ירושלים'       # the requirement's text is in the document
    with app.state.factory() as db:
        assert db.get(Requirement, 'demo-maya-2025-106').status == 'received'


def test_issuer_rule_accepts_the_requirement_issuer_inside_the_document_text():
    from app.filing import issuer_compatible
    assert issuer_compatible('EMPLOYER-A', 'EMPLOYER-A סניף ירושלים', 'שם המעסיק: employer-a סניף ירושלים')
    assert issuer_compatible('אור ים דוגמה בע"מ', 'אור ים דוגמה בע״מ')
    assert not issuer_compatible('EMPLOYER-A', 'אור ים דוגמה בע"מ', 'שם המעסיק: אור ים')
    assert not issuer_compatible('AB', None, 'ab ab ab')                    # too short to search for


def test_a_mixed_line_follows_the_page_direction():
    from app.analysis.bidi import page_direction, visual_line_to_logical
    lines = ['םילשורי ףינס EMPLOYER-A :קיסעמה םש', '000000001 :תוהז רפסמ', 'EMPLOYER-A :קיסעמה םש']
    assert page_direction(lines) is True
    assert visual_line_to_logical(lines[2], True) == 'שם המעסיק: EMPLOYER-A'
