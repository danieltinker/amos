"""Intake pipeline (spec §6): scope, owner, automatic filing, suggestions, restricted, gate."""
from io import BytesIO
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy import select

from app.analysis.types import FieldHit, IdentifierHit, LocalAnalysis, PageText
from app.config import ROOT, Settings
from app.contracts import Proposal
from app.db import Audit, Document, Requirement
from app.extraction import ClaudeExtractor, external_from_settings
from app.main import create_app
from app.pipeline import ingest, process_job
from app.routing import decide_route
from app.senders import normalize_sender, resolve_sender

CASE = 'demo-maya-2025'
MAYA = '000000001'
NOAM = '000000002'
VALID_UNKNOWN_ID = '000000018'   # passes the check digit, belongs to nobody
GATE = dict(external_extractor='claude', anthropic_api_key='test-key', claude_model='test-model',
            provider_privacy_approved='yes', external_channels=frozenset({'paper', 'email', 'whatsapp', 'portal'}))


def make_pdf(pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    writer.add_metadata({'/Title': uuid.uuid4().hex})
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def fake_analyzer(kind=None, year=None, ids=(), issuer=None, pages=1, texts=None, declared=None,
                  valid=(), fields=(), calls=None):
    """A stand-in for the real engine: returns a hand-built LocalAnalysis."""
    def run(data, mime, filename, settings):
        if calls is not None:
            calls.append('local')
        page_texts = texts if texts is not None else [f'synthetic page {n}' for n in range(1, pages + 1)]
        return LocalAnalysis(engine='fake', engine_version='9.9',
                             pages=[PageText(n, t, 'pdf_text') for n, t in enumerate(page_texts, 1)],
                             kind=kind, kind_score=0.9 if kind else 0.0, kind_evidence=['synthetic'],
                             year=year, identifiers=[IdentifierHit(v, 1, 'person_id', v in valid) for v in ids],
                             issuer=issuer, declared_pages=declared, fields=list(fields))
    return run


class RecordingExternal:
    """Records every call; answers with a fixed Proposal or raises."""
    def __init__(self, proposal=None, error=None, calls=None):
        self.proposal = proposal
        self.error = error
        self.calls = calls if calls is not None else []

    def extract(self, sha256, data, mime):
        self.calls.append('external')
        if self.error:
            raise self.error
        return self.proposal


def external_proposal(**values):
    base = dict(kind='106', year=2025, owner_identifier=None, issuer=None, pages_covered=[1], complete=True,
                fields=[], provider='claude')
    return Proposal(**(base | values))


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        staff(client)
        yield app, client


@pytest.fixture
def gated(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False, **GATE))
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


def case_upload(client, data, case=CASE):
    r = client.post(f'/api/cases/{case}/uploads', data={'upload_id': uuid.uuid4().hex},
                    files={'file': ('doc.pdf', data, 'application/pdf')})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def inbox_upload(client, data, channel='paper', **form):
    r = client.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': channel, **form},
                    files={'file': ('doc.pdf', data, 'application/pdf')})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def connector_doc(app, data, source='email', channel='email', contact_id=None, sender=''):
    with app.state.factory() as db:
        d, _ = ingest(db, app.state.settings, data=data, filename='doc.pdf', source=source,
                      key='test:' + uuid.uuid4().hex, case_id=None, contact_id=contact_id, actor='test',
                      channel=channel, entry='connector', sender=sender)
        return d.id


def run(app, analyzer, external=None):
    app.state.runtime.analyzer = analyzer
    app.state.runtime.external = external
    while process_job(app.state.factory, app.state.settings, app.state.extractor, analyzer, external):
        pass


def document(app, doc_id):
    with app.state.factory() as db:
        return db.get(Document, doc_id)


def requirement(app, req_id):
    with app.state.factory() as db:
        return db.get(Requirement, req_id)


def full_106(**extra):
    return fake_analyzer(**({'kind': '106', 'year': 2025, 'ids': [MAYA], 'issuer': 'EMPLOYER-A', 'pages': 1,
                            'declared': 1} | extra))


# ---------------------------------------------------------------- ingest and senders

def test_ingest_defaults_follow_source(env):
    app, c = env
    with app.state.factory() as db:
        for source, channel, entry in [('portal', 'portal', 'portal'), ('office', 'paper', 'manual'),
                                       ('whatsapp', 'whatsapp', 'test'), ('email', 'email', 'connector')]:
            d, _ = ingest(db, app.state.settings, data=make_pdf(), filename='x.pdf', source=source,
                          key=uuid.uuid4().hex, case_id=None, contact_id=None, actor='t')
            assert (d.channel, d.entry, d.sender, d.meta) == (channel, entry, '', {})


