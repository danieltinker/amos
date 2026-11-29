"""WhatsApp Business webhook (spec §8.2): Meta's handshake and signed event deliveries.

The POST handler only records what arrived and answers quickly, so Meta does not retry.
It never downloads anything, never reads links in message text and never replies:

- `document` and `image` messages become an Intake `awaiting_media` holding
  `{media_id, mime_type, filename, caption, sender, sender_name, timestamp}` (plus Meta's
  `sha256` and short-lived `url`); the worker downloads them later
  (app/connectors/whatsapp.py);
- other message types become `non_document` with a plain Hebrew reason for the inbox;
  reactions and system notices are recorded as `ignored`;
- status callbacks (`statuses`), errors and unknown fields are ignored;
- every message is stored once, keyed by phone number id and message id, so duplicate and
  out-of-order deliveries are harmless.
"""
import hashlib
import hmac
import json
import logging
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..connectors import whatsapp as connector
from ..db import Intake
from ..senders import normalize_phone
from .deps import error, factory_of, settings_of

router = APIRouter()
logger = logging.getLogger(__name__)

SIGNATURE_HEADER = 'X-Hub-Signature-256'
MEDIA_TYPES = ('document', 'image')
IGNORED_TYPES = ('reaction', 'system', 'request_welcome')
CAPTION_LIMIT = 1000
NAME_LIMIT = 200
NON_DOCUMENT_REASONS = {
    'text': 'התקבלה הודעת טקסט בלי קובץ. קישורים בהודעות אינם נפתחים; אם נשלח מסמך, בקשו לצרף אותו כקובץ PDF או כתמונה',
    'audio': 'התקבלה הודעה קולית; אין בה מסמך',
    'voice': 'התקבלה הודעה קולית; אין בה מסמך',
    'video': 'התקבל סרטון; נקלטים רק קבצי PDF ותמונות (JPG, PNG)',
    'sticker': 'התקבלה מדבקה; אין בה מסמך',
    'location': 'התקבל מיקום; אין בו מסמך',
    'contacts': 'התקבל כרטיס איש קשר; אין בו מסמך',
    'interactive': 'התקבלה תשובה לכפתור או לרשימה; אין בה מסמך',
    'button': 'התקבלה תשובה לכפתור; אין בה מסמך',
    'order': 'התקבלה הזמנה; אין בה מסמך',
    'unsupported': 'וואטסאפ סימן את ההודעה כסוג שאינו נתמך. בקשו מהשולח לשלוח את המסמך כקובץ PDF או כתמונה',
}
REASON_OTHER = 'התקבלה הודעה שאינה קובץ; אין בה מסמך'
REASON_NO_MEDIA_ID = 'ההודעה הגיעה בלי מזהה קובץ תקין; לא ניתן להוריד אותה'


# ---------------------------------------------------------------- handshake


@router.get('/api/whatsapp/webhook')
def webhook_verify(request: Request):
    """Meta's verification handshake: echo hub.challenge for the configured token."""
    cfg = settings_of(request)
    params = request.query_params
    token = params.get('hub.verify_token', '')
    expected = cfg.whatsapp_verify_token
    if params.get('hub.mode') != 'subscribe' or not expected:
        raise HTTPException(403, 'Verification failed')
    if not hmac.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(403, 'Verification failed')
    return PlainTextResponse(params.get('hub.challenge', ''))


# ---------------------------------------------------------------- deliveries


def signature_valid(secret: str, body: bytes, header: str) -> bool:
    """HMAC-SHA256 of the raw body keyed with the app secret, compared in constant time."""
    expected = 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), (header or '').strip().encode())


@router.post('/api/whatsapp/webhook')
async def webhook(request: Request):
    cfg = settings_of(request)
    if not cfg.webhook_secret:
        raise error(503, 'not_configured', 'חיבור וואטסאפ אינו מוגדר')
    body = await request.body()
    if not signature_valid(cfg.webhook_secret, body, request.headers.get(SIGNATURE_HEADER, '')):
        raise HTTPException(403, 'Invalid signature')
    event = _parse(body)
    factory = factory_of(request)
    for account, value in _message_changes(event, cfg.whatsapp_phone_number_id):
        names = _sender_names(value)
        for message in _list(value.get('messages')):
            _record_message(factory, account, message, names)
    connector._save_state(factory, last_event_at=time.time())
    # A signed delivery always gets a quick 200, even when nothing was usable.
    return {'received': True, 'files_stored': False}


def _parse(body: bytes) -> dict:
    try:
        event = json.loads(body)
    except ValueError:
        logger.warning('WhatsApp webhook: signed body is not JSON; ignored')
        return {}
    return event if isinstance(event, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _message_changes(event, configured_number_id):
    """(phone_number_id, value) for every `messages` change addressed to our number."""
    for entry in _list(event.get('entry')):
        for change in _list(_dict(entry).get('changes')):
            change = _dict(change)
            if change.get('field', 'messages') != 'messages':
                continue
            value = _dict(change.get('value'))
            account = str(_dict(value.get('metadata')).get('phone_number_id') or 'unknown')[:64]
            if configured_number_id and account != configured_number_id:
                continue
            yield account, value


def _sender_names(value) -> dict:
    """Profile names by wa_id and by user_id, from `contacts[].profile.name`."""
    names = {}
    for contact in _list(value.get('contacts')):
        contact = _dict(contact)
        name = str(_dict(contact.get('profile')).get('name') or '')[:NAME_LIMIT]
        for key in (contact.get('wa_id'), contact.get('user_id')):
            if key:
                names[str(key)] = name
    return names


def _record_message(factory, account, message, names) -> bool:
    """Store one message once. True when a new Intake row was written."""
    message = _dict(message)
    message_id = str(message.get('id') or '')
    if not message_id:
        return False
    key = 'wa:' + account + ':' + message_id[:300]
    with factory() as db:
        if db.scalar(select(Intake.id).where(Intake.key == key)):
            return False
        db.add(_intake_for(key, message_id, message, names))
        try:
            db.commit()
        except IntegrityError:
            # The same message arrived concurrently; the other delivery stored it.
            db.rollback()
            return False
    return True


def _intake_for(key, message_id, message, names) -> Intake:
    kind = str(message.get('type') or '')
    raw_from = str(message.get('from') or '')
    sender = normalize_phone(raw_from)
    user_id = str(message.get('from_user_id') or '')
    payload = {'type': kind, 'sender': sender,
               'sender_name': names.get(raw_from) or names.get(user_id) or '',
               'timestamp': _timestamp(message.get('timestamp'))}
    status = 'non_document'
    reason = ''
    if kind in MEDIA_TYPES:
        payload.update(_media_fields(_dict(message.get(kind))))
        if connector.valid_media_id(payload['media_id']):
            status = 'awaiting_media'
        else:
            reason = REASON_NO_MEDIA_ID
    elif kind in IGNORED_TYPES:
        status = 'ignored'
    else:
        reason = NON_DOCUMENT_REASONS.get(kind, REASON_OTHER)
    return Intake(key=key, source='whatsapp', status=status, message_id=message_id[:300],
                  sender=sender, payload=payload, error=reason)


def _media_fields(media: dict) -> dict:
    media_id = media.get('id')
    return {'media_id': str(media_id) if media_id is not None else None,
            'mime_type': connector.normalize_mime(media.get('mime_type'))[:120],
            'filename': str(media.get('filename') or '')[:180],
            'caption': str(media.get('caption') or '')[:CAPTION_LIMIT],
            'sha256': str(media.get('sha256') or '')[:128],
            'url': str(media.get('url') or '')[:2000]}


def _timestamp(raw):
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None
