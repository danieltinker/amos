"""WhatsApp Business media retrieval through Meta's Cloud API (spec §8.2).

The webhook (app/api/whatsapp.py) only records what arrived: an Intake row per message,
`awaiting_media` for a document or image. This module, run by the worker, turns such a row
into a stored document:

1. claim one due row with a compare-and-set and a lease, so two workers never fetch the
   same media;
2. decide from the declared mime type first: only PDF, JPEG and PNG are ever downloaded;
3. ask the Graph API for the media URL (`GET <base>/<version>/<media id>`), then download
   it with the bearer token, streaming under the size cap. The URL must be https and its host
   must be in the allowed list; redirects are followed only to allowed hosts. No other URL is
   ever fetched, and nothing from message text is ever fetched;
4. check the hash Meta reported, then hand the bytes to `ingest()` like any other channel.

The connector never sends a message, never chooses a case and never files anything itself:
filing is decided later by the pipeline from the document's own contents.

Secrets: the access token is sent only in the Authorization header to the Graph host and
the allowed media hosts. It never appears in an error, a log line, an Intake row or the
connections card. Errors stored for staff are fixed Hebrew sentences, not exception text.
"""
from dataclasses import dataclass
import base64
import binascii
import hashlib
import logging
import re
import time
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from .. import malware
from ..config import debug_tracebacks
from ..db import ConnectorState, Intake
from ..pipeline import ingest
from ..senders import resolve_sender

logger = logging.getLogger(__name__)

STATE_KEY = 'whatsapp'
INTAKE_KEY_PREFIX = 'wa:'
MEDIA_KEY_PREFIX = 'wa-media:'
ACTOR = 'whatsapp'

# Meta's download host seen in practice. Used only when WHATSAPP_MEDIA_HOSTS is empty.
DEFAULT_MEDIA_HOSTS = ('lookaside.fbsbx.com',)
SUPPORTED_MIME = {'application/pdf': '.pdf', 'image/jpeg': '.jpg', 'image/png': '.png'}
MIME_ALIASES = {'image/jpg': 'image/jpeg', 'image/pjpeg': 'image/jpeg'}
BACKOFF_SECONDS = (30, 120, 600, 3600)
MAX_ATTEMPTS = len(BACKOFF_SECONDS) + 1
LEASE_SECONDS = 300
TOKEN_PAUSE_SECONDS = 900
MAX_REDIRECTS = 3
CHUNK_BYTES = 64 * 1024
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
MEDIA_ID_PATTERN = re.compile(r'^[A-Za-z0-9_-]{1,128}$')
GRAPH_VERSION_PATTERN = re.compile(r'^v[0-9]{1,3}\.[0-9]{1,3}$')
WEEK_SECONDS = 7 * 86400

# Fixed sentences for staff. Never built from exception text or URLs.
MSG_UNSUPPORTED = 'סוג הקובץ ({mime}) אינו נתמך, ולכן לא הורד. נקלטים PDF, JPG ו־PNG בלבד; בקשו מהשולח קובץ בפורמט נתמך'
MSG_TOO_LARGE = 'הקובץ גדול מהמותר ({limit} MB) ולכן לא נשמר. בקשו מהשולח עותק קטן יותר'
MSG_MEDIA_GONE = 'הקובץ כבר אינו זמין אצל וואטסאפ (פג תוקפו או נמחק). בקשו מהשולח לשלוח אותו שוב'
MSG_BAD_MEDIA_ID = 'ההודעה הגיעה עם מזהה קובץ לא תקין; הקובץ לא הורד'
MSG_REJECTED = 'הקובץ נדחה: {detail}'
MSG_GAVE_UP = 'הורדת הקובץ מוואטסאפ נכשלה אחרי {attempts} ניסיונות ({reason}). בקשו מהשולח לשלוח שוב'
MSG_STALE_LEASE = 'ההורדה נקטעה שוב ושוב'
MSG_TOKEN_REJECTED = ('אסימון הגישה של וואטסאפ נדחה (the access token was rejected). '
                      'יש להנפיק אסימון חדש ולעדכן את WHATSAPP_ACCESS_TOKEN; ההורדות ממתינות בינתיים')