def test_ingest_keeps_sender_and_trims_meta(env):
    app, _ = env
    with app.state.factory() as db:
        d, dup = ingest(db, app.state.settings, data=make_pdf(), filename='x.pdf', source='email',
                        key='m1', case_id=None, contact_id=None, actor='t', channel='email', entry='connector',
                        sender='a@example.invalid', meta={'subject': 'ש', 'message_id': '<m@x>', 'body_preview': 'x' * 900})
        assert not dup and d.sender == 'a@example.invalid' and len(d.meta['body_preview']) == 500


def test_sender_normalisation_and_resolution(env):
    app, _ = env
    assert normalize_sender('whatsapp', '+972-50-000-0001') == '972500000001'
    assert normalize_sender('paper', '050-0000001') == '972500000001'
    assert normalize_sender('email', 'Maya <Demo-Maya@Example.Invalid>') == 'demo-maya@example.invalid'
    assert normalize_sender('', 'x@y.invalid') == 'x@y.invalid'
    with app.state.factory() as db:
        by_phone = resolve_sender(db, '0500000001')
        assert by_phone.contact_id == 'demo-maya-contact' and by_phone.client_ids == ['demo-maya']
        by_email = resolve_sender(db, 'DEMO-MAYA@example.invalid')
        assert by_email.contact_id is None and by_email.client_ids == ['demo-maya']
        assert resolve_sender(db, '').contact_id is None


# ---------------------------------------------------------------- scope table (§6.4), row by row

def test_scope_case_set_at_upload_files_automatically(env):
    app, c = env
    portal(c)
    doc_id = case_upload(c, make_pdf())
    staff(c)
    run(app, full_106())
    d = document(app, doc_id)
    assert (d.status, d.requirement_id, d.assigned_by) == ('review', CASE + '-106', 'auto')
    assert requirement(app, CASE + '-106').status == 'received'
    assert d.proposal['provider'] == 'local' and d.analysis['owner_basis'] == 'identifier_in_document'


def test_scope_authorised_contact_files_automatically(env):
    app, _ = env
    doc_id = connector_doc(app, make_pdf(), contact_id='demo-maya-contact', sender='972500000001')
    run(app, fake_analyzer(kind='provident', year=2025, ids=[MAYA], declared=1))
    d = document(app, doc_id)
    assert d.status == 'review' and d.requirement_id == CASE + '-provident'


def test_scope_contact_cannot_reach_other_clients_cases(env):
    app, _ = env
    doc_id = connector_doc(app, make_pdf(), contact_id='demo-maya-contact')
    run(app, fake_analyzer(kind='867', year=2025, ids=[NOAM], declared=1))
    d = document(app, doc_id)
    assert d.status == 'needs_matching' and d.case_id is None
    # Fix round 2 (V1): it came from Maya's contact but names Noam, so staff are asked to choose,
    # with Noam (named in the document) first.
    assert d.suggestion['client_id'] == 'demo-noam' and d.suggestion['action'] == 'choose_client'
    # Fix round 4 (V11): only clients the document names are candidates; Maya is a sender hint.
    assert d.suggestion['identity_conflict'] is True and d.suggestion['candidates'] == ['demo-noam']
    assert {'client_id': 'demo-maya', 'reason': 'sender'} in d.suggestion['hints']


def test_scope_office_general_inbox_files_automatically(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf(), channel='paper')
    run(app, full_106())
    d = document(app, doc_id)
    assert d.status == 'review' and d.case_id == CASE and d.entry == 'manual' and d.channel == 'paper'


def test_scope_unauthorised_connector_sender_only_suggests(env):
    app, _ = env
    doc_id = connector_doc(app, make_pdf(), sender='stranger@example.invalid')
    run(app, full_106())
    d = document(app, doc_id)
    assert d.status == 'needs_matching' and d.requirement_id is None
    assert requirement(app, CASE + '-106').status == 'missing'
    s = d.suggestion
    assert (s['action'], s['confidence'], s['client_id'], s['case_id'], s['requirement_id']) == \
        ('assign', 'high', 'demo-maya', CASE, CASE + '-106')
    assert s['kind'] == '106' and s['year'] == 2025 and s['owner_identifier'] == MAYA
    assert 'ת״ז 000000001 מופיעה במסמך' in s['reasons'] and 'שנת המס 2025 מופיעה במסמך' in s['reasons']


