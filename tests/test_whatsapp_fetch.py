"""WhatsApp media retrieval: fetch_pending end to end, failures, back-off, concurrency (spec §8.2).

All network traffic goes to `FakeMeta` through httpx.MockTransport.
"""
import hashlib
import json
import logging
import threading
import time

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from app import malware
from app.connectors import whatsapp as connector
from app.db import Audit, ConnectorState, Document, Intake
from test_whatsapp_support import (ACCESS_TOKEN, AUTHORISED_PHONE, CASE, MEDIA_HOST, SECRETS, UNKNOWN_PHONE,
                                   FakeMeta, event, fixture_bytes, media_message, png_bytes, post_event,
                                   process_jobs, staff, wa)

__all__ = ['wa']

PDF_ID = '500000000000001'


@pytest.fixture
def meta():
    return FakeMeta()


def send(client, *messages):
    r = post_event(client, event(*messages))
    assert r.status_code == 200


def fetch(app, meta):
    with meta.client() as http:
        return connector.fetch_pending(app.state.factory, app.state.settings, client=http)


def the_intake(app, message_id=None):
    with app.state.factory() as db:
        query = select(Intake).where(Intake.key.startswith('wa:'))
        if message_id:
            query = query.where(Intake.message_id == message_id)
        return db.scalar(query)


def make_due(app):
    """Skip the back-off wait without sleeping."""
    with app.state.factory() as db:
        db.execute(update(Intake).where(Intake.status == 'awaiting_media').values(next_attempt_at=0))
        db.commit()


def document(app, document_id):
    with app.state.factory() as db:
        return db.get(Document, document_id)


def connector_state(app):
    with app.state.factory() as db:
        row = db.get(ConnectorState, 'whatsapp')
        return dict(row.value) if row else {}


# ---------------------------------------------------------------- the whole path


def test_pdf_from_an_authorised_sender_reaches_the_inbox_restricted_as_a_106(wa, meta):
    app, client = wa
    data = fixture_bytes('106.pdf')
    meta.add(PDF_ID, data, 'application/pdf')
    send(client, media_message(PDF_ID, caption='טופס 106'))
    assert fetch(app, meta) is True
    row = the_intake(app)
    assert row.status == 'stored'
    assert row.error == ''
    doc = document(app, row.document_id)
    assert (doc.source, doc.channel, doc.entry) == ('whatsapp', 'whatsapp', 'connector')
    assert doc.sender == AUTHORISED_PHONE
    assert doc.contact_id is not None
    assert doc.case_id is None
    assert doc.sha256 == hashlib.sha256(data).hexdigest()
    assert doc.meta['caption'] == 'טופס 106'
    assert doc.meta['message_id'] == 'wamid.' + PDF_ID
    process_jobs(client)
    doc = document(app, row.document_id)
    # A 106 that arrives on WhatsApp is never filed automatically (spec §6.4 restricted).
    assert doc.status == 'restricted'
    assert doc.requirement_id is None
    assert doc.assigned_by == ''
    staff(client)
    items = client.get('/api/inbox').json()['items']
    assert row.document_id in [item['id'] for item in items]