MSG_NO_SECRET = 'חסר WHATSAPP_APP_SECRET: וואטסאפ לא יכול למסור הודעות עד שיוגדר'
MSG_BAD_VERSION = 'WHATSAPP_GRAPH_VERSION אינו בצורה vNN.N; העתיקו את הגרסה מאפליקציית Meta'
MSG_BAD_BASE = 'WHATSAPP_GRAPH_BASE חייב להתחיל ב־https://'

REASON_NETWORK = 'אין חיבור לשרתי וואטסאפ'
REASON_STORAGE_FULL = 'אין מספיק מקום פנוי בשרת; הקובץ יורד שוב כשיתפנה מקום'
REASON_SERVER = 'שרתי וואטסאפ לא זמינים כרגע'
REASON_URL_EXPIRED = 'קישור ההורדה פג תוקף'
REASON_HOST = 'וואטסאפ הפנה לכתובת הורדה שאינה ברשימה המותרת ({host})'
REASON_REDIRECTS = 'יותר מדי הפניות בהורדה'
REASON_HASH = 'תוכן הקובץ שהורד אינו תואם לחתימה שוואטסאפ דיווח'
REASON_BAD_ANSWER = 'תשובה לא צפויה משרתי וואטסאפ'
REASON_SCANNER = 'סריקת האבטחה אינה זמינה'
REASON_BUSY = 'הקובץ נמצא בטיפול מקביל'
REASON_UNKNOWN = 'תקלה לא צפויה'


class Transient(Exception):
    """Worth retrying later; the media URL is requested again on the next attempt."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Rejected(Exception):
    """Final for this message: fails at once, visible to staff."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class TokenRejected(Exception):
    """Graph answered 401/403: a connector problem, not a problem with this message."""


@dataclass
class Claim:
    intake_id: str
    attempt: int
    payload: dict
    sender: str
    message_id: str


@dataclass
class MediaInfo:
    url: str
    mime_type: str
    sha256: str
    file_size: int | None


# ---------------------------------------------------------------- settings


def configured(settings) -> bool:
    return bool(settings.whatsapp_access_token and settings.whatsapp_graph_version)


def settings_problem(settings) -> str:
    """A plain sentence when the configured values cannot work, else ''."""
    if not GRAPH_VERSION_PATTERN.match(settings.whatsapp_graph_version or ''):
        return MSG_BAD_VERSION
    if not (settings.whatsapp_graph_base or '').startswith('https://'):
        return MSG_BAD_BASE
    return ''


def media_hosts(settings) -> tuple:
    hosts = tuple(h.strip().lower().rstrip('.') for h in (settings.whatsapp_media_hosts or ()) if h.strip())
    return hosts or DEFAULT_MEDIA_HOSTS