# ---------------------------------------------------------------- owner and automatic filing conditions

def test_identifier_of_a_requirement_owner_is_the_owner(env):
    app, c = env
    r = c.post(f'/api/cases/{CASE}/requirements', json={'kind': '106', 'owner_identifier': '000000009',
                                                        'issuer': 'EMPLOYER-C'})
    assert r.status_code == 200
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(ids=['000000009'], issuer='EMPLOYER-C'))
    d = document(app, doc_id)
    assert d.status == 'review' and d.proposal['owner_identifier'] == '000000009'


def test_several_known_identifiers_leave_no_owner(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(ids=[MAYA, NOAM]))
    d = document(app, doc_id)
    assert d.status == 'needs_matching' and d.proposal['owner_identifier'] is None
    assert d.suggestion['action'] == 'choose_client' and sorted(d.suggestion['candidates']) == ['demo-maya', 'demo-noam']


@pytest.mark.parametrize('analyzer', [
    full_106(declared=2),                                  # declared page count disagrees
    full_106(texts=['']),                                  # the only page is unreadable
    full_106(year=None),                                   # no year
    full_106(ids=[]),                                      # no owner
    full_106(issuer='EMPLOYER-B'),                         # issuer does not fit
])
def test_incomplete_or_uncertain_documents_are_not_filed(env, analyzer):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, analyzer)
    d = document(app, doc_id)
    assert d.status == 'needs_matching' and d.requirement_id is None
    assert requirement(app, CASE + '-106').status == 'missing'


def test_unknown_kind_gives_empty_proposal(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, fake_analyzer(ids=[MAYA]))
    d = document(app, doc_id)
    assert d.status == 'needs_matching' and d.proposal == {}
    assert d.suggestion['action'] == 'assign' and d.suggestion['confidence'] == 'medium'


def test_taken_slot_is_not_overwritten(env):
    app, c = env
    first = inbox_upload(c, make_pdf())
    run(app, full_106())
    second = inbox_upload(c, make_pdf())
    run(app, full_106())
    assert document(app, first).status == 'review'
    d = document(app, second)
    # Fix round 2 (V3): a taken line is reported as such, with the document that holds it.
    assert d.status == 'needs_matching' and d.suggestion['action'] == 'slot_taken'
    assert d.suggestion['existing']['document_id'] == first
    assert 'כבר התקבל מסמך לפריט זה ברשימה' in d.suggestion['reasons']


def test_local_fields_become_proposal_fields(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(fields=[FieldHit('Source field 158', '120000.00', 1, 'Source field 158: 120000.00', '158'),
                              FieldHit('out of range', '1', 7, 'x')]))
    fields = document(app, doc_id).proposal['fields']
    assert [f['source_code'] for f in fields] == ['158'] and fields[0]['target_code'] is None


def test_audit_names_the_real_engine(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106())
    with app.state.factory() as db:
        entry = db.scalar(select(Audit).where(Audit.object_id == doc_id, Audit.action == 'document_processed'))
        assert entry.details['provider'] == 'local' and entry.details['engine'] == 'fake'
        assert entry.details['engine_version'] == '9.9' and entry.details['external_called'] is False
        assert entry.details['route'] == {'external': False, 'reason': 'external_not_configured'}
    analysis = document(app, doc_id).analysis
    assert analysis['engine'] == 'fake' and 'pages' not in analysis and analysis['route']['external'] is False


def test_fixture_hit_is_recorded_as_fixture(env):
    app, c = env
    doc_id = case_upload(c, (ROOT / 'fixtures' / '106.pdf').read_bytes())
    calls = []
    run(app, fake_analyzer(calls=calls))
    assert calls == []
    with app.state.factory() as db:
        entry = db.scalar(select(Audit).where(Audit.object_id == doc_id, Audit.action == 'document_processed'))
        assert entry.details['provider'] == 'fixture' and entry.details['engine'] == 'fixture'


def test_analyzer_crash_keeps_document_for_manual_review(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())

    def broken(*args):
        raise MemoryError('synthetic')
    run(app, broken)
    d = document(app, doc_id)
    assert d.status == 'needs_matching' and 'local analysis failed' in d.analysis['warnings']


# ---------------------------------------------------------------- suggestions (§6.4 actions)

def test_suggestion_add_requirement(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, fake_analyzer(kind='pension', year=2025, ids=[MAYA], declared=1))
    s = document(app, doc_id).suggestion
    assert (s['action'], s['client_id'], s['case_id'], s['requirement_id']) == ('add_requirement', 'demo-maya', CASE, None)


