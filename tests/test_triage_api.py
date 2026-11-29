"""Inbox, document detail, preview and the triage actions (spec §7 Intake and review)."""
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app import analysis
from app.analysis.types import IdentifierHit, LocalAnalysis, PageText
from app.config import ROOT, Settings
from app.db import Case, Document, Intake, Job, Requirement
from app.main import create_app
from app.pipeline import ingest

CASE = 'demo-maya-2025'
MAYA = '000000001'
STAFF_ONLY = {'suggestion', 'analysis', 'meta', 'sender', 'assigned_by', 'proposal', 'entry', 'channel'}


def make_pdf(pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    writer.add_metadata({'/Title': uuid.uuid4().hex})
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def analyzer(kind='106', year=2025, ids=(MAYA,), issuer='EMPLOYER-A', declared=1):
    def run(data, mime, filename, settings):
        return LocalAnalysis(engine='fake', engine_version='9.9', pages=[PageText(1, 'synthetic', 'pdf_text')],
                             kind=kind, year=year, identifiers=[IdentifierHit(v, 1, 'person_id', False) for v in ids],
                             issuer=issuer, declared_pages=declared)
    return run


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        staff(client)
        yield app, client


def staff(client, n=1):
    client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login', params={'employee': n}).json()['csrf']


def portal(client, number='0500000001'):
    challenge = client.post('/api/auth/request-code', json={'phone': number}).json()
    r = client.post('/api/auth/verify', json={'challenge_id': challenge['challenge_id'],
                                              'code': challenge['test_outbox_code']})
    client.headers['X-CSRF-Token'] = r.json()['csrf']


def process(app, client, fake=None):
    app.state.runtime.analyzer = fake or analyzer()
    assert client.post('/api/test/process-jobs').status_code == 200


def connector_doc(app, sender='someone@example.invalid'):
    """An email from an unknown sender: always a suggestion, never filed."""
    with app.state.factory() as db:
        d, _ = ingest(db, app.state.settings, data=make_pdf(), filename='mail.pdf', source='email',
                      key='t:' + uuid.uuid4().hex, case_id=None, contact_id=None, actor='t', channel='email',
                      entry='connector', sender=sender, meta={'subject': 'טופס', 'message_id': '<1@x>'})
        return d.id


def detail(client, doc_id):
    r = client.get(f'/api/documents/{doc_id}')
    assert r.status_code == 200, r.text
    return r.json()


def assign(client, doc_id, **body):
    d = detail(client, doc_id)
    payload = {'version': d['version'], 'client_id': 'demo-maya', 'year': 2025, 'kind': '106'} | body
    return client.post(f'/api/documents/{doc_id}/assign', json=payload)


# ---------------------------------------------------------------- manual upload

def test_intake_upload_response_matches_case_upload(env):
    _, c = env
    r = c.post('/api/intake/uploads', data={'upload_id': 'u1', 'channel': 'email', 'sender': 'Maya <A@Example.Invalid>'},
               files={'file': ('a.pdf', make_pdf(), 'application/pdf')})
    body = r.json()
    assert r.status_code == 200 and set(body) == {'receipt_id', 'stored', 'duplicate', 'document', 'message', 'case_id'}
    d = detail(c, body['receipt_id'])
    assert (d['source'], d['entry'], d['channel'], d['sender']) == ('office', 'manual', 'email', 'a@example.invalid')
    assert d['case_id'] is None


def test_intake_upload_scopes_to_an_open_case(env):
    _, c = env
    r = c.post('/api/intake/uploads', data={'upload_id': 'u2', 'channel': 'paper', 'client_id': 'demo-maya',
                                            'year': '2025'}, files={'file': ('a.pdf', make_pdf(), 'application/pdf')})
    # Fix round 4 (principle C): the choice is a hint until filed; the answer names the case.
    assert r.json()['document']['case_id'] is None and r.json()['case_id'] == CASE


def test_intake_upload_rejects_bad_input(env):
    _, c = env
    pdf = make_pdf()
    r = c.post('/api/intake/uploads', data={'upload_id': 'u3', 'channel': 'portal'},
               files={'file': ('a.pdf', pdf, 'application/pdf')})
    assert r.status_code == 422 and r.json()['detail']['code'] == 'bad_channel'
    r = c.post('/api/intake/uploads', data={'upload_id': 'u3', 'channel': 'paper', 'client_id': 'nobody'},
               files={'file': ('a.pdf', pdf, 'application/pdf')})
    assert r.status_code == 404 and r.json()['detail']['code'] == 'not_found'


def test_intake_upload_is_staff_only(env):
    _, c = env
    portal(c)
    r = c.post('/api/intake/uploads', data={'upload_id': 'u4', 'channel': 'paper'},
               files={'file': ('a.pdf', make_pdf(), 'application/pdf')})
    assert r.status_code == 403


# ---------------------------------------------------------------- inbox and detail

def test_inbox_tabs_counts_and_item_shape(env):
    app, c = env
    suggested = connector_doc(app)
    filed = c.post('/api/intake/uploads', data={'upload_id': 'f', 'channel': 'paper'},
                   files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    process(app, c)
    inbox = c.get('/api/inbox?tab=todo').json()
    assert inbox['counts'] == {'todo': 1, 'review': 1, 'done': 0, 'problems': 0}
    item = inbox['items'][0]
    assert item['id'] == suggested
    assert set(item) == {'id', 'filename', 'pages', 'mime', 'status', 'version', 'channel', 'source', 'entry',
                         'sender', 'sender_label', 'created_at', 'kind', 'kind_label', 'year', 'client', 'case_id',
                         'requirement_id', 'requirement_label', 'assigned_by', 'suggestion', 'explanation', 'meta',
                         'assigned_by_name', 'reviewed_by_name', 'readable_pages', 'dismiss_reason',
                         'explanation_code', 'identity_warning', 'filed_reasons', 'identity_note'}
    assert item['kind'] == '106' and item['kind_label'] == 'טופס 106' and item['client'] is None
    assert set(item['suggestion']) == {'action', 'confidence', 'client', 'case_id', 'requirement_id', 'kind',
                                       'kind_label', 'year', 'owner_identifier', 'reasons', 'requirement_options',
                                       'document_issuer', 'candidates', 'existing', 'hints'}
    assert item['suggestion']['requirement_options'] == [] and item['readable_pages'] == [1]
    assert item['suggestion']['client'] == {'id': 'demo-maya', 'name': 'מאיה לוי · דוגמה', 'identifier': MAYA}
    assert item['meta']['subject'] == 'טופס' and item['sender_label'] == 'someone@example.invalid'
    review = c.get('/api/inbox?tab=review').json()['items'][0]
    assert review['id'] == filed and review['client']['id'] == 'demo-maya'
    assert review['requirement_label'] == 'טופס 106' and review['assigned_by'] == 'auto' and review['suggestion'] is None
    assert review['assigned_by_name'] == 'המערכת' and review['reviewed_by_name'] is None


def test_inbox_filters(env):
    app, c = env
    connector_doc(app, sender='first@example.invalid')
    c.post('/api/intake/uploads', data={'upload_id': 'p', 'channel': 'paper'},
           files={'file': ('paper-scan.pdf', make_pdf(), 'application/pdf')})
    assert [i['channel'] for i in c.get('/api/inbox?channel=email').json()['items']] == ['email']
    assert len(c.get('/api/inbox?q=first@').json()['items']) == 1
    assert len(c.get('/api/inbox?q=paper-scan').json()['items']) == 1
    assert len(c.get('/api/inbox?limit=1').json()['items']) == 1
    assert c.get('/api/inbox?tab=nope').status_code == 422


def test_inbox_problems_list_recent_failures(env):
    app, c = env
    with app.state.factory() as db:
        db.add(Intake(key='wa:x:1', source='whatsapp', status='failed', sender='972500000001',
                      error='ההורדה נכשלה חמש פעמים'))
        db.add(Intake(key='wa:x:2', source='whatsapp', status='non_document', sender='972500009999'))
        db.add(Intake(key='wa:x:3', source='whatsapp', status='failed', created_at=time.time() - 20 * 86400))
        db.commit()
    inbox = c.get('/api/inbox').json()
    assert inbox['counts']['problems'] == 2
    first = next(p for p in inbox['problems'] if p['status'] == 'failed')
    # Fix round 2 (V10): a code, a plain sentence and the intake status.
    assert set(first) == {'id', 'channel', 'sender_label', 'created_at', 'status', 'reason', 'reason_text', 'detail',
                          'retriable'}
    assert first['reason'] == 'whatsapp_download_failed' and first['reason_text']
    assert first['channel'] == 'whatsapp' and first['sender_label'] == 'מאיה לוי · דוגמה'
    assert first['detail'] == 'ההורדה נכשלה חמש פעמים'


def test_document_detail_has_evidence_and_history(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    d = detail(c, doc_id)
    for key in ['proposal', 'analysis', 'sha256', 'byte_count', 'supersedes', 'history']:
        assert key in d
    assert [h['action'] for h in d['history']] == ['document_stored', 'document_processed']
    assert c.get('/api/documents/missing').status_code == 404


def test_portal_never_sees_staff_only_fields(env):
    app, c = env
    portal(c)
    doc_id = c.post(f'/api/cases/{CASE}/uploads', data={'upload_id': 'p1'},
                    files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    staff(c)
    process(app, c, analyzer(ids=('000000002',), kind='867'))
    with app.state.factory() as db:
        assert db.get(Document, doc_id).suggestion
    portal(c)
    case = c.get(f'/api/cases/{CASE}').json()
    listed = c.get('/api/cases').json()
    documents = case['documents'] + [d for x in listed for d in x['documents']]
    assert documents and all(not (STAFF_ONLY & set(d)) for d in documents)
    assert all('owner_identifier' not in r for r in case['requirements'])
    for path in [f'/api/documents/{doc_id}', '/api/inbox', '/api/documents']:
        assert c.get(path).status_code == 403


# ---------------------------------------------------------------- assign

def test_assign_from_suggestion(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    r = assign(c, doc_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {'document', 'case', 'requirement', 'created', 'replaced'}
    assert body['created'] == {'case': False, 'requirement': False}
    assert body['document']['status'] == 'review' and body['document']['assigned_by'] == 'test-employee-1'
    assert body['requirement']['id'] == CASE + '-106' and body['requirement']['status'] == 'received'
    assert body['case']['received'] == 1 and body['document']['suggestion'] is None


def test_assign_creates_requirement_and_case(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c, analyzer(kind=None))
    r = assign(c, doc_id, kind='pension')
    assert r.status_code == 200 and r.json()['created'] == {'case': False, 'requirement': True}
    other = connector_doc(app)
    process(app, c, analyzer(kind=None))
    r = assign(c, other, year=2026)
    assert r.status_code == 409 and r.json()['detail']['code'] == 'no_case'
    r = assign(c, other, year=2026, create_case=True)
    assert r.status_code == 200 and r.json()['created'] == {'case': True, 'requirement': True}
    case = r.json()['case']
    assert case['year'] == 2026
    with app.state.factory() as db:
        from app.db import Grant
        grant = db.query(Grant).filter_by(case_id=case['id'], contact_id='demo-maya-contact').one()
        assert grant.can_view_documents is True


def test_assign_without_create_requirement(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c, analyzer(kind=None))
    r = assign(c, doc_id, kind='pension', create_requirement=False)
    assert r.status_code == 409 and r.json()['detail']['code'] == 'not_assignable'


def test_assign_errors(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    assert assign(c, doc_id, kind='nope').json()['detail']['code'] == 'unknown_kind'
    assert assign(c, doc_id, client_id='nobody').status_code == 404
    stale = detail(c, doc_id)['version'] - 1
    r = c.post(f'/api/documents/{doc_id}/assign', json={'version': stale, 'client_id': 'demo-maya', 'year': 2025,
                                                       'kind': '106'})
    assert r.status_code == 409 and r.json()['detail']['code'] == 'conflict'
    with app.state.factory() as db:
        db.get(Case, 'demo-maya-2024').closed = True
        db.commit()
    assert assign(c, doc_id, year=2024).json()['detail']['code'] == 'case_closed'
    assert c.post('/api/documents/missing/assign', json={'version': 1, 'client_id': 'demo-maya', 'year': 2025,
                                                         'kind': '106'}).status_code == 404


def test_assign_slot_taken(env):
    app, c = env
    first = connector_doc(app)
    second = connector_doc(app)
    process(app, c)
    assert assign(c, first).status_code == 200
    r = assign(c, second)
    assert r.status_code == 409 and r.json()['detail']['code'] == 'slot_taken'


def test_assign_queued_document_is_not_assignable(env):
    app, c = env
    doc_id = connector_doc(app)
    r = assign(c, doc_id)
    assert r.status_code == 409 and r.json()['detail']['code'] == 'not_assignable'


def test_portal_document_cannot_move_to_another_clients_case(env):
    app, c = env
    portal(c)
    doc_id = c.post(f'/api/cases/{CASE}/uploads', data={'upload_id': 'x'},
                    files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    staff(c)
    process(app, c, analyzer(kind=None))
    # Fix round 4 (principle D): moving needs a recorded reason instead of being impossible.
    r = assign(c, doc_id, client_id='demo-noam', kind='867')
    assert r.status_code == 409 and r.json()['detail']['code'] == 'move_needs_reason'
    assert assign(c, doc_id).status_code == 200


def test_assign_moves_between_requirements_and_frees_the_old_one(env):
    app, c = env
    doc_id = c.post('/api/intake/uploads', data={'upload_id': 'm', 'channel': 'paper'},
                    files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    process(app, c)
    assert detail(c, doc_id)['requirement_id'] == CASE + '-106'
    r = assign(c, doc_id, kind='provident')
    assert r.status_code == 200 and r.json()['requirement']['id'] == CASE + '-provident'
    with app.state.factory() as db:
        old = db.get(Requirement, CASE + '-106')
        assert old.status == 'missing' and old.document_id is None


def test_staff_correction_is_recorded_and_review_follows_it(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c, analyzer(kind='867'))
    r = assign(c, doc_id, kind='106')
    proposal = r.json()['document']['proposal']
    assert proposal['kind'] == '867' and proposal['staff_correction']['kind'] == '106'
    d = detail(c, doc_id)
    assert d['kind'] == '106'
    approve = c.post(f'/api/documents/{doc_id}/review', json={'version': d['version'],
                                                              'requirement_id': CASE + '-106'})
    assert approve.status_code == 200, approve.text


def test_four_staff_assign_concurrently(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    version = detail(c, doc_id)['version']

    def act(n):
        with TestClient(app) as other:
            staff(other, n)
            return other.post(f'/api/documents/{doc_id}/assign', json={'version': version, 'client_id': 'demo-maya',
                                                                       'year': 2025, 'kind': '106'}).status_code
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(act, [1, 2, 3, 4]))
    assert results.count(200) == 1 and results.count(409) == 3
    with app.state.factory() as db:
        assert db.get(Requirement, CASE + '-106').version == 2


# ---------------------------------------------------------------- unassign, dismiss, reanalyze

def test_unassign_frees_the_requirement(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    assign(c, doc_id)
    d = detail(c, doc_id)
    r = c.post(f'/api/documents/{doc_id}/unassign', json={'version': d['version']})
    assert r.status_code == 200 and r.json()['status'] == 'needs_matching' and r.json()['case_id'] is None
    with app.state.factory() as db:
        req = db.get(Requirement, CASE + '-106')
        assert req.status == 'missing' and req.document_id is None
    again = c.post(f'/api/documents/{doc_id}/unassign', json={'version': d['version']})
    assert again.status_code == 409


def test_unassign_keeps_the_arrival_case(env):
    app, c = env
    portal(c)
    doc_id = c.post(f'/api/cases/{CASE}/uploads', data={'upload_id': 'k'},
                    files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    staff(c)
    process(app, c)
    d = detail(c, doc_id)
    assert d['status'] == 'review'
    r = c.post(f'/api/documents/{doc_id}/unassign', json={'version': d['version']})
    assert r.json()['case_id'] == CASE and r.json()['requirement_id'] is None


def test_dismiss(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)
    assign(c, doc_id)
    d = detail(c, doc_id)
    assert c.post(f'/api/documents/{doc_id}/dismiss', json={'version': d['version'], 'reason': 'x'}).status_code == 422
    r = c.post(f'/api/documents/{doc_id}/dismiss', json={'version': d['version'], 'reason': 'פרסומת'})
    assert r.status_code == 200 and r.json()['status'] == 'dismissed'
    with app.state.factory() as db:
        assert db.get(Requirement, CASE + '-106').status == 'missing'
    assert c.get('/api/inbox?tab=done').json()['items'][0]['id'] == doc_id
    stale = c.post(f'/api/documents/{doc_id}/dismiss', json={'version': d['version'], 'reason': 'פרסומת'})
    assert stale.status_code == 409
    history = [h['action'] for h in detail(c, doc_id)['history']]
    assert history[-1] == 'document_dismissed'


def test_dismissed_document_does_not_block_a_packet(env):
    app, c = env
    for kind in ['106', 'provident']:
        doc_id = c.post(f'/api/cases/{CASE}/uploads', data={'upload_id': kind},
                        files={'file': (kind + '.pdf', (ROOT / 'fixtures' / f'{kind}.pdf').read_bytes())}).json()['receipt_id']
        process(app, c)
        d = detail(c, doc_id)
        assert c.post(f'/api/documents/{doc_id}/review', json={'version': d['version'],
                                                              'requirement_id': d['requirement_id']}).status_code == 200
    extra = c.post(f'/api/cases/{CASE}/uploads', data={'upload_id': 'extra'},
                   files={'file': ('x.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    process(app, c, analyzer(kind=None, ids=()))
    assert c.post(f'/api/cases/{CASE}/packets').status_code == 409
    d = detail(c, extra)
    c.post(f'/api/documents/{extra}/dismiss', json={'version': d['version'], 'reason': 'מסמך כפול'})
    assert c.post(f'/api/cases/{CASE}/packets').status_code == 200


def test_reanalyze_requeues_and_processes_again(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c, analyzer(kind=None, ids=(), year=None))
    d = detail(c, doc_id)
    assert d['suggestion'] is None
    r = c.post(f'/api/documents/{doc_id}/reanalyze', json={'version': d['version']})
    assert r.status_code == 200 and r.json()['status'] == 'queued' and r.json()['proposal'] == {}
    with app.state.factory() as db:
        job = db.query(Job).filter_by(document_id=doc_id).one()
        assert (job.status, job.attempts) == ('pending', 0)
    assert c.post(f'/api/documents/{doc_id}/reanalyze', json={'version': r.json()['version']}).status_code == 409
    process(app, c)
    d = detail(c, doc_id)
    assert d['status'] == 'needs_matching' and d['suggestion']['action'] == 'assign'


def test_reanalyze_frees_a_filed_requirement(env):
    app, c = env
    doc_id = c.post('/api/intake/uploads', data={'upload_id': 'r', 'channel': 'paper'},
                    files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    process(app, c)
    d = detail(c, doc_id)
    stale = c.post(f'/api/documents/{doc_id}/reanalyze', json={'version': d['version'] - 1})
    assert stale.status_code == 409 and stale.json()['detail']['code'] == 'conflict'
    c.post(f'/api/documents/{doc_id}/reanalyze', json={'version': d['version']})
    with app.state.factory() as db:
        assert db.get(Requirement, CASE + '-106').status == 'missing'
        assert db.get(Document, doc_id).case_id is None


def test_final_documents_cannot_be_triaged(env):
    app, c = env
    doc_id = c.post(f'/api/cases/{CASE}/uploads', data={'upload_id': 'fin'},
                    files={'file': ('106.pdf', (ROOT / 'fixtures/106.pdf').read_bytes())}).json()['receipt_id']
    process(app, c)
    d = detail(c, doc_id)
    c.post(f'/api/documents/{doc_id}/review', json={'version': d['version'], 'requirement_id': d['requirement_id']})
    version = detail(c, doc_id)['version']
    for action, body in [('assign', {'client_id': 'demo-maya', 'year': 2025, 'kind': '106'}),
                         ('dismiss', {'reason': 'לא רלוונטי'}), ('reanalyze', {}), ('unassign', {})]:
        r = c.post(f'/api/documents/{doc_id}/{action}', json={'version': version} | body)
        assert r.status_code == 409 and r.json()['detail']['code'] == 'not_assignable', action


# ---------------------------------------------------------------- review additions

def test_review_null_proposal_values_are_not_contradictions(env):
    app, c = env
    doc_id = c.post('/api/intake/uploads', data={'upload_id': 'n', 'channel': 'paper'},
                    files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    process(app, c, analyzer(issuer=None, ids=()))
    d = detail(c, doc_id)
    r = c.post(f'/api/documents/{doc_id}/review', json={'version': d['version'], 'requirement_id': CASE + '-106'})
    assert r.status_code == 200, r.text


def test_review_override_reason_and_confirm_complete(env):
    app, c = env
    doc_id = c.post('/api/intake/uploads', data={'upload_id': 'o', 'channel': 'paper'},
                    files={'file': ('a.pdf', make_pdf(), 'application/pdf')}).json()['receipt_id']
    process(app, c, analyzer(year=2024, declared=3))
    d = detail(c, doc_id)
    body = {'version': d['version'], 'requirement_id': CASE + '-106'}
    assert c.post(f'/api/documents/{doc_id}/review', json=body).status_code == 409
    assert c.post(f'/api/documents/{doc_id}/review', json=body | {'override_reason': 'x'}).status_code == 422
    r = c.post(f'/api/documents/{doc_id}/review', json=body | {'override_reason': 'השנה בכותרת שגויה'})
    assert r.status_code == 409 and 'שלמות' in r.json()['detail']
    r = c.post(f'/api/documents/{doc_id}/review', json=body | {'override_reason': 'השנה בכותרת שגויה',
                                                               'confirm_complete': True})
    assert r.status_code == 200, r.text
    entry = detail(c, doc_id)['history'][-1]
    assert entry['action'] == 'document_approve' and entry['details']['override_reason'] == 'השנה בכותרת שגויה'


# ---------------------------------------------------------------- preview

def test_preview_without_engine_is_501(env, monkeypatch):
    # The engine is installed now; simulate a checkout without it (the import then fails).
    monkeypatch.setitem(sys.modules, 'app.analysis.engine', None)
    app, c = env
    doc_id = connector_doc(app)
    r = c.get(f'/api/documents/{doc_id}/preview')
    assert r.status_code == 501 and r.json()['detail']['code'] == 'preview_unavailable'


def test_preview_renders_and_checks_access(env, monkeypatch):
    app, c = env
    calls = []

    def render(data, mime, page=1, max_px=1600):
        calls.append(page)
        return b'\x89PNG synthetic'
    monkeypatch.setattr(analysis, 'render_page', render)
    portal(c)
    doc_id = c.post(f'/api/cases/{CASE}/uploads', data={'upload_id': 'pv'},
                    files={'file': ('a.pdf', make_pdf(2), 'application/pdf')}).json()['receipt_id']
    r = c.get(f'/api/documents/{doc_id}/preview?page=2')
    assert r.status_code == 200 and r.headers['content-type'] == 'image/png' and calls == [2]
    assert c.get(f'/api/documents/{doc_id}/preview?page=3').json()['detail']['code'] == 'bad_page'
    with app.state.factory() as db:
        from app.db import Grant
        for grant in db.query(Grant).filter_by(contact_id='demo-maya-contact'):
            grant.can_view_documents = False
        db.commit()
    # Fix round 4 (principle C): a contact always opens what it uploaded itself.
    assert c.get(f'/api/documents/{doc_id}/preview').status_code == 200
    staff(c)
    assert c.get(f'/api/documents/{doc_id}/preview').status_code == 200