def host_allowed(url: str, settings) -> bool:
    """https only, and the host equals an allowed host or ends with `.<allowed host>`."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != 'https' or parts.username or parts.password:
        return False
    host = (parts.hostname or '').lower().rstrip('.')
    if not host:
        return False
    if parts.port not in (None, 443):
        return False
    return any(host == allowed or host.endswith('.' + allowed) for allowed in media_hosts(settings))


def _host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or '?')[:100]
    except ValueError:
        return '?'


def normalize_mime(raw) -> str:
    mime = str(raw or '').split(';', 1)[0].strip().lower()
    return MIME_ALIASES.get(mime, mime)


def valid_media_id(media_id) -> bool:
    return isinstance(media_id, str) and bool(MEDIA_ID_PATTERN.match(media_id))


def _auth_header(settings) -> dict:
    return {'Authorization': 'Bearer ' + settings.whatsapp_access_token}


def _token_fingerprint(settings) -> str:
    """Lets a new token resume downloads at once. A hash prefix, never the token."""
    return hashlib.sha256(settings.whatsapp_access_token.encode()).hexdigest()[:12]


# ---------------------------------------------------------------- connector state


def read_state(db) -> dict:
    row = db.get(ConnectorState, STATE_KEY)
    return dict(row.value or {}) if row else {}


def write_state(db, **changes):
    """Merge `changes` into connector_state['whatsapp'] (the caller commits)."""
    now = time.time()
    row = db.get(ConnectorState, STATE_KEY)
    if row is None:
        db.add(ConnectorState(key=STATE_KEY, value=dict(changes), updated_at=now))
        return
    value = dict(row.value or {})
    value.update(changes)
    row.value = value
    row.updated_at = now


def _save_state(factory, **changes):
    """Write connector state in its own transaction; a lost insert race is retried once."""
    for _ in range(2):
        with factory() as db:
            write_state(db, **changes)
            try:
                db.commit()
                return
            except IntegrityError:
                db.rollback()


def _token_paused(factory, settings, now) -> bool:
    with factory() as db:
        value = read_state(db)
    if value.get('token_fingerprint') != _token_fingerprint(settings):
        return False
    return float(value.get('token_paused_until') or 0) > now


# ---------------------------------------------------------------- claiming


def _due(now):
    waiting = and_(Intake.status == 'awaiting_media', Intake.next_attempt_at <= now)
    lease_expired = and_(Intake.status == 'fetching', Intake.next_attempt_at < now)
    return and_(Intake.source == 'whatsapp', Intake.key.startswith(INTAKE_KEY_PREFIX),
                or_(waiting, lease_expired))


def _claim(factory, now) -> Claim | None:
    """Take one due row. The update only succeeds if nobody changed the row meanwhile."""
    with factory() as db:
        row = db.scalar(select(Intake).where(_due(now)).order_by(Intake.created_at).limit(1))
        if row is None:
            return None
        if row.attempts >= MAX_ATTEMPTS:
            # A worker died during the last allowed attempt; do not try forever.
            _mark_failed_in(db, row, MSG_GAVE_UP.format(attempts=row.attempts, reason=MSG_STALE_LEASE))
            db.commit()
            return None
        # Read everything before the update: the session would refresh `row` from it.
        claim = Claim(intake_id=row.id, attempt=row.attempts + 1, payload=dict(row.payload or {}),
                      sender=row.sender or '', message_id=row.message_id or '')
        taken = db.execute(
            update(Intake)
            .where(Intake.id == row.id, Intake.status == row.status,
                   Intake.attempts == row.attempts, Intake.next_attempt_at == row.next_attempt_at)
            .values(status='fetching', attempts=Intake.attempts + 1, next_attempt_at=now + LEASE_SECONDS)
            .execution_options(synchronize_session=False))
        if taken.rowcount != 1:
            db.rollback()
            return None
        db.commit()
        return claim


def _mark_failed_in(db, row, reason):
    row.status = 'failed'
    row.error = reason
    row.next_attempt_at = 0


# ---------------------------------------------------------------- the worker step


def fetch_pending(factory, settings, client=None) -> bool:
    """Download one due `awaiting_media` intake. Returns True when one was handled."""
    if not configured(settings):
        return False
    problem = settings_problem(settings)
    if problem:
        _save_state(factory, last_error=problem, last_error_at=time.time())
        return False
    now = time.time()
    if _token_paused(factory, settings, now):
        return False
    claim = _claim(factory, now)
    if claim is None:
        return False
    http = client if client is not None else httpx.Client(timeout=HTTP_TIMEOUT, follow_redirects=False)
    try:
        _handle(factory, settings, http, claim)
    finally:
        if client is None:
            http.close()
    return True


def _handle(factory, settings, http, claim):
    try:
        _reject_undeclared_types(claim.payload)
        data, mime = _retrieve(http, settings, claim)
        _store(factory, settings, claim, data, mime)
    except TokenRejected:
        _on_token_rejected(factory, settings, claim)
    except Rejected as exc:
        _on_rejected(factory, claim, exc.reason)
    except Transient as exc:
        _on_transient(factory, claim, exc.reason)
    except Exception as exc:
        # Unexpected: retry with back-off. Type name only; the message may hold a URL.
        logger.warning('WhatsApp intake %s: unexpected %s', claim.intake_id, type(exc).__name__)
        logger.debug('WhatsApp intake failure detail', exc_info=debug_tracebacks())
        _on_transient(factory, claim, REASON_UNKNOWN)


def _reject_undeclared_types(payload):
    """Decide from the declared mime type before any network call."""
    if not valid_media_id(payload.get('media_id')):
        raise Rejected(MSG_BAD_MEDIA_ID)
    declared = normalize_mime(payload.get('mime_type'))
    if declared and declared not in SUPPORTED_MIME:
        raise Rejected(MSG_UNSUPPORTED.format(mime=declared[:80]))


# ---------------------------------------------------------------- retrieval


def _retrieve(http, settings, claim) -> tuple[bytes, str]:
    """Bytes and mime type of the claimed media, or one of the exceptions above."""
    payload = claim.payload
    webhook_url = payload.get('url') or ''
    # The webhook's URL lives about five minutes: worth one try, on the first attempt only.
    if claim.attempt == 1 and webhook_url and host_allowed(webhook_url, settings):
        try:
            data = _download(http, settings, webhook_url)
            _verify_hash(data, payload.get('sha256'))
            return data, normalize_mime(payload.get('mime_type'))
        except Transient:
            logger.info('WhatsApp intake %s: webhook URL failed, asking Graph', claim.intake_id)
    info = _lookup(http, settings, payload['media_id'])
    mime = info.mime_type or normalize_mime(payload.get('mime_type'))
    if mime not in SUPPORTED_MIME:
        raise Rejected(MSG_UNSUPPORTED.format(mime=(mime or 'לא ידוע')[:80]))
    if info.file_size is not None and info.file_size > settings.max_bytes:
        raise Rejected(MSG_TOO_LARGE.format(limit=settings.max_bytes // (1024 * 1024)))
    if not host_allowed(info.url, settings):
        raise Transient(REASON_HOST.format(host=_host_of(info.url)))
    data = _download(http, settings, info.url)
    _verify_hash(data, info.sha256 or payload.get('sha256'))
    return data, mime


def _graph_url(settings, media_id) -> str:
    return f'{settings.whatsapp_graph_base}/{settings.whatsapp_graph_version}/{media_id}'


def _lookup(http, settings, media_id) -> MediaInfo:
    """Ask Graph for a fresh media URL (valid about five minutes)."""
    params = {}
    if settings.whatsapp_phone_number_id:
        params['phone_number_id'] = settings.whatsapp_phone_number_id
    try:
        response = http.get(_graph_url(settings, media_id), params=params,
                            headers=_auth_header(settings), follow_redirects=False)
    except httpx.HTTPError as exc:
        logger.info('WhatsApp media lookup failed (%s)', type(exc).__name__)
        raise Transient(REASON_NETWORK)
    status = response.status_code
    if status in (401, 403):
        raise TokenRejected()
    if status in (400, 404, 410):
        raise Rejected(MSG_MEDIA_GONE)
    if status != 200:
        raise Transient(REASON_SERVER)
    return _media_info(response)


def _media_info(response) -> MediaInfo:
    try:
        body = response.json()
    except ValueError:
        raise Transient(REASON_BAD_ANSWER)
    if not isinstance(body, dict) or not isinstance(body.get('url'), str):
        raise Transient(REASON_BAD_ANSWER)
    size = body.get('file_size')
    try:
        size = int(size) if size not in (None, '') else None
    except (TypeError, ValueError):
        size = None
    return MediaInfo(url=body['url'], mime_type=normalize_mime(body.get('mime_type')),
                     sha256=str(body.get('sha256') or ''), file_size=size)


def _download(http, settings, url) -> bytes:
    """GET the media with the bearer token; only allowed hosts, streaming under the cap."""
    for _ in range(MAX_REDIRECTS + 1):
        if not host_allowed(url, settings):
            raise Transient(REASON_HOST.format(host=_host_of(url)))
        try:
            with http.stream('GET', url, headers=_auth_header(settings), follow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get('location', ''))
                    continue
                _check_download_status(response.status_code)
                return _read_capped(response, settings.max_bytes)
        except httpx.HTTPError as exc:
            logger.info('WhatsApp media download failed (%s)', type(exc).__name__)
            raise Transient(REASON_NETWORK)
    raise Transient(REASON_REDIRECTS)


def _check_download_status(status):
    if status == 200:
        return
    if status in (401, 403, 404, 410):
        # Meta: a failed download answers 404; get a new URL and try again.
        raise Transient(REASON_URL_EXPIRED)
    raise Transient(REASON_SERVER)


def _read_capped(response, limit) -> bytes:
    declared = response.headers.get('content-length', '')
    if declared.isdigit() and int(declared) > limit:
        raise Rejected(MSG_TOO_LARGE.format(limit=limit // (1024 * 1024)))
    chunks = []
    total = 0
    for chunk in response.iter_bytes(CHUNK_BYTES):
        total += len(chunk)
        if total > limit:
            raise Rejected(MSG_TOO_LARGE.format(limit=limit // (1024 * 1024)))
        chunks.append(chunk)
    return b''.join(chunks)


def _verify_hash(data, reported):
    """Meta's examples show base64 SHA-256; hex is accepted too. No hash, no check."""
    reported = str(reported or '').strip()
    if not reported:
        return
    digest = hashlib.sha256(data).digest()
    if reported.lower() == digest.hex():
        return
    try:
        if base64.b64decode(reported, validate=True) == digest:
            return
    except (binascii.Error, ValueError):
        pass
    raise Transient(REASON_HASH)


