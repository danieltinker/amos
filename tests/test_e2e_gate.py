"""Spec §13 item 6: no document bytes reach an external provider unless the gate allowed it
first, on every channel, with the real local analysis deciding the kind.

The external extractor is a recorder (and, in one test, the real Claude adapter over an
`httpx.MockTransport`), so nothing leaves the machine.
"""
from email import policy
from email.message import EmailMessage
import hashlib
import imaplib
import json
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.connectors import email as mail
from app.connectors import whatsapp as wa_connector
from app.contracts import Proposal
from app.extraction import ClaudeExtractor
from e2e_support import detail, he_bytes, make_app, mime_of, process, staff_client, upload
from test_email_poll import FakeIMAP, Mailbox
from test_whatsapp_support import (ACCESS_TOKEN, APP_SECRET, GRAPH_VERSION, PHONE_NUMBER_ID, FakeMeta, event,
                                   media_message, post_event)

IMAP_PASSWORD = 'synthetic-imap-password-1'
GATE_OPEN = dict(external_extractor='claude', anthropic_api_key='synthetic-api-key', claude_model='synthetic-model',
                 provider_privacy_approved='yes')
ALL_CHANNELS = frozenset({'portal', 'paper', 'email', 'whatsapp'})


class Recorder:
    """Stands in for the external extractor; records every call it receives."""

    def __init__(self, log):
        self.log = log

    def extract(self, sha256, data, mime):
        assert hashlib.sha256(data).hexdigest() == sha256
        self.log.append(('external', sha256))
        return Proposal(kind='provident', year=2025, pages_covered=[1], provider='claude')


@pytest.fixture
def mailbox(monkeypatch):
    box = Mailbox()
    box.password = IMAP_PASSWORD
    monkeypatch.setattr(imaplib, 'IMAP4_SSL', type('GateFakeIMAP', (FakeIMAP,), {'box': box}))
    return box


def gated_app(tmp_path, monkeypatch, channels=ALL_CHANNELS, **overrides):
    values = dict(GATE_OPEN, external_channels=channels, imap_host='imap.example.invalid',
                  imap_user='intake@example.invalid', imap_password=IMAP_PASSWORD, webhook_secret=APP_SECRET,
                  whatsapp_access_token=ACCESS_TOKEN, whatsapp_phone_number_id=PHONE_NUMBER_ID,
                  whatsapp_graph_version=GRAPH_VERSION)
    values.update(overrides)
    app = make_app(tmp_path, **values)
    log = []
    real_route = pipeline.decide_route

    def recording_route(document, local, settings):
        route = real_route(document, local, settings)
        log.append(('route', document.sha256, route.external))
        return route

    monkeypatch.setattr(pipeline, 'decide_route', recording_route)
    app.state.runtime.external = Recorder(log)
    return app, log