def test_suggestion_open_case(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(year=2023))
    s = document(app, doc_id).suggestion
    assert (s['action'], s['client_id'], s['case_id'], s['confidence']) == ('open_case', 'demo-maya', None, 'high')


def test_suggestion_new_client(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(ids=[VALID_UNKNOWN_ID], valid=[VALID_UNKNOWN_ID]))
    s = document(app, doc_id).suggestion
    assert s['action'] == 'new_client' and s['owner_identifier'] == VALID_UNKNOWN_ID and s['client_id'] is None


def test_invalid_unknown_identifier_is_not_a_new_client(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(ids=['000000099']))
    assert document(app, doc_id).suggestion['action'] == 'choose_client'


def test_suggestion_from_sender_only_is_low(env):
    app, _ = env
    doc_id = connector_doc(app, make_pdf(), sender='demo-maya@example.invalid')
    run(app, full_106(ids=[]))
    s = document(app, doc_id).suggestion
    assert (s['action'], s['client_id'], s['confidence']) == ('choose_client', 'demo-maya', 'low')
    assert 'השולח רשום אצל הלקוח' in s['reasons']


def test_suggestion_name_and_sender_agree_is_medium(env):
    app, _ = env
    doc_id = connector_doc(app, make_pdf(), sender='demo-maya@example.invalid')
    run(app, full_106(ids=[], texts=['אישור עבור מאיה לוי · דוגמה לשנת 2025']))
    s = document(app, doc_id).suggestion
    assert (s['action'], s['client_id'], s['confidence']) == ('choose_client', 'demo-maya', 'medium')


def test_name_alone_never_files(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(ids=[], texts=['מאיה לוי · דוגמה']))
    d = document(app, doc_id)
    assert d.status == 'needs_matching' and d.suggestion['confidence'] == 'low'


def test_staff_hint_is_a_weak_hint(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf(), client_id='demo-noam')
    assert document(app, doc_id).meta == {'hint_client_id': 'demo-noam'}
    run(app, fake_analyzer(kind='867', year=2025, declared=1))
    s = document(app, doc_id).suggestion
    assert s['action'] == 'choose_client' and s['client_id'] == 'demo-noam'
    assert 'המשרד ציין את הלקוח בהעלאה' in s['reasons']


def test_nothing_known_gives_no_suggestion(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf())
    run(app, fake_analyzer())
    assert document(app, doc_id).suggestion == {}


def test_portal_document_suggestions_stay_with_its_client(env):
    app, c = env
    portal(c)
    doc_id = case_upload(c, make_pdf())
    staff(c)
    run(app, fake_analyzer(kind='867', year=2025, ids=[NOAM], declared=1))
    d = document(app, doc_id)
    assert d.status == 'needs_matching'
    # Fix round 2 (V1): staff see the truth (Noam is named; Maya's case received it); the client-
    # visible explanation stays neutral.
    assert d.suggestion['client_id'] == 'demo-noam' and d.suggestion['identity_conflict'] is True
    assert 'נועם' not in d.explanation and NOAM not in d.explanation


# ---------------------------------------------------------------- restricted rule

@pytest.mark.parametrize('kind', [None, '106', '867', 'id'])
def test_whatsapp_unknown_or_sensitive_kind_is_restricted(env, kind):
    app, _ = env
    doc_id = connector_doc(app, make_pdf(), source='whatsapp', channel='whatsapp',
                           contact_id='demo-maya-contact', sender='972500000001')
    run(app, fake_analyzer(kind=kind, year=2025, ids=[MAYA], declared=1))
    d = document(app, doc_id)
    assert d.status == 'restricted' and d.requirement_id is None
    assert d.suggestion['client_id'] == 'demo-maya'


def test_whatsapp_ordinary_kind_from_contact_files(env):
    app, _ = env
    doc_id = connector_doc(app, make_pdf(), source='whatsapp', channel='whatsapp', contact_id='demo-maya-contact')
    run(app, fake_analyzer(kind='provident', year=2025, ids=[MAYA], declared=1))
    assert document(app, doc_id).status == 'review'


def test_staff_upload_marked_whatsapp_is_not_restricted(env):
    app, c = env
    doc_id = inbox_upload(c, make_pdf(), channel='whatsapp', sender='0500000001')
    run(app, full_106())
    d = document(app, doc_id)
    assert d.status == 'review' and d.sender == '972500000001'