# ---------------------------------------------------------------- storing


def _filename(payload, mime) -> str:
    name = str(payload.get('filename') or '').strip()
    name = re.sub(r'[\x00-\x1f\x7f]', '', name)[:180]
    if name:
        return name
    stamp = str(payload.get('timestamp') or '').strip() or 'file'
    return 'whatsapp-' + re.sub(r'[^0-9A-Za-z]', '', stamp)[:20] + SUPPORTED_MIME.get(mime, '')


def _document_meta(claim) -> dict:
    payload = claim.payload
    meta = {'message_id': claim.message_id, 'whatsapp_media_id': payload.get('media_id')}
    if payload.get('caption'):
        meta['caption'] = str(payload['caption'])[:1000]
    if payload.get('sender_name'):
        meta['from_name'] = str(payload['sender_name'])[:200]
    if payload.get('timestamp'):
        meta['date'] = payload['timestamp']
    return meta


def detail_text(detail) -> str:
    """The Hebrew message of an HTTPException detail, whether a string or `{code, message}`."""
    if isinstance(detail, dict):
        return str(detail.get('message') or detail.get('code') or '')
    return str(detail)


def _scan(data, settings):
    try:
        malware.scan(data, settings)
    except HTTPException as exc:
        if exc.status_code == 503:
            raise Transient(REASON_SCANNER)
        raise Rejected(MSG_REJECTED.format(detail=detail_text(exc.detail)[:300]))