def eml(*names, sender='someone@example.invalid'):
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = sender
    msg['Subject'] = 'מסמכים'
    msg['Message-ID'] = f'<{uuid.uuid4().hex}@example.invalid>'
    msg.set_content('מצורף')
    for name in names:
        maintype, subtype = mime_of(name).split('/')
        msg.add_attachment(he_bytes(name), maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes()


def portal_upload(app, case_id, phone, name):
    with TestClient(app) as portal:
        code = portal.post('/api/auth/request-code', json={'phone': phone}).json()
        csrf = portal.post('/api/auth/verify', json={'challenge_id': code['challenge_id'],
                                                     'code': code['test_outbox_code']}).json()['csrf']
        r = portal.post(f'/api/cases/{case_id}/uploads', data={'upload_id': uuid.uuid4().hex},
                        files={'file': (name, he_bytes(name), mime_of(name))}, headers={'X-CSRF-Token': csrf})
        assert r.status_code == 200, r.text
        return r.json()['receipt_id']


def deliver_everywhere(app, client, mailbox):
    """The same synthetic documents through every channel; returns {label: document id}."""
    ids = {}
    ids['portal provident'] = portal_upload(app, 'demo-dana-2025', '050-0000003', 'provident-dana-2025.pdf')
    ids['paper pension'] = upload(client, 'pension-noam-2025.pdf', 'paper')
    ids['manual email life insurance'] = upload(client, 'life-insurance-dana-2025.pdf', 'email')
    ids['manual whatsapp 106'] = upload(client, '106-maya-2025.pdf', 'whatsapp')
    ids['manual whatsapp reserve duty'] = upload(client, 'btl-reserve-noam-2025.pdf', 'whatsapp')
    saved = client.post('/api/intake/email-file', data={'upload_id': 'eml'},
                        files={'file': ('m.eml', eml('867-maya-2025.pdf'), 'message/rfc822')})
    ids['saved eml 867'] = saved.json()['documents'][0]['document']['id']
    mailbox.add(eml('receipt-noam-2025.pdf'))
    mail.poll(app.state.factory, app.state.settings)
    meta = FakeMeta()
    meta.add('700000000000001', he_bytes('106-noam-2025-visual.pdf'), 'application/pdf')
    meta.add('700000000000002', he_bytes('btl-maternity-maya-2025.pdf'), 'application/pdf')
    meta.add('700000000000003', he_bytes('irrelevant-flyer.pdf'), 'application/pdf')
    post_event(client, event(media_message('700000000000001', sender='972500000002', filename='w106.pdf'),
                             media_message('700000000000002', sender='972500000001', filename='wbtl.pdf'),
                             media_message('700000000000003', sender='972500009999', filename='wflyer.pdf')))
    with meta.client() as http:
        while wa_connector.fetch_pending(app.state.factory, app.state.settings, client=http):
            pass
    process(client)
    with app.state.factory() as db:
        from app.db import Document
        for doc in db.query(Document).all():
            label = {'receipt-noam-2025.pdf': 'imap receipt', 'w106.pdf': 'connector whatsapp 106',
                     'wbtl.pdf': 'connector whatsapp maternity', 'wflyer.pdf': 'connector whatsapp flyer'}
            if doc.filename in label:
                ids[label[doc.filename]] = doc.id
    return ids


def external_calls(log):
    return [entry[1] for entry in log if entry[0] == 'external']


def assert_every_call_was_allowed_first(log):
    allowed = set()
    for entry in log:
        if entry[0] == 'route' and entry[2]:
            allowed.add(entry[1])
        if entry[0] == 'external':
            assert entry[1] in allowed, 'external call before the gate allowed it'


def test_gate_open_on_every_channel(tmp_path, monkeypatch, mailbox):
    app, log = gated_app(tmp_path, monkeypatch)
    client = staff_client(app)
    ids = deliver_everywhere(app, client, mailbox)
    assert len(ids) == 10
    routes = {label: detail(client, doc_id)['analysis']['route'] for label, doc_id in ids.items()}
    allowed = {label for label, route in routes.items() if route['external']}
    assert allowed == {'portal provident', 'paper pension', 'manual email life insurance',
                       'manual whatsapp reserve duty', 'saved eml 867', 'imap receipt',
                       'connector whatsapp maternity'}
    assert routes['manual whatsapp 106']['reason'] == 'whatsapp_restricted'
    assert routes['connector whatsapp 106']['reason'] == 'whatsapp_restricted'
    assert routes['connector whatsapp flyer']['reason'] == 'whatsapp_restricted'
    called = external_calls(log)
    shas = {label: detail(client, doc_id)['sha256'] for label, doc_id in ids.items()}
    assert sorted(called) == sorted(shas[label] for label in allowed)
    assert_every_call_was_allowed_first(log)
    for label, doc_id in ids.items():
        doc = detail(client, doc_id)
        processed = [h for h in doc['history'] if h['action'] == 'document_processed'][0]
        assert processed['details']['external_called'] is (label in allowed)
        assert processed['details']['route'] == doc['analysis']['route']


def test_identity_documents_never_leave_on_any_channel(tmp_path, monkeypatch, mailbox):
    from app import analysis
    app, log = gated_app(tmp_path, monkeypatch)
    real = analysis.analyze

    def as_identity_card(data, mime, filename='', settings=None):
        result = real(data, mime, filename, settings)
        result.kind = 'id'
        return result

    app.state.runtime.analyzer = as_identity_card
    client = staff_client(app)
    ids = deliver_everywhere(app, client, mailbox)
    assert external_calls(log) == []
    reasons = {detail(client, doc_id)['analysis']['route']['reason'] for doc_id in ids.values()}
    assert reasons == {'identity_document', 'whatsapp_restricted'}


@pytest.mark.parametrize('overrides', [
    {'provider_privacy_approved': 'no'},
    {'anthropic_api_key': ''},
    {'claude_model': ''},
    {'external_extractor': 'none'},
    {'external_channels': frozenset()},
])
def test_gate_closed_means_no_call_on_any_channel(tmp_path, monkeypatch, mailbox, overrides):
    app, log = gated_app(tmp_path, monkeypatch, **overrides)
    client = staff_client(app)
    ids = deliver_everywhere(app, client, mailbox)
    assert external_calls(log) == []
    for doc_id in ids.values():
        assert detail(client, doc_id)['analysis']['route']['external'] is False


def test_only_the_listed_channels_may_go_out(tmp_path, monkeypatch, mailbox):
    app, log = gated_app(tmp_path, monkeypatch, channels=frozenset({'paper'}))
    client = staff_client(app)
    ids = deliver_everywhere(app, client, mailbox)
    shas = {label: detail(client, doc_id)['sha256'] for label, doc_id in ids.items()}
    assert external_calls(log) == [shas['paper pension']]
    assert_every_call_was_allowed_first(log)


def test_the_real_adapter_is_reached_only_through_the_gate(tmp_path, monkeypatch):
    """The Claude adapter itself, over a mock transport: requests only for allowed documents."""
    app, log = gated_app(tmp_path, monkeypatch, channels=frozenset({'paper'}))
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        answer = Proposal(kind='pension', year=2025, pages_covered=[1], provider='claude').model_dump_json()
        return httpx.Response(200, json={'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': answer}]})

    app.state.runtime.external = ClaudeExtractor('synthetic-api-key', 'synthetic-model', True,
                                                 transport=httpx.MockTransport(handler))
    client = staff_client(app)
    allowed = upload(client, 'pension-noam-2025.pdf', 'paper')
    refused = upload(client, '106-maya-2025.pdf', 'whatsapp')
    process(client)
    assert len(sent) == 1
    assert detail(client, allowed)['analysis']['external'] == {'called': True, 'ok': True}
    assert 'external' not in detail(client, refused)['analysis']