def test_graph_is_asked_with_the_phone_number_id_and_the_bearer_token(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    graph, download = meta.requests
    assert str(graph.url).startswith('https://graph.facebook.com/v99.0/' + PDF_ID)
    assert graph.url.params['phone_number_id'] == '100000000000001'
    assert graph.headers['authorization'] == 'Bearer ' + ACCESS_TOKEN
    assert download.url.host == MEDIA_HOST
    assert download.headers['authorization'] == 'Bearer ' + ACCESS_TOKEN


def test_authorised_sender_files_a_non_sensitive_document(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('provident.pdf'), 'application/pdf')
    send(client, media_message(PDF_ID, filename='provident.pdf'))
    fetch(app, meta)
    process_jobs(client)
    doc = document(app, the_intake(app).document_id)
    assert doc.status == 'review'
    assert doc.case_id == CASE
    assert doc.assigned_by == 'auto'


def test_unknown_sender_ends_as_a_suggestion_only(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('provident.pdf'), 'application/pdf')
    send(client, media_message(PDF_ID, filename='provident.pdf', sender=UNKNOWN_PHONE))
    fetch(app, meta)
    doc = document(app, the_intake(app).document_id)
    assert doc.contact_id is None
    process_jobs(client)
    doc = document(app, doc.id)
    assert doc.status == 'needs_matching'
    assert doc.case_id is None
    assert doc.requirement_id is None
    assert doc.assigned_by == ''
    assert doc.suggestion
    assert doc.suggestion['action'] in ('assign', 'add_requirement', 'open_case', 'choose_client', 'new_client')


def test_image_reaches_the_inbox(wa, meta):
    app, client = wa
    data = png_bytes()
    meta.add('500000000000002', data, 'image/png')
    send(client, media_message('500000000000002', kind='image', mime='image/png', caption='קבלה'))
    fetch(app, meta)
    row = the_intake(app)
    assert row.status == 'stored'
    doc = document(app, row.document_id)
    assert doc.mime == 'image/png'
    assert doc.filename.startswith('whatsapp-') and doc.filename.endswith('.png')
    process_jobs(client)
    staff(client)
    ids = [item['id'] for item in client.get('/api/inbox').json()['items']]
    assert doc.id in ids


def test_same_media_twice_is_a_duplicate_not_a_second_document(wa, meta):
    app, client = wa
    data = fixture_bytes('106.pdf')
    meta.add(PDF_ID, data, 'application/pdf')
    meta.add('500000000000009', data, 'application/pdf')
    send(client, media_message(PDF_ID, message_id='wamid.a'), media_message('500000000000009', message_id='wamid.b'))
    fetch(app, meta)
    fetch(app, meta)
    first = the_intake(app, 'wamid.a')
    second = the_intake(app, 'wamid.b')
    assert first.status == 'stored'
    assert second.status == 'duplicate'
    assert first.document_id == second.document_id


def test_nothing_is_fetched_when_not_configured(wa, meta):
    app, client = wa
    send(client, media_message(PDF_ID))
    app.state.settings.whatsapp_graph_version = ''
    assert fetch(app, meta) is False
    assert meta.requests == []
    assert the_intake(app).status == 'awaiting_media'


def test_nothing_to_do_returns_false(wa, meta):
    app, _ = wa
    assert fetch(app, meta) is False


# ---------------------------------------------------------------- URLs and hosts


def test_webhook_url_is_used_first_when_its_host_is_allowed(wa, meta):
    app, client = wa
    data = fixture_bytes('106.pdf')
    meta.add(PDF_ID, data, 'application/pdf')
    from test_whatsapp_support import b64_sha
    send(client, media_message(PDF_ID, url=meta.media_url(PDF_ID), sha256=b64_sha(data)))
    fetch(app, meta)
    assert meta.hosts() == [MEDIA_HOST]
    assert the_intake(app).status == 'stored'


def test_expired_webhook_url_falls_back_to_graph(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.download_status[PDF_ID] = [404]
    send(client, media_message(PDF_ID, url=meta.media_url(PDF_ID)))
    fetch(app, meta)
    assert meta.hosts() == [MEDIA_HOST, 'graph.facebook.com', MEDIA_HOST]
    assert the_intake(app).status == 'stored'


def test_webhook_url_on_another_host_is_never_fetched(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    send(client, media_message(PDF_ID, url='https://attacker.example/106.pdf'))
    fetch(app, meta)
    assert 'attacker.example' not in meta.hosts()
    assert the_intake(app).status == 'stored'


def test_expired_url_then_success_on_the_next_attempt(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.download_status[PDF_ID] = [404]
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    row = the_intake(app)
    assert row.status == 'awaiting_media'
    assert row.attempts == 1
    assert 'פג תוקף' in row.error
    make_due(app)
    fetch(app, meta)
    assert the_intake(app).status == 'stored'
    # The URL was requested again for the second attempt.
    assert meta.hosts() == ['graph.facebook.com', MEDIA_HOST, 'graph.facebook.com', MEDIA_HOST]


def test_graph_pointing_to_a_disallowed_host_is_not_followed(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.graph_body[PDF_ID] = {'url': 'https://lookaside.fbsbx.com.attacker.example/x?mid=' + PDF_ID}
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    assert meta.hosts() == ['graph.facebook.com']
    row = the_intake(app)
    assert row.status == 'awaiting_media'
    assert 'attacker.example' in row.error


@pytest.mark.parametrize('url', ['http://lookaside.fbsbx.com/x?mid=1', 'https://user:pw@lookaside.fbsbx.com/x',
                                 'https://lookaside.fbsbx.com:8443/x', 'ftp://lookaside.fbsbx.com/x',
                                 'https://evil-lookaside.fbsbx.com.example/x', 'not a url'])
def test_host_rules(url, wa):
    app, _ = wa
    assert connector.host_allowed(url, app.state.settings) is False


def test_dot_suffix_hosts_are_allowed(wa):
    app, _ = wa
    settings = app.state.settings
    assert connector.host_allowed('https://lookaside.fbsbx.com/x', settings)
    assert connector.host_allowed('https://cdn.lookaside.fbsbx.com/x', settings)
    settings.whatsapp_media_hosts = ('media.example',)
    assert not connector.host_allowed('https://lookaside.fbsbx.com/x', settings)
    assert connector.host_allowed('https://a.media.example/x', settings)


def test_redirect_to_another_host_is_not_followed(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.download_override[PDF_ID] = lambda request: httpx.Response(
        302, headers={'Location': 'https://attacker.example/steal'})
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    assert 'attacker.example' not in meta.hosts()
    row = the_intake(app)
    assert row.status == 'awaiting_media'
    assert 'attacker.example' in row.error


def test_redirect_within_allowed_hosts_is_followed(wa, meta):
    app, client = wa
    data = fixture_bytes('106.pdf')
    meta.add(PDF_ID, data, 'application/pdf')

    def answer(request):
        if request.url.path == '/final':
            return httpx.Response(200, content=data)
        return httpx.Response(302, headers={'Location': '/final?mid=' + PDF_ID})

    meta.download_override[PDF_ID] = answer
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    assert the_intake(app).status == 'stored'


# ---------------------------------------------------------------- rejected files


def test_unsupported_declared_type_fails_at_once_without_any_request(wa, meta):
    app, client = wa
    send(client, media_message(PDF_ID, mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                               filename='form.docx'))
    assert fetch(app, meta) is True
    assert meta.requests == []
    row = the_intake(app)
    assert row.status == 'failed'
    assert 'אינו נתמך' in row.error
    staff(client)
    [problem] = client.get('/api/inbox').json()['problems']
    assert problem['status'] == 'failed' and problem['reason'] == 'whatsapp_download_failed'
    assert 'PDF' in problem['detail']


def test_unsupported_type_reported_by_graph_is_not_downloaded(wa, meta):
    app, client = wa
    meta.add(PDF_ID, b'GIF89a', 'image/gif')
    send(client, media_message(PDF_ID, mime=''))
    fetch(app, meta)
    assert meta.hosts() == ['graph.facebook.com']
    assert the_intake(app).status == 'failed'


def test_declared_oversize_is_refused_without_download(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.graph_body[PDF_ID] = {'file_size': str(app.state.settings.max_bytes + 1)}
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    assert meta.hosts() == ['graph.facebook.com']
    row = the_intake(app)
    assert row.status == 'failed'
    assert 'גדול' in row.error


def test_oversize_body_is_cut_off_while_streaming(wa, meta):
    app, client = wa
    app.state.settings.max_bytes = 256 * 1024
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.graph_body[PDF_ID] = {'file_size': None, 'sha256': ''}
    produced = []

    def endless():
        for _ in range(100):
            produced.append(1)
            yield b'%' * 65536

    meta.download_override[PDF_ID] = lambda request: httpx.Response(200, content=endless())
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    row = the_intake(app)
    assert row.status == 'failed'
    assert 'גדול' in row.error
    assert len(produced) < 100
    with app.state.factory() as db:
        assert db.scalar(select(Document)) is None


def test_hash_mismatch_is_not_stored(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.graph_body[PDF_ID] = {'sha256': 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='}
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    row = the_intake(app)
    assert row.status == 'awaiting_media'
    assert 'חתימה' in row.error
    with app.state.factory() as db:
        assert db.scalar(select(Document)) is None


def test_hex_hash_is_accepted(wa, meta):
    app, client = wa
    data = fixture_bytes('106.pdf')
    meta.add(PDF_ID, data, 'application/pdf')
    meta.graph_body[PDF_ID] = {'sha256': hashlib.sha256(data).hexdigest()}
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    assert the_intake(app).status == 'stored'


def test_invalid_file_fails_with_the_pipeline_reason(wa, meta):
    app, client = wa
    meta.add(PDF_ID, b'%PDF-1.7 this is not really a pdf', 'application/pdf')
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    row = the_intake(app)
    assert row.status == 'failed'
    assert 'PDF' in row.error


def test_file_flagged_by_the_scanner_fails(wa, meta, monkeypatch):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')

    def flagged(data, settings, timeout=30.0):
        raise HTTPException(422, malware.INFECTED_MESSAGE)

    monkeypatch.setattr(malware, 'scan', flagged)
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    row = the_intake(app)
    assert row.status == 'failed'
    assert 'זדוני' in row.error


def test_scanner_unavailable_is_retried(wa, meta, monkeypatch):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')

    def unavailable(data, settings, timeout=30.0):
        raise HTTPException(503, malware.UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(malware, 'scan', unavailable)
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    assert the_intake(app).status == 'awaiting_media'


def test_media_gone_at_graph_fails_with_a_clear_reason(wa, meta):
    app, client = wa
    send(client, media_message(PDF_ID))
    fetch(app, meta)
    row = the_intake(app)
    assert row.status == 'failed'
    assert 'אינו זמין' in row.error


# ---------------------------------------------------------------- token and settings


def test_rejected_token_is_a_connector_error_and_keeps_the_attempts(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    app.state.settings.whatsapp_access_token = 'EAA-revoked-synthetic-token'
    send(client, media_message(PDF_ID))
    assert fetch(app, meta) is True
    row = the_intake(app)
    assert row.status == 'awaiting_media'
    assert row.attempts == 0
    staff(client)
    card = next(c for c in client.get('/api/connections').json() if c['id'] == 'whatsapp')
    assert card['state'] == 'error'
    # Clerks read a plain sentence; the connector's wording is in `technical` (admins only).
    assert card['last_error'] and 'the access token was rejected' in card['technical']['last_error']
    # Paused: no new request, no attempt used, however often the worker runs.
    make_due(app)
    for _ in range(5):
        assert fetch(app, meta) is False
    assert len(meta.requests) == 1
    assert the_intake(app).attempts == 0
    # A new token resumes at once and clears the error.
    app.state.settings.whatsapp_access_token = ACCESS_TOKEN
    assert fetch(app, meta) is True
    assert the_intake(app).status == 'stored'
    card = next(c for c in client.get('/api/connections').json() if c['id'] == 'whatsapp')
    assert card['state'] == 'connected'
    assert card['last_error'] is None


def test_a_malformed_graph_version_is_reported_and_nothing_is_fetched(wa, meta):
    app, client = wa
    send(client, media_message(PDF_ID))
    app.state.settings.whatsapp_graph_version = '23'
    assert fetch(app, meta) is False
    assert meta.requests == []
    assert 'WHATSAPP_GRAPH_VERSION' in connector_state(app)['last_error']


# ---------------------------------------------------------------- back-off


def test_back_off_schedule_and_final_visible_failure(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.graph_status[PDF_ID] = [500] * 10
    send(client, media_message(PDF_ID))
    delays = []
    for attempt in range(1, 6):
        before = time.time()
        assert fetch(app, meta) is True
        row = the_intake(app)
        assert row.attempts == attempt
        if attempt < 5:
            assert row.status == 'awaiting_media'
            delays.append(round(row.next_attempt_at - before))
            # Not due yet: nothing happens.
            assert fetch(app, meta) is False
            make_due(app)
    assert delays == [30, 120, 600, 3600]
    row = the_intake(app)
    assert row.status == 'failed'
    assert '5 ניסיונות' in row.error
    assert len(meta.requests) == 5
    make_due(app)
    assert fetch(app, meta) is False
    staff(client)
    [problem] = client.get('/api/inbox').json()['problems']
    assert problem['status'] == 'failed' and problem['reason'] == 'whatsapp_download_failed'
    assert 'נכשלה' in problem['detail']


def test_network_errors_are_transient(wa, meta):
    app, client = wa
    send(client, media_message(PDF_ID))

    def broken(request):
        raise httpx.ConnectError('synthetic outage')

    with httpx.Client(transport=httpx.MockTransport(broken)) as http:
        connector.fetch_pending(app.state.factory, app.state.settings, client=http)
    row = the_intake(app)
    assert row.status == 'awaiting_media'
    assert row.attempts == 1


def test_a_worker_that_died_mid_fetch_is_recovered_after_the_lease(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    send(client, media_message(PDF_ID))
    claim = connector._claim(app.state.factory, time.time())
    assert claim is not None
    # Held by the dead worker: nobody else may take it.
    assert fetch(app, meta) is False
    with app.state.factory() as db:
        db.execute(update(Intake).values(next_attempt_at=time.time() - 1))
        db.commit()
    assert fetch(app, meta) is True
    row = the_intake(app)
    assert row.status == 'stored'
    assert row.attempts == 2


def test_a_stale_lease_on_the_last_attempt_ends_as_failed(wa, meta):
    app, client = wa
    send(client, media_message(PDF_ID))
    with app.state.factory() as db:
        db.execute(update(Intake).values(status='fetching', attempts=5, next_attempt_at=time.time() - 1))
        db.commit()
    assert fetch(app, meta) is False
    assert meta.requests == []
    assert the_intake(app).status == 'failed'


# ---------------------------------------------------------------- concurrency


def test_two_workers_never_fetch_the_same_media(wa):
    app, client = wa
    meta = FakeMeta()
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    send(client, media_message(PDF_ID))
    barrier = threading.Barrier(2)
    results = []
    errors = []

    def worker():
        try:
            barrier.wait(timeout=10)
            results.append(fetch(app, meta))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert sorted(results) == [False, True]
    assert [h for h in meta.hosts() if h == 'graph.facebook.com'] == ['graph.facebook.com']
    assert the_intake(app).status == 'stored'


def test_claim_is_a_compare_and_set(wa):
    """A row changed between read and update is not taken."""
    app, client = wa
    send(client, media_message(PDF_ID))
    first = connector._claim(app.state.factory, time.time())
    second = connector._claim(app.state.factory, time.time())
    assert first is not None
    assert second is None


# ---------------------------------------------------------------- status card


def test_status_counts_and_states(wa, meta):
    app, client = wa
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    send(client, media_message(PDF_ID, message_id='wamid.ok'),
         media_message('500000000000003', message_id='wamid.docx', mime='application/msword'),
         media_message('500000000000004', message_id='wamid.wait'))
    fetch(app, meta)
    fetch(app, meta)
    with app.state.factory() as db:
        result = connector.status(db, app.state.settings)
    assert result['state'] == 'connected'
    assert result['counts'] == {'today': 3, 'week': 3, 'pending': 1, 'failed': 1}
    assert result['last_event_at'] > 0
    staff(client)
    card = next(c for c in client.get('/api/connections').json() if c['id'] == 'whatsapp')
    # Fix round 2 (V16): the card counts documents (one was downloaded), not messages.
    assert card['counts']['today'] == 1 and card['counts']['pending'] == 2
    assert card['counts']['failed'] == 1
    assert card['last_success_at'] == result['last_event_at']


def test_status_is_manual_only_without_configuration(wa):
    app, _ = wa
    app.state.settings.whatsapp_access_token = ''
    with app.state.factory() as db:
        result = connector.status(db, app.state.settings)
    assert result['state'] == 'manual_only'
    assert set(result['counts']) == {'today', 'week', 'pending', 'failed'}


def test_status_is_error_without_app_secret(wa):
    app, _ = wa
    app.state.settings.webhook_secret = ''
    with app.state.factory() as db:
        result = connector.status(db, app.state.settings)
    assert result['state'] == 'error'
    assert 'WHATSAPP_APP_SECRET' in result['last_error']


# ---------------------------------------------------------------- secrets


def test_tokens_never_appear_in_errors_logs_rows_or_responses(wa, caplog):
    app, client = wa
    caplog.set_level(logging.DEBUG)
    meta = FakeMeta()
    meta.add(PDF_ID, fixture_bytes('106.pdf'), 'application/pdf')
    meta.add('500000000000005', fixture_bytes('provident.pdf'), 'application/pdf')
    meta.graph_status['500000000000006'] = [500]
    meta.download_status['500000000000005'] = [404]
    send(client, media_message(PDF_ID, message_id='wamid.1'),
         media_message('500000000000005', message_id='wamid.2', url=meta.media_url('500000000000005')),
         media_message('500000000000006', message_id='wamid.3'),
         media_message('500000000000007', message_id='wamid.4', mime='video/mp4'))
    for _ in range(4):
        fetch(app, meta)

    def broken(request):
        raise httpx.ConnectError('Bearer ' + ACCESS_TOKEN)

    make_due(app)
    with httpx.Client(transport=httpx.MockTransport(broken)) as http:
        connector.fetch_pending(app.state.factory, app.state.settings, client=http)
    app.state.settings.whatsapp_access_token = 'EAA-another-synthetic-token'
    make_due(app)
    fetch(app, meta)
    app.state.settings.whatsapp_access_token = ACCESS_TOKEN
    process_jobs(client)
    staff(client)
    responses = [client.get('/api/inbox').text, client.get('/api/connections').text,
                 client.get('/api/documents').text, client.get('/api/config').text]
    with app.state.factory() as db:
        rows = [json.dumps({'key': r.key, 'payload': r.payload, 'error': r.error, 'sender': r.sender},
                           ensure_ascii=False) for r in db.scalars(select(Intake))]
        rows += [json.dumps(r.value) for r in db.scalars(select(ConnectorState))]
        rows += [json.dumps(r.details, ensure_ascii=False) for r in db.scalars(select(Audit))]
        rows += [json.dumps({'meta': d.meta, 'analysis': d.analysis}, ensure_ascii=False)
                 for d in db.scalars(select(Document))]
    haystack = '\n'.join(responses + rows + [caplog.text, repr(app.state.settings)])
    for secret in SECRETS + ('EAA-another-synthetic-token',):
        assert secret not in haystack