def _store(factory, settings, claim, data, mime):
    _scan(data, settings)
    media_key = MEDIA_KEY_PREFIX + claim.payload['media_id']
    with factory() as db:
        contact_id = resolve_sender(db, claim.sender).contact_id if claim.sender else None
        try:
            document, duplicate = ingest(
                db, settings, data=data, filename=_filename(claim.payload, mime), source='whatsapp',
                key=media_key, case_id=None, contact_id=contact_id, actor=ACTOR, channel='whatsapp',
                entry='connector', sender=claim.sender, meta=_document_meta(claim))
            document_id = document.id
        except HTTPException as exc:
            db.rollback()
            document_id, duplicate = _existing_or_raise(db, media_key, exc)
        except IntegrityError:
            db.rollback()
            raise Transient(REASON_BUSY)
    _on_stored(factory, claim, document_id, duplicate)


def _existing_or_raise(db, media_key, exc):
    """`ingest` refused. A 409 for our own key means an earlier attempt already stored it."""
    if exc.status_code == 507:
        raise Transient(REASON_STORAGE_FULL)
    if exc.status_code == 409:
        earlier = db.scalar(select(Intake).where(Intake.key == media_key))
        if earlier is not None and earlier.document_id:
            return earlier.document_id, True
        raise Transient(REASON_BUSY)
    raise Rejected(MSG_REJECTED.format(detail=detail_text(exc.detail)[:300]))