def deliver_unclassified(app, client, mailbox):
    """The irrelevant flyer (no kind found locally) through every non-WhatsApp channel."""
    ids = {'portal': portal_upload(app, 'demo-dana-2025', '050-0000003', 'irrelevant-flyer.pdf'),
           'paper': upload(client, 'email-signature.png', 'paper'),
           'manual email': upload(client, 'car-insurance-ambiguous-dana.pdf', 'email')}
    saved = client.post('/api/intake/email-file', data={'upload_id': 'eml-u'},
                        files={'file': ('m.eml', eml('vehicle-license-dana.pdf'), 'message/rfc822')})
    ids['saved eml'] = saved.json()['documents'][0]['document']['id']
    process(client)
    return ids


def test_unclassified_documents_stay_local_by_default(tmp_path, monkeypatch, mailbox):
    app, log = gated_app(tmp_path, monkeypatch)
    client = staff_client(app)
    ids = deliver_unclassified(app, client, mailbox)
    classified = {detail(client, d)['sha256'] for d in ids.values() if detail(client, d)['analysis'].get('kind')}
    assert set(external_calls(log)) == classified          # only what the local reader recognised
    for label, doc_id in ids.items():
        doc = detail(client, doc_id)
        if doc['analysis'].get('kind') is None:
            assert doc['analysis']['route'] == {'external': False, 'reason': 'unclassified_not_allowed'}, label
    assert sum(detail(client, d)['analysis']['route']['reason'] == 'unclassified_not_allowed' for d in ids.values()) >= 3


def test_unclassified_documents_go_out_only_when_the_owner_opts_in(tmp_path, monkeypatch, mailbox):
    app, log = gated_app(tmp_path, monkeypatch, external_allow_unclassified=True)
    client = staff_client(app)
    ids = deliver_unclassified(app, client, mailbox)
    unclassified = [detail(client, d) for d in ids.values()]
    unclassified = [d for d in unclassified if d['analysis'].get('kind') is None]
    assert unclassified and all(d['analysis']['route']['external'] for d in unclassified)
    assert set(external_calls(log)) >= {d['sha256'] for d in unclassified}
    assert_every_call_was_allowed_first(log)