# ---------------------------------------------------------------- the gate (§6.2)

def route_for(channel, kind, **settings):
    cfg = Settings(**(GATE | settings))
    doc = Document(channel=channel)
    local = LocalAnalysis(kind=kind) if kind != 'no-local' else None
    return decide_route(doc, local, cfg)


@pytest.mark.parametrize('channel,kind,settings,expected', [
    ('paper', '106', {}, (True, 'allowed')),
    ('email', 'provident', {}, (True, 'allowed')),
    ('whatsapp', 'provident', {}, (True, 'allowed')),
    ('paper', '106', {'external_extractor': 'none'}, (False, 'external_not_configured')),
    ('paper', '106', {'anthropic_api_key': ''}, (False, 'external_not_configured')),
    ('paper', '106', {'claude_model': ''}, (False, 'external_not_configured')),
    ('paper', '106', {'provider_privacy_approved': 'no'}, (False, 'external_not_configured')),
    ('paper', '106', {'external_channels': frozenset({'email'})}, (False, 'channel_not_allowed')),
    ('', '106', {}, (False, 'channel_not_allowed')),
    ('whatsapp', None, {}, (False, 'whatsapp_restricted')),
    ('whatsapp', 'no-local', {}, (False, 'whatsapp_restricted')),
    ('whatsapp', '106', {}, (False, 'whatsapp_restricted')),
    ('whatsapp', '867', {}, (False, 'whatsapp_restricted')),
    ('paper', 'id', {}, (False, 'identity_document')),
    ('email', 'id', {}, (False, 'identity_document')),
    ('paper', None, {}, (False, 'unclassified_not_allowed')),
    ('email', 'no-local', {}, (False, 'unclassified_not_allowed')),
    ('portal', None, {}, (False, 'unclassified_not_allowed')),
    ('paper', None, {'external_allow_unclassified': True}, (True, 'allowed')),
    ('whatsapp', None, {'external_allow_unclassified': True}, (False, 'whatsapp_restricted')),
    ('paper', 'id', {'external_allow_unclassified': True}, (False, 'identity_document')),
])
def test_decide_route_table(channel, kind, settings, expected):
    route = route_for(channel, kind, **settings)
    assert (route.external, route.reason) == expected


def test_no_external_call_without_gate_settings(env):
    app, c = env
    recorder = RecordingExternal(external_proposal(owner_identifier=MAYA))
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(), recorder)
    assert recorder.calls == []
    assert document(app, doc_id).analysis['route']['reason'] == 'external_not_configured'


@pytest.mark.parametrize('kind,source,channel', [
    ('id', 'office', 'paper'),
    (None, 'whatsapp', 'whatsapp'),
    ('106', 'whatsapp', 'whatsapp'),
])
def test_gate_blocks_before_any_external_call(gated, kind, source, channel):
    app, _ = gated
    recorder = RecordingExternal(external_proposal())
    doc_id = connector_doc(app, make_pdf(), source=source, channel=channel, contact_id='demo-maya-contact')
    run(app, fake_analyzer(kind=kind, year=2025, ids=[MAYA], declared=1), recorder)
    assert recorder.calls == []
    with app.state.factory() as db:
        entry = db.scalar(select(Audit).where(Audit.object_id == doc_id, Audit.action == 'document_processed'))
        assert entry.details['external_called'] is False and entry.details['route']['external'] is False


def test_channel_outside_the_allowed_list_is_not_sent(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False, **(GATE | {'external_channels': frozenset({'email'})})))
    with TestClient(app) as c:
        staff(c)
        recorder = RecordingExternal(external_proposal())
        inbox_upload(c, make_pdf())
        run(app, full_106(), recorder)
        assert recorder.calls == []


def test_fixture_hits_never_reach_the_external_extractor(gated):
    app, c = gated
    recorder = RecordingExternal(external_proposal())
    case_upload(c, (ROOT / 'fixtures' / '106.pdf').read_bytes())
    run(app, full_106(), recorder)
    assert recorder.calls == []


def test_allowed_external_call_happens_after_local_analysis(gated):
    app, c = gated
    calls = []
    recorder = RecordingExternal(external_proposal(owner_identifier=MAYA, issuer='EMPLOYER-A'), calls=calls)
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(calls=calls), recorder)
    assert calls == ['local', 'external']
    d = document(app, doc_id)
    assert d.status == 'review' and d.proposal['provider'] == 'claude'
    with app.state.factory() as db:
        entry = db.scalar(select(Audit).where(Audit.object_id == doc_id, Audit.action == 'document_processed'))
        assert entry.details['external_called'] is True and entry.details['provider'] == 'claude'