# ---------------------------------------------------------------- outcomes


def _update_intake(factory, claim, **values):
    """Write the outcome only while we still hold the row (status `fetching`)."""
    with factory() as db:
        db.execute(update(Intake).where(Intake.id == claim.intake_id, Intake.status == 'fetching')
                   .values(**values))
        db.commit()


def _on_stored(factory, claim, document_id, duplicate):
    _update_intake(factory, claim, status='duplicate' if duplicate else 'stored',
                   document_id=document_id, error='', next_attempt_at=0)
    _save_state(factory, last_success_at=time.time(), last_error=None, token_paused_until=0)
    logger.info('WhatsApp intake %s stored (duplicate=%s)', claim.intake_id, duplicate)


def _on_rejected(factory, claim, reason):
    _update_intake(factory, claim, status='failed', error=reason, next_attempt_at=0)
    logger.info('WhatsApp intake %s failed: not retried', claim.intake_id)


def _on_transient(factory, claim, reason):
    if claim.attempt >= MAX_ATTEMPTS:
        final = MSG_GAVE_UP.format(attempts=claim.attempt, reason=reason)
        _update_intake(factory, claim, status='failed', error=final, next_attempt_at=0)
        logger.warning('WhatsApp intake %s failed after %s attempts', claim.intake_id, claim.attempt)
        return
    delay = BACKOFF_SECONDS[claim.attempt - 1]
    _update_intake(factory, claim, status='awaiting_media', error=reason,
                   next_attempt_at=time.time() + delay)
    logger.info('WhatsApp intake %s: attempt %s failed, retry in %ss', claim.intake_id, claim.attempt, delay)


def _on_token_rejected(factory, settings, claim):
    """Give the attempt back and pause all downloads; the token is the problem, not the message."""
    now = time.time()
    _update_intake(factory, claim, status='awaiting_media', attempts=claim.attempt - 1,
                   next_attempt_at=now + TOKEN_PAUSE_SECONDS)
    _save_state(factory, last_error=MSG_TOKEN_REJECTED, last_error_at=now,
                token_paused_until=now + TOKEN_PAUSE_SECONDS, token_fingerprint=_token_fingerprint(settings))
    logger.warning('WhatsApp access token was rejected by Graph; downloads paused')


# ---------------------------------------------------------------- connections card


def _start_of_today(now) -> float:
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo('Asia/Jerusalem')
    except Exception:
        zone = None
    moment = datetime.fromtimestamp(now, zone) if zone else datetime.fromtimestamp(now)
    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.timestamp()


def counts(db, now=None) -> dict:
    now = now if now is not None else time.time()
    base = and_(Intake.source == 'whatsapp', Intake.key.startswith(INTAKE_KEY_PREFIX))

    def count(*conditions):
        return db.scalar(select(func.count()).select_from(Intake).where(base, *conditions))

    return {'today': count(Intake.created_at >= _start_of_today(now)),
            'week': count(Intake.created_at >= now - WEEK_SECONDS),
            'pending': count(Intake.status.in_(('awaiting_media', 'fetching'))),
            'failed': count(Intake.status == 'failed', Intake.created_at >= now - WEEK_SECONDS)}


def status(db, settings) -> dict:
    """The `whatsapp` entry of /api/connections, without secrets."""
    value = read_state(db)
    numbers = counts(db)
    last_event = value.get('last_event_at')
    if not configured(settings):
        return {'state': 'manual_only', 'detail': 'לא מחובר. אפשר להעלות מסמכים שהגיעו בוואטסאפ ידנית.',
                'last_success_at': last_event, 'last_event_at': last_event, 'last_error': None,
                'counts': numbers}
    problem = settings_problem(settings) or ('' if settings.webhook_secret else MSG_NO_SECRET)
    last_error = problem or value.get('last_error') or None
    return {'state': 'error' if last_error else 'connected',
            'detail': 'מספר וואטסאפ עסקי: קבצים נקלטים אוטומטית לתיבת המשרד',
            'last_success_at': last_event, 'last_event_at': last_event,
            'last_download_at': value.get('last_success_at'), 'last_error': last_error,
            'counts': numbers}
