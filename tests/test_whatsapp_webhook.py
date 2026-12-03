"""The WhatsApp webhook: handshake, signature, message types, idempotency (spec §8.2)."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import ConnectorState, Intake
from app.main import create_app
from test_whatsapp_support import (APP_SECRET, AUTHORISED_PHONE, PHONE_NUMBER_ID, VERIFY_TOKEN, event,
                                   media_message, message, post_event, sign, staff, wa, whatsapp_settings)

__all__ = ['wa']


def intakes(app):
    with app.state.factory() as db:
        return list(db.scalars(select(Intake).order_by(Intake.created_at)))


def intake_count(app):
    with app.state.factory() as db:
        return db.scalar(select(func.count()).select_from(Intake))


# ---------------------------------------------------------------- handshake


def handshake(client, **params):
    query = {'hub.mode': 'subscribe', 'hub.challenge': '1158201444', 'hub.verify_token': VERIFY_TOKEN}
    query.update(params)
    return client.get('/api/whatsapp/webhook', params=query)


def test_handshake_echoes_the_challenge(wa):
    _, client = wa
    r = handshake(client)
    assert r.status_code == 200
    assert r.text == '1158201444'
    assert r.headers['content-type'].startswith('text/plain')


@pytest.mark.parametrize('params', [{'hub.verify_token': 'wrong-token'}, {'hub.verify_token': ''},
                                    {'hub.mode': 'unsubscribe'}, {'hub.mode': ''}])
def test_handshake_refuses_a_wrong_token_or_mode(wa, params):
    _, client = wa
    r = handshake(client, **params)
    assert r.status_code == 403
    assert '1158201444' not in r.text


def test_handshake_refuses_when_no_verify_token_is_configured(tmp_path):
    app = create_app(whatsapp_settings(tmp_path, whatsapp_verify_token=''))
    with TestClient(app) as client:
        assert handshake(client, **{'hub.verify_token': ''}).status_code == 403


# ---------------------------------------------------------------- signature


def test_a_good_signature_is_accepted(wa):
    app, client = wa
    r = post_event(client, event(media_message('300000000000001')))
    assert r.status_code == 200
    assert r.json() == {'received': True, 'files_stored': False}
    assert intake_count(app) == 1


def test_a_bad_or_missing_signature_is_refused(wa):
    app, client = wa
    raw = json.dumps(event(media_message('300000000000001'))).encode()
    missing = client.post('/api/whatsapp/webhook', content=raw)
    wrong_secret = client.post('/api/whatsapp/webhook', content=raw,
                               headers={'X-Hub-Signature-256': sign(raw, 'another-secret')})
    garbage = client.post('/api/whatsapp/webhook', content=raw, headers={'X-Hub-Signature-256': 'sha256=zz'})
    bare_hex = client.post('/api/whatsapp/webhook', content=raw,
                           headers={'X-Hub-Signature-256': sign(raw)[len('sha256='):]})
    assert [missing.status_code, wrong_secret.status_code, garbage.status_code, bare_hex.status_code] == [403] * 4
    assert intake_count(app) == 0


def test_the_signature_covers_the_raw_bytes_not_the_json(wa):
    """Re-serialising the same JSON (other spacing) breaks the signature."""
    app, client = wa
    payload = event(media_message('300000000000001'))
    signed = json.dumps(payload).encode()
    reserialised = json.dumps(payload, separators=(',', ':')).encode()
    assert signed != reserialised
    r = client.post('/api/whatsapp/webhook', content=reserialised, headers={'X-Hub-Signature-256': sign(signed)})
    assert r.status_code == 403
    assert intake_count(app) == 0


def test_staging_without_app_secret_answers_503(tmp_path, monkeypatch):
    import os
    url = os.getenv('DATABASE_URL') or 'sqlite:///' + str(tmp_path / 'staging.sqlite')
    settings = whatsapp_settings(tmp_path, environment='staging', webhook_secret='', secret='s' * 40,
                                 database_url=url, allow_sqlite=True, public_url='http://localhost:8141')
    app = create_app(settings)
    with TestClient(app) as client:
        raw = json.dumps(event(media_message('300000000000001'))).encode()
        r = client.post('/api/whatsapp/webhook', content=raw, headers={'X-Hub-Signature-256': sign(raw)})
        assert r.status_code == 503
        assert r.json()['detail']['code'] == 'not_configured'
        # A secret derived from the session key is never used outside test.
        assert app.state.settings.webhook_secret == ''


def test_signed_body_that_is_not_json_still_gets_200(wa):
    app, client = wa
    raw = b'not json at all'
    r = client.post('/api/whatsapp/webhook', content=raw, headers={'X-Hub-Signature-256': sign(raw)})
    assert r.status_code == 200
    assert intake_count(app) == 0


# ---------------------------------------------------------------- message types


def test_document_message_becomes_awaiting_media_with_the_full_payload(wa):
    app, client = wa
    contacts = [{'profile': {'name': 'לקוחה לדוגמה'}, 'wa_id': AUTHORISED_PHONE}]
    item = media_message('300000000000001', caption='טופס 106 לשנת 2025', sha256='c2hhMjU2LXN5bnRoZXRpYw==',
                         url='https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=300000000000001')
    assert post_event(client, event(item, contacts=contacts)).status_code == 200
    [row] = intakes(app)
    assert row.status == 'awaiting_media'
    assert row.key == 'wa:' + PHONE_NUMBER_ID + ':wamid.300000000000001'
    assert row.message_id == 'wamid.300000000000001'
    assert row.sender == AUTHORISED_PHONE
    expected = {'media_id': '300000000000001', 'mime_type': 'application/pdf', 'filename': '106.pdf',
                'caption': 'טופס 106 לשנת 2025', 'sender': AUTHORISED_PHONE, 'sender_name': 'לקוחה לדוגמה',
                'timestamp': 1764400000}
    assert expected.items() <= row.payload.items()
    assert row.payload['sha256'] == 'c2hhMjU2LXN5bnRoZXRpYw=='
    assert row.document_id is None


def test_image_message_becomes_awaiting_media(wa):
    app, client = wa
    post_event(client, event(media_message('300000000000002', kind='image', mime='image/jpeg', caption='קבלה')))
    [row] = intakes(app)
    assert row.status == 'awaiting_media'
    assert row.payload['mime_type'] == 'image/jpeg'
    assert row.payload['filename'] == ''
    assert row.payload['caption'] == 'קבלה'


NON_DOCUMENTS = [
    ('text', {'body': 'שלום, מצורף קישור https://example.invalid/106.pdf'}, 'קישורים'),
    ('audio', {'id': '400000000000001', 'mime_type': 'audio/ogg'}, 'קולית'),
    ('video', {'id': '400000000000002', 'mime_type': 'video/mp4'}, 'סרטון'),
    ('sticker', {'id': '400000000000003', 'mime_type': 'image/webp'}, 'מדבקה'),
    ('location', {'latitude': 32.0, 'longitude': 34.7}, 'מיקום'),
    ('contacts', {}, 'איש קשר'),
    ('interactive', {'type': 'button_reply'}, 'כפתור'),
    ('button', {'text': 'כן'}, 'כפתור'),
    ('unsupported', {'type': 'edit'}, 'אינו נתמך'),
    ('some_future_type', {}, 'שאינה קובץ'),
]


@pytest.mark.parametrize('kind,body,words', NON_DOCUMENTS)
def test_other_message_types_become_non_document_with_a_hebrew_reason(wa, kind, body, words):
    app, client = wa
    item = message(kind, message_id='wamid.' + kind, **body)
    if kind == 'text':
        item['text'] = body
    post_event(client, event(item))
    [row] = intakes(app)
    assert row.status == 'non_document'
    assert words in row.error
    assert row.payload.get('media_id') is None


def test_text_message_body_and_links_are_not_stored(wa):
    app, client = wa
    item = message('text', message_id='wamid.text-link')
    item['text'] = {'body': 'https://example.invalid/secret-document.pdf'}
    post_event(client, event(item))
    [row] = intakes(app)
    assert 'example.invalid' not in json.dumps(row.payload)
    assert 'example.invalid' not in row.error


def test_reactions_are_recorded_as_ignored_and_not_shown_as_problems(wa):
    app, client = wa
    item = message('reaction', message_id='wamid.reaction', message_id_reacted='x', emoji='👍')
    post_event(client, event(item))
    [row] = intakes(app)
    assert row.status == 'ignored'
    staff(client)
    assert client.get('/api/inbox').json()['problems'] == []


def test_media_message_without_a_valid_id_is_non_document(wa):
    app, client = wa
    post_event(client, event(media_message('../../me?x=1', message_id='wamid.bad-id')))
    [row] = intakes(app)
    assert row.status == 'non_document'
    assert 'מזהה קובץ' in row.error


def test_status_callbacks_errors_and_unknown_fields_are_ignored(wa):
    app, client = wa
    statuses = [{'id': 'wamid.out-1', 'status': 'delivered', 'timestamp': '1764400001',
                 'recipient_id': AUTHORISED_PHONE}]
    assert post_event(client, event(statuses=statuses)).status_code == 200
    other_field = event(media_message('300000000000003'), field='account_update')
    assert post_event(client, other_field).status_code == 200
    errors_only = event()
    errors_only['entry'][0]['changes'][0]['value']['errors'] = [{'code': 131000, 'title': 'synthetic'}]
    assert post_event(client, errors_only).status_code == 200
    odd_shapes = {'entry': [{'changes': 'not a list'}, 'nonsense', {'changes': [{'value': []}]}]}
    assert post_event(client, odd_shapes).status_code == 200
    assert intake_count(app) == 0


def test_inbox_shows_a_non_document_reason_in_hebrew(wa):
    app, client = wa
    item = message('text', message_id='wamid.text-1')
    item['text'] = {'body': 'שלום'}
    post_event(client, event(item))
    staff(client)
    problems = client.get('/api/inbox').json()['problems']
    assert len(problems) == 1
    assert problems[0]['channel'] == 'whatsapp'
    assert problems[0]['status'] == 'non_document'
    assert 'הודעת טקסט' in problems[0]['detail']


# ---------------------------------------------------------------- idempotency and filtering


def test_duplicate_deliveries_store_one_row(wa):
    app, client = wa
    payload = event(media_message('300000000000001'))
    for _ in range(3):
        assert post_event(client, payload).status_code == 200
    double = event(media_message('300000000000001'), media_message('300000000000001'))
    assert post_event(client, double).status_code == 200
    assert intake_count(app) == 1


def test_out_of_order_deliveries_are_harmless(wa):
    app, client = wa
    first = media_message('300000000000001', message_id='wamid.first')
    second = media_message('300000000000002', message_id='wamid.second')
    status = [{'id': 'wamid.first', 'status': 'read', 'timestamp': '1764400009'}]
    post_event(client, event(statuses=status))
    post_event(client, event(second))
    post_event(client, event(first))
    post_event(client, event(second, first))
    rows = intakes(app)
    assert sorted(r.message_id for r in rows) == ['wamid.first', 'wamid.second']
    assert {r.status for r in rows} == {'awaiting_media'}


def test_events_for_another_phone_number_id_are_ignored(wa):
    app, client = wa
    r = post_event(client, event(media_message('300000000000001'), phone_number_id='999999999999999'))
    assert r.status_code == 200
    assert intake_count(app) == 0


def test_without_a_configured_number_every_number_is_accepted(tmp_path):
    app = create_app(whatsapp_settings(tmp_path, whatsapp_phone_number_id=''))
    with TestClient(app) as client:
        post_event(client, event(media_message('300000000000001'), phone_number_id='555'))
        assert intake_count(app) == 1


def test_valid_delivery_updates_last_event_at(wa):
    app, client = wa
    post_event(client, event(statuses=[]))
    with app.state.factory() as db:
        state = db.get(ConnectorState, 'whatsapp')
        assert state is not None
        assert state.value['last_event_at'] > 0


def test_invalid_signature_does_not_touch_connector_state(wa):
    app, client = wa
    raw = json.dumps(event()).encode()
    client.post('/api/whatsapp/webhook', content=raw, headers={'X-Hub-Signature-256': sign(raw, 'nope')})
    with app.state.factory() as db:
        assert db.get(ConnectorState, 'whatsapp') is None


def test_app_secret_is_never_echoed(wa):
    _, client = wa
    r = post_event(client, event(media_message('300000000000001')))
    assert APP_SECRET not in r.text