def test_model_owner_missing_from_local_text_blocks_filing(gated):
    app, c = gated
    recorder = RecordingExternal(external_proposal(owner_identifier=MAYA, issuer='EMPLOYER-A'))
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(ids=[], texts=['טופס 106 ללא מזהה']), recorder)
    d = document(app, doc_id)
    assert recorder.calls == ['external']
    assert d.status == 'needs_matching' and d.analysis['owner_basis'] == 'model'
    assert requirement(app, CASE + '-106').status == 'missing'


def test_model_owner_present_in_local_text_may_file(gated):
    app, c = gated
    recorder = RecordingExternal(external_proposal(owner_identifier=MAYA, issuer='EMPLOYER-A'))
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(ids=[], texts=[f'מספר זהות {MAYA}']), recorder)
    d = document(app, doc_id)
    assert d.status == 'review' and d.analysis['owner_basis'] == 'identifier_in_document'


def test_external_failure_keeps_the_local_result(gated):
    app, c = gated
    recorder = RecordingExternal(error=httpx.ConnectError('offline'))
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(), recorder)
    d = document(app, doc_id)
    assert recorder.calls == ['external'] and d.status == 'review' and d.proposal['provider'] == 'local'
    assert 'external extraction failed; local result kept' in d.proposal['warnings']
    assert d.analysis['external'] == {'called': True, 'ok': False}


def test_external_cannot_override_local_kind(gated):
    app, c = gated
    recorder = RecordingExternal(external_proposal(kind='867', owner_identifier=MAYA))
    doc_id = inbox_upload(c, make_pdf())
    run(app, full_106(), recorder)
    d = document(app, doc_id)
    assert d.proposal['kind'] == '106'
    assert any('disagrees' in w for w in d.proposal['warnings'])


# ---------------------------------------------------------------- the Claude adapter, offline

def _claude_response(proposal, stop_reason='end_turn'):
    return {'stop_reason': stop_reason, 'content': [{'type': 'text', 'text': proposal.model_dump_json()}]}


def test_external_from_settings_requires_every_gate_setting(tmp_path):
    assert external_from_settings(Settings(data_dir=tmp_path)) is None
    for missing in ['anthropic_api_key', 'claude_model', 'provider_privacy_approved']:
        assert external_from_settings(Settings(data_dir=tmp_path, **(GATE | {missing: ''}))) is None
    assert external_from_settings(Settings(data_dir=tmp_path, **(GATE | {'external_channels': frozenset()}))) is None
    assert isinstance(external_from_settings(Settings(data_dir=tmp_path, **GATE)), ClaudeExtractor)


def test_claude_adapter_is_tool_less_and_schema_limited():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=_claude_response(external_proposal()))
    adapter = ClaudeExtractor('test-key', 'test-model', privacy_approved=True, transport=httpx.MockTransport(handler))
    result = adapter.extract('sha', b'%PDF-synthetic', 'application/pdf')
    assert result.provider == 'claude' and result.kind == '106'
    body = __import__('json').loads(seen[0].content)
    assert seen[0].url == 'https://api.anthropic.com/v1/messages'
    assert body['model'] == 'test-model' and 'tools' not in body and 'tool_choice' not in body
    assert body['messages'][0]['content'][0]['type'] == 'document'
    assert seen[0].headers['x-api-key'] == 'test-key'


@pytest.mark.parametrize('response', [
    _claude_response(external_proposal(), stop_reason='max_tokens'),
    _claude_response(external_proposal(provider='local')),
    {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': '{"kind": "106", "execute": "x"}'}]},
])
def test_claude_adapter_rejects_bad_output(response):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=response)))
    adapter = ClaudeExtractor('k', 'm', privacy_approved=True, client=client)
    with pytest.raises(Exception):
        adapter.extract('sha', b'data', 'image/png')


def test_claude_adapter_rejects_target_codes():
    proposal = external_proposal(fields=[{'label': 'x', 'page': 1, 'evidence': 'e', 'target_code': '999'}])
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=_claude_response(proposal))))
    with pytest.raises(ValueError):
        ClaudeExtractor('k', 'm', privacy_approved=True, client=client).extract('sha', b'data', 'image/png')


def test_claude_adapter_refuses_without_approval():
    with pytest.raises(ValueError):
        ClaudeExtractor('k', 'm', privacy_approved=False)
