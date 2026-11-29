"""Spec §13 item 5 with the real analysis engine: a saved .eml, a fake IMAP mailbox and a signed
WhatsApp event with mocked Graph media all deliver into the same inbox; failures are visible.
"""
from email import policy
from email.message import EmailMessage
import imaplib
import uuid

import pytest
from fastapi import HTTPException

from app import malware
from app.connectors import email as mail
from app.connectors import whatsapp as wa_connector
from e2e_support import (MAYA, MAYA_EMPLOYER, add_requirement, assign, detail, he_bytes, make_app, mime_of,
                         misfiled, process, staff_client)
from test_email_poll import FakeIMAP, Mailbox
from test_whatsapp_support import (ACCESS_TOKEN, APP_SECRET, GRAPH_VERSION, PHONE_NUMBER_ID, VERIFY_TOKEN,
                                   FakeMeta, event, media_message, post_event)

IMAP_PASSWORD = 'synthetic-imap-password-1'
DANA_PHONE = '972500000003'          # seeded authorised contact of demo-dana
MAYA_PHONE = '972500000001'          # seeded authorised contact of demo-maya
STRANGER = '972500009999'


def hebrew_message(*names, sender='Maya <demo-maya@example.invalid>', subject='מסמכים לשנת 2025'):
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = sender
    msg['Subject'] = subject
    msg['Message-ID'] = f'<{uuid.uuid4().hex}@example.invalid>'
    msg.set_content('מצורפים המסמכים, תודה')
    for name in names:
        maintype, subtype = mime_of(name).split('/')
        msg.add_attachment(he_bytes(name), maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes()


@pytest.fixture
def mailbox(monkeypatch):
    box = Mailbox()
    box.password = IMAP_PASSWORD
    monkeypatch.setattr(imaplib, 'IMAP4_SSL', type('E2EFakeIMAP', (FakeIMAP,), {'box': box}))
    return box


@pytest.fixture
def office(tmp_path, mailbox):
    app = make_app(tmp_path, imap_host='imap.example.invalid', imap_user='intake@example.invalid',
                   imap_password=IMAP_PASSWORD, webhook_secret=APP_SECRET, whatsapp_verify_token=VERIFY_TOKEN,
                   whatsapp_access_token=ACCESS_TOKEN, whatsapp_phone_number_id=PHONE_NUMBER_ID,
                   whatsapp_graph_version=GRAPH_VERSION)
    client = staff_client(app)
    yield app, client
    client.__exit__(None, None, None)


def inbox(client, tab='todo'):
    r = client.get('/api/inbox', params={'tab': tab})
    assert r.status_code == 200
    return r.json()


def poll(app):
    return mail.poll(app.state.factory, app.state.settings)


# ---------------------------------------------------------------- email: saved .eml and IMAP, one inbox

def test_saved_eml_and_imap_mailbox_deliver_into_the_same_inbox(office, mailbox):
    app, client = office
    add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    saved = client.post('/api/intake/email-file', data={'upload_id': 'eml-1'},
                        files={'file': ('mail.eml', hebrew_message('106-maya-2025.pdf'), 'message/rfc822')})
    assert saved.status_code == 200, saved.text
    assert saved.json()['message']['subject'] == 'מסמכים לשנת 2025'
    mailbox.add(hebrew_message('867-joint-maya-noam-2025.pdf', 'email-signature.png',
                               sender='Unknown <someone@example.invalid>'))
    assert poll(app) is True
    assert process(client) == 2
    review = inbox(client, 'review')['items']
    todo = inbox(client, 'todo')['items']
    by_name = {item['filename']: item for item in review + todo}
    filed = by_name['106-maya-2025.pdf']
    assert filed['status'] == 'review' and filed['channel'] == 'email' and filed['entry'] == 'manual'
    assert filed['client']['id'] == 'demo-maya' and filed['meta']['subject'] == 'מסמכים לשנת 2025'
    joint = by_name['867-joint-maya-noam-2025.pdf']
    assert joint['channel'] == 'email' and joint['entry'] == 'connector' and joint['source'] == 'email'
    assert joint['status'] == 'needs_matching' and joint['suggestion']['action'] == 'choose_client'
    assert 'email-signature.png' not in by_name                      # a signature logo is quietly skipped
    assert mailbox.flags[1] == {'\\Seen'}
    assert misfiled(app) == []


def test_a_mail_from_an_authorised_contact_files_only_what_the_document_names(office, mailbox):
    """The From header can be forged: Dana's provident certificate sent from Maya's address."""
    app, client = office
    with app.state.factory() as db:
        from app.db import Contact
        db.get(Contact, 'demo-maya-contact').email = 'demo-maya@example.invalid'
        db.commit()
    mailbox.add(hebrew_message('provident-dana-2025.pdf', sender='demo-maya@example.invalid'))
    poll(app)
    process(client)
    item = inbox(client)['items'][0]
    assert item['status'] == 'needs_matching' and item['client'] is None
    assert misfiled(app) == []


def test_email_failures_are_visible(office, mailbox):
    app, client = office
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = 'someone@example.invalid'
    msg['Subject'] = 'Word only'
    msg['Message-ID'] = '<word-only@example.invalid>'
    msg.set_content('attached')
    msg.add_attachment(b'PK\x03\x04 synthetic docx', maintype='application',
                       subtype='vnd.openxmlformats-officedocument.wordprocessingml.document', filename='a.docx')
    mailbox.add(msg.as_bytes())
    poll(app)
    problems = inbox(client)['problems']
    assert len(problems) == 1 and problems[0]['channel'] == 'email'
    assert problems[0]['status'] == 'non_document' and 'a.docx' in problems[0]['detail']


def test_an_attachment_the_scanner_rejects_is_reported_as_skipped(office, monkeypatch):
    app, client = office

    def scan(data, settings):
        if data == he_bytes('provident-dana-2025.pdf'):
            raise HTTPException(422, malware.INFECTED_MESSAGE)

    monkeypatch.setattr(malware, 'scan', scan)
    r = client.post('/api/intake/email-file', data={'upload_id': 'eml-v'},
                    files={'file': ('m.eml', hebrew_message('provident-dana-2025.pdf', '106-maya-2025.pdf'),
                                    'message/rfc822')})
    assert r.status_code == 200, r.text
    assert [d['document']['filename'] for d in r.json()['documents']] == ['106-maya-2025.pdf']
    assert r.json()['skipped'] == [{'filename': 'provident-dana-2025.pdf', 'reason': 'malware',
                                    'detail': malware.INFECTED_MESSAGE}]
    assert any(p['status'] == 'failed' for p in inbox(client)['problems'])


def test_an_unavailable_scanner_keeps_the_message_for_later(office, mailbox, monkeypatch):
    app, client = office
    real_scan = malware.scan

    def down(data, settings):
        raise HTTPException(503, malware.UNAVAILABLE_MESSAGE)

    monkeypatch.setattr(malware, 'scan', down)
    r = client.post('/api/intake/email-file', data={'upload_id': 'eml-d'},
                    files={'file': ('m.eml', hebrew_message('106-maya-2025.pdf'), 'message/rfc822')})
    assert r.status_code == 503 and r.json()['detail']['code'] == 'scanner_unavailable'
    mailbox.add(hebrew_message('106-maya-2025.pdf'))
    for _ in range(4):   # more than the give-up count: the scanner, not the mail, is at fault
        assert poll(app) is False
        with app.state.factory() as db:
            from app.db import ConnectorState
            row = db.get(ConnectorState, mail.state_key(app.state.settings))
            row.value = {**row.value, 'next_attempt_at': 0}
            db.commit()
    assert mailbox.flags[1] == set()
    assert inbox(client)['items'] == [] and inbox(client)['problems'] == []
    monkeypatch.setattr(malware, 'scan', real_scan)
    assert poll(app) is True
    assert mailbox.flags[1] == {'\\Seen'}


# ---------------------------------------------------------------- WhatsApp: signed event + mocked Graph

def whatsapp_round(app, client, meta, *messages):
    assert post_event(client, event(*messages)).status_code == 200
    with meta.client() as http:
        while wa_connector.fetch_pending(app.state.factory, app.state.settings, client=http):
            pass
    process(client)


def test_whatsapp_authorised_provident_is_filed_106_restricted_stranger_suggestion(office):
    app, client = office
    meta = FakeMeta()
    meta.add('600000000000001', he_bytes('provident-dana-2025.pdf'), 'application/pdf')
    meta.add('600000000000002', he_bytes('106-maya-2025.pdf'), 'application/pdf')
    meta.add('600000000000003', he_bytes('pension-noam-2025.pdf'), 'application/pdf')
    whatsapp_round(app, client, meta,
                   media_message('600000000000001', sender=DANA_PHONE, filename='gemel.pdf'),
                   media_message('600000000000002', sender=MAYA_PHONE, filename='106.pdf'),
                   media_message('600000000000003', sender=STRANGER, filename='pension.pdf'))
    items = {i['filename']: i for i in inbox(client, 'todo')['items'] + inbox(client, 'review')['items']}
    provident = items['gemel.pdf']
    assert provident['status'] == 'review' and provident['client']['id'] == 'demo-dana'
    assert provident['channel'] == 'whatsapp' and provident['entry'] == 'connector'
    restricted = items['106.pdf']
    assert restricted['status'] == 'restricted' and restricted['case_id'] is None
    assert restricted['suggestion']['client']['id'] == 'demo-maya'
    stranger = items['pension.pdf']
    assert stranger['status'] == 'needs_matching' and stranger['case_id'] is None
    assert stranger['suggestion']['client']['id'] == 'demo-noam'     # named in the document: suggestion only
    assert stranger['sender'] == STRANGER
    assert {r.url.host for r in meta.requests} <= {'graph.facebook.com', 'lookaside.fbsbx.com'}
    # One action files the restricted 106 once staff have looked at it.
    slot = add_requirement(client, 'demo-maya-2025', '106', MAYA, MAYA_EMPLOYER)
    r = assign(client, detail(client, restricted['id']), requirement_id=slot['id'])
    assert r.status_code == 200, r.text
    assert r.json()['document']['status'] == 'review'
    assert misfiled(app) == []


def test_whatsapp_download_failures_are_visible(office):
    app, client = office
    meta = FakeMeta()
    meta.add('600000000000009', he_bytes('106-maya-2025.pdf'), 'application/pdf')
    meta.graph_status['600000000000009'] = [404]
    assert post_event(client, event(media_message('600000000000009', sender=MAYA_PHONE))).status_code == 200
    with meta.client() as http:
        wa_connector.fetch_pending(app.state.factory, app.state.settings, client=http)
    problems = inbox(client)['problems']
    assert len(problems) == 1 and problems[0]['channel'] == 'whatsapp' and problems[0]['status'] == 'failed'
