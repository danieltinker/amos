"""Email intake (spec §8.1): parse a message, store its documents, poll an IMAP mailbox.

Three entry points share one path into `pipeline.ingest()`:

- `ingest_email(...)` stores the supported attachments of one raw RFC 5322 message. It is used by
  the staff `.eml` upload (`entry='manual'`) and by the IMAP poller (`entry='connector'`).
- `poll(factory, settings)` reads new mail from the configured mailbox once.
- `status(db, settings)` describes the connection for the connections screen.

What this module never does: send mail, delete or move mail, choose a case, file a document, or
act on anything written in a message. Message text is kept only as a short preview for staff.
The From address is a hint (spec §1): it only narrows the candidate cases, see `filing.scope_for`.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from io import BytesIO
import base64
import hashlib
import imaplib
import logging
import re
import socket
import ssl
import time
import unicodedata
import zipfile

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import ConnectorState, Document, Intake
from .. import malware
from ..pipeline import ingest
from ..senders import SenderMatch, normalize_email, resolve_sender

logger = logging.getLogger(__name__)

MIB = 1024 * 1024
MAX_MESSAGE_BYTES = 64 * MIB          # hard cap inside the parser; settings.email_max_bytes is lower
DEFAULT_ATTACHMENT_BYTES = 20 * MIB   # the parser's default; ingest_email passes settings.max_bytes
MAX_MESSAGE_DEPTH = 3                 # attached message/rfc822 levels below the top message
MAX_MULTIPART_DEPTH = 20
MAX_PARTS = 200
PREVIEW_CHARS = 500
HEADER_CHARS = 300
FILENAME_CHARS = 150
MESSAGE_ID_CHARS = 200
INLINE_IMAGE_BYTES = 15 * 1024
INLINE_IMAGE_SIDE = 300

ACTOR = 'email-connector'
PROBLEM_DAYS = 14
PENDING_STATUSES = ('queued', 'needs_matching', 'restricted')
PROBLEM_STATUSES = ('failed', 'non_document')

# --------------------------------------------------------------------------- reasons

# Reason code -> short Hebrew explanation that tells staff what to do next.
REASONS = {
    'inline_image': 'תמונה קטנה בגוף ההודעה (למשל לוגו בחתימה); דולגה',
    'signature': 'חתימה דיגיטלית של ההודעה; דולגה',
    'word_document': 'קובץ Word: יש לבקש מהלקוח לשמור אותו כ־PDF ולשלוח שוב',
    'spreadsheet': 'קובץ Excel: יש לבקש מהלקוח לשמור אותו כ־PDF ולשלוח שוב',
    'office_legacy': 'קובץ Office ישן (doc / xls / msg): יש לבקש PDF',
    'archive': 'קובץ דחוס (zip / rar / 7z): יש לחלץ את הקבצים ולהוסיף אותם ידנית, או לבקש לשלוח אותם בנפרד',
    'heic': 'תמונת HEIC (אייפון): יש להמיר ל־JPG או לבקש לצלם שוב ולשלוח כ־JPG',
    'image_unsupported': 'פורמט תמונה שאינו נתמך: יש לבקש PDF, JPG או PNG',
    'pdf_encrypted': 'PDF מוגן בסיסמה: יש לבקש עותק ללא סיסמה',
    'invalid_file': 'הקובץ פגום או מכיל תוכן פעיל: יש לבקש עותק תקין',
    'too_large': 'הקובץ גדול מדי: יש לבקש לשלוח אותו בנפרד או בגודל קטן יותר',
    'empty': 'קובץ ריק',
    'unsupported': 'סוג קובץ שאינו נתמך: נתמכים PDF, JPG ו־PNG בלבד',
    'nested_too_deep': 'הודעה מועברת בתוך הודעה מועברת יותר מדי פעמים: יש לפתוח אותה ולהוסיף את הקבצים ידנית',
    'too_many_parts': 'ההודעה מכילה יותר מדי חלקים; חלק מהקבצים לא נבדקו: יש להוסיף אותם ידנית',
    'unreadable': 'לא ניתן לקרוא את הקובץ מתוך ההודעה: יש לבקש לשלוח אותו שוב',
    'store_failed': 'שמירת הקובץ נכשלה: יש לפתוח את ההודעה ולהוסיף את הקובץ ידנית',
    'malware': 'הקובץ נחסם בסריקת הווירוסים ולא נשמר: יש לבקש מהשולח עותק נקי',
}
FAILED_REASONS = frozenset({'invalid_file', 'store_failed', 'malware', 'corrupt_pdf', 'encrypted_pdf',
                            'active_content', 'too_many_pages', 'too_many_pixels', 'unsupported_type',
                            'empty', 'too_large'})
# Skipped for a reason staff do not need to act on: never shown as a problem.
QUIET_REASONS = frozenset({'inline_image', 'signature'})

MSG_NO_ATTACHMENTS = 'ההודעה לא כללה קובץ מצורף. אם נשלח קישור, יש להוריד את הקובץ ולהוסיף אותו ידנית'
MSG_NOTHING_USABLE = 'לא נמצא בהודעה קובץ שאפשר לקלוט'
MSG_OVERSIZE = 'ההודעה גדולה מ־{mb} MB ולא נקלטה. היא נשארה בתיבת הדואר; יש לשמור את הקבצים ולהוסיף אותם ידנית'
MSG_POISON = 'ההודעה לא נקלטה בגלל שגיאה חוזרת. היא נשארה בתיבת הדואר; יש לפתוח אותה ולהוסיף את הקבצים ידנית'


class EmailRejected(Exception):
    """A whole upload or message that cannot be taken in. `message` is Hebrew, for staff."""

    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- parsed message

@dataclass
class ParsedEmail:
    message_id: str = ''
    sender: str = ''
    from_name: str = ''
    subject: str = ''
    date: str = ''
    body_preview: str = ''
    attachments: list = field(default_factory=list)   # [(filename, mime, bytes)]
    skipped: list = field(default_factory=list)       # [{'filename', 'reason', 'detail'}]
    sha256: str = ''                                  # of the raw message


def configured(settings) -> bool:
    return bool(settings.imap_host and settings.imap_user and settings.imap_password)


def state_key(settings) -> str:
    return f'imap:{settings.imap_user}@{settings.imap_host}/{settings.imap_folder}'


def mailbox_name(settings) -> str:
    """The `<mailbox>` part of intake keys for the connected mailbox."""
    return f'{settings.imap_user}@{settings.imap_host}/{settings.imap_folder}'


# --------------------------------------------------------------------------- text helpers

def _clean_line(value, limit=HEADER_CHARS) -> str:
    """One line of display text: no control or direction-override characters, collapsed spaces."""
    text = unicodedata.normalize('NFC', str(value or ''))
    text = ''.join(ch if unicodedata.category(ch)[0] != 'C' else ' ' for ch in text)
    return re.sub(r'\s+', ' ', text).strip()[:limit]


def _clean_text(value, limit=PREVIEW_CHARS) -> str:
    """Multi-line display text for the body preview: printable characters and newlines only."""
    text = unicodedata.normalize('NFC', str(value or '')).replace('\r\n', '\n').replace('\r', '\n')
    kept = []
    for ch in text:
        if ch == '\n' or ch == '\t':
            kept.append(ch)
        elif unicodedata.category(ch)[0] != 'C':
            kept.append(ch)
    text = re.sub(r'[ \t]+', ' ', ''.join(kept))
    text = re.sub(r' *\n *', '\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()[:limit]


class _HtmlText(HTMLParser):
    """Reduces HTML to its visible text. Nothing is fetched, run or followed."""
    BLOCKS = {'p', 'div', 'br', 'tr', 'li', 'h1', 'h2', 'h3', 'h4', 'table', 'blockquote'}
    HIDDEN = {'script', 'style', 'head', 'title'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
        elif tag in self.BLOCKS:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in self.HIDDEN and self.hidden:
            self.hidden -= 1
        elif tag in self.BLOCKS:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    reader = _HtmlText()
    try:
        reader.feed(html[:200_000])
        reader.close()
    except Exception:
        return ''
    return ''.join(reader.parts)


# --------------------------------------------------------------------------- headers

def _header(message, name) -> str:
    """A decoded header (RFC 2047) as one clean line; '' when absent or unparseable."""
    try:
        value = message.get(name)
    except Exception:
        return ''
    if value is None:
        return ''
    try:
        return _clean_line(str(value))
    except Exception:
        return ''


def _from_address(message) -> tuple[str, str]:
    """(normalised address, display name) of the first From address, or ('', '')."""
    raw = _header(message, 'From')
    if not raw:
        return '', ''
    try:
        pairs = getaddresses([raw])
    except Exception:
        return '', ''
    for name, address in pairs:
        normalised = normalize_email(address)
        if normalised:
            return normalised, _clean_line(name, 120)
    return '', ''


def _message_id(message) -> str:
    raw = _header(message, 'Message-ID')
    value = raw.strip().strip('<>').strip()
    if not value or ' ' in value or len(value) > MESSAGE_ID_CHARS:
        return ''
    return value


def _date(message) -> str:
    raw = _header(message, 'Date')
    if not raw:
        return ''
    try:
        return parsedate_to_datetime(raw).isoformat()
    except Exception:
        return raw[:64]


# --------------------------------------------------------------------------- content sniffing

PDF = ('pdf', 'application/pdf', '.pdf')
JPEG = ('jpeg', 'image/jpeg', '.jpg')
PNG = ('png', 'image/png', '.png')
EXTENSIONS = {'pdf': ('.pdf',), 'jpeg': ('.jpg', '.jpeg'), 'png': ('.png',)}
HEIC_BRANDS = {b'heic', b'heix', b'hevc', b'hevx', b'heim', b'heis', b'hevm', b'hevs', b'mif1', b'msf1'}
SIGNATURE_TYPES = {'application/pkcs7-signature', 'application/x-pkcs7-signature', 'application/pgp-signature'}


def _zip_reason(data: bytes) -> str:
    """Word and Excel files are zip containers; tell them apart from plain archives."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            names = archive.namelist()[:500]
    except Exception:
        return 'archive'
    if any(n.startswith('word/') for n in names):
        return 'word_document'
    if any(n.startswith('xl/') for n in names):
        return 'spreadsheet'
    return 'archive'


def sniff(data: bytes):
    """`(kind, mime, extension)` for PDF / JPEG / PNG, else a skip reason code. Content only."""
    if not data:
        return 'empty'
    if data.startswith(b'%PDF-'):
        return 'pdf_encrypted' if b'/Encrypt' in data else PDF
    if data.startswith(b'\xff\xd8\xff'):
        return JPEG
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return PNG
    if data.startswith(b'PK\x03\x04'):
        return _zip_reason(data)
    if data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
        return 'office_legacy'
    if data[4:8] == b'ftyp' and data[8:12] in HEIC_BRANDS:
        return 'heic'
    if data.startswith((b'Rar!', b'7z\xbc\xaf\x27\x1c', b'\x1f\x8b')):
        return 'archive'
    if data.startswith((b'GIF8', b'BM', b'II*\x00', b'MM\x00*')) or (data[:4] == b'RIFF' and data[8:12] == b'WEBP'):
        return 'image_unsupported'
    if data[4:8] == b'ftyp':
        return 'image_unsupported'
    return 'unsupported'


def _png_size(data: bytes):
    if len(data) < 24 or data[12:16] != b'IHDR':
        return None
    return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')


SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg_size(data: bytes):
    """Width and height from the first start-of-frame segment."""
    index = 2
    for _ in range(500):
        if index + 9 > len(data) or data[index] != 0xFF:
            return None
        marker = data[index + 1]
        if marker == 0xFF:
            index += 1
            continue
        if marker in SOF_MARKERS:
            height = int.from_bytes(data[index + 5:index + 7], 'big')
            width = int.from_bytes(data[index + 7:index + 9], 'big')
            return width, height
        length = int.from_bytes(data[index + 2:index + 4], 'big')
        if length < 2:
            return None
        index += 2 + length
    return None


def image_size(kind: str, data: bytes):
    return _png_size(data) if kind == 'png' else _jpeg_size(data)


def is_small_image(kind: str, data: bytes) -> bool:
    """Signature logos and icons: under ~15 kB, or under 300 px on a side."""
    if len(data) < INLINE_IMAGE_BYTES:
        return True
    size = image_size(kind, data)
    return bool(size) and min(size) < INLINE_IMAGE_SIDE


# --------------------------------------------------------------------------- file names

def safe_filename(raw, index: int, kind: str | None = None) -> str:
    """A display/storage name: no path, no control or bidi characters, the real extension."""
    name = unicodedata.normalize('NFC', str(raw or ''))
    name = name.replace('\\', '/').split('/')[-1]
    name = ''.join(ch for ch in name if unicodedata.category(ch)[0] != 'C')
    name = re.sub(r'\s+', ' ', name).strip().lstrip('.').strip()
    if not name:
        name = f'attachment-{index}'
    if kind:
        wanted = EXTENSIONS[kind]
        if not name.lower().endswith(wanted):
            name = name + wanted[0]
    if len(name) > FILENAME_CHARS:
        stem, dot, ext = name.rpartition('.')
        if dot and len(ext) <= 5:
            name = stem[:FILENAME_CHARS - len(ext) - 1] + '.' + ext
        else:
            name = name[:FILENAME_CHARS]
    return name


# --------------------------------------------------------------------------- walking the MIME tree

@dataclass
class _Walk:
    max_attachment_bytes: int
    parts: int = 0
    overflow: bool = False
    attachments: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    bodies: list = field(default_factory=list)    # (depth, kind, text)

    def skip(self, raw_name, reason: str):
        index = len(self.attachments) + len(self.skipped) + 1
        self.skipped.append({'filename': safe_filename(raw_name, index), 'reason': reason,
                             'detail': REASONS.get(reason, REASONS['unsupported'])})


def _part_filename(part) -> str:
    try:
        return part.get_filename() or ''
    except Exception:
        return ''


def _part_bytes(part) -> bytes:
    payload = part.get_payload(decode=True)
    if isinstance(payload, bytes):
        return payload
    return b''


def _part_text(part) -> str:
    try:
        content = part.get_content()
        if isinstance(content, str):
            return content
    except Exception:
        pass
    return _part_bytes(part).decode('utf-8', errors='replace')


def _walk(part, walk: _Walk, message_depth: int, multipart_depth: int):
    walk.parts += 1
    if walk.parts > MAX_PARTS:
        if not walk.overflow:
            walk.overflow = True
            walk.skip('', 'too_many_parts')
        return
    ctype = part.get_content_type()
    if ctype == 'message/rfc822':
        _walk_attached_message(part, walk, message_depth, multipart_depth)
        return
    if part.is_multipart():
        if multipart_depth >= MAX_MULTIPART_DEPTH:
            walk.skip('', 'nested_too_deep')
            return
        for child in part.iter_parts():
            _walk(child, walk, message_depth, multipart_depth + 1)
        return
    _leaf(part, walk, message_depth)


def _walk_attached_message(part, walk: _Walk, message_depth: int, multipart_depth: int):
    """A forwarded original carried as an attachment."""
    payload = part.get_payload()
    inner = payload[0] if isinstance(payload, list) and payload else None
    if inner is None or not hasattr(inner, 'get_content_type'):
        walk.skip(_part_filename(part) or 'forwarded.eml', 'unreadable')
        return
    if message_depth >= MAX_MESSAGE_DEPTH:
        walk.skip(_part_filename(part) or _header(inner, 'Subject') or 'forwarded.eml', 'nested_too_deep')
        return
    _walk(inner, walk, message_depth + 1, multipart_depth + 1)


def _leaf(part, walk: _Walk, message_depth: int):
    ctype = part.get_content_type()
    filename = _part_filename(part)
    disposition = part.get_content_disposition()
    if ctype.startswith('text/') and not filename and disposition != 'attachment':
        if ctype in ('text/plain', 'text/html'):
            walk.bodies.append((message_depth, ctype, _part_text(part)))
        return
    if ctype in SIGNATURE_TYPES:
        walk.skip(filename or 'signature', 'signature')
        return
    try:
        data = _part_bytes(part)
    except Exception:
        walk.skip(filename, 'unreadable')
        return
    if len(data) > walk.max_attachment_bytes:
        walk.skip(filename, 'too_large')
        return
    found = sniff(data)
    if isinstance(found, str):
        walk.skip(filename, found)
        return
    kind, mime, _ = found
    if kind in ('jpeg', 'png') and is_small_image(kind, data):
        walk.skip(filename or f'image{EXTENSIONS[kind][0]}', 'inline_image')
        return
    index = len(walk.attachments) + len(walk.skipped) + 1
    walk.attachments.append((safe_filename(filename, index, kind), mime, data))


def _preview(bodies) -> str:
    """Plain text of the shallowest body, preferring text/plain; HTML reduced to text."""
    for wanted in ('text/plain', 'text/html'):
        candidates = sorted((depth, text) for depth, kind, text in bodies if kind == wanted and text.strip())
        if candidates:
            text = candidates[0][1]
            if wanted == 'text/html':
                text = html_to_text(text)
            preview = _clean_text(text)
            if preview:
                return preview
    return ''


def parse_message(raw: bytes, *, max_attachment_bytes: int = DEFAULT_ATTACHMENT_BYTES) -> ParsedEmail:
    """Read one RFC 5322 message with the standard library. Never raises on malformed MIME."""
    if len(raw) > MAX_MESSAGE_BYTES:
        raise EmailRejected('too_large', 'ההודעה גדולה מדי')
    parsed = ParsedEmail(sha256=hashlib.sha256(raw).hexdigest())
    message = BytesParser(policy=policy.default).parsebytes(raw)
    parsed.sender, parsed.from_name = _from_address(message)
    parsed.subject = _header(message, 'Subject')
    parsed.message_id = _message_id(message)
    parsed.date = _date(message)
    walk = _Walk(max_attachment_bytes=max_attachment_bytes)
    try:
        _walk(message, walk, 0, 0)
    except RecursionError:
        walk.skip('', 'nested_too_deep')
    parsed.attachments = walk.attachments
    parsed.skipped = walk.skipped
    parsed.body_preview = _preview(walk.bodies)
    return parsed


# --------------------------------------------------------------------------- upload checks

HEADER_LINE = re.compile(rb'^[!-9;-~]{1,76}:')
EMAIL_HEADERS = ('from', 'to', 'subject', 'date', 'message-id', 'mime-version', 'received', 'return-path')
MSG_OUTLOOK = ('זהו קובץ Outlook ‏(‎.msg‎)‏, ואותו המערכת אינה קוראת. אפשר לפתוח את ההודעה ב־Outlook באינטרנט '
               'או ב־Outlook החדש ולבחור ‏… ← "הורדה" כדי לקבל קובץ ‎.eml‎, '
               'או לשמור את הקבצים המצורפים ולהוסיף אותם ישירות ב"הוספת מסמכים"')
MSG_NOT_EMAIL = ('הקובץ אינו הודעת מייל שמורה (‎.eml‎). כדי להוסיף PDF או תמונה, השתמשו ב"הוספת מסמכים". '
                 'כדי לשמור הודעה: ב־Gmail ‏⋮ ← "הורדת ההודעה"; ב־Outlook באינטרנט ‏… ← "שמירה בשם"')


def check_upload(raw: bytes, filename: str = ''):
    """Raise `EmailRejected` unless `raw` looks like a saved RFC 5322 message."""
    name = (filename or '').lower()
    if raw.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1') or name.endswith('.msg'):
        raise EmailRejected('outlook_msg', MSG_OUTLOOK)
    head = raw[:16384].lstrip(b'\r\n\t ')
    if not HEADER_LINE.match(head):
        raise EmailRejected('not_email', MSG_NOT_EMAIL)
    message = BytesParser(policy=policy.default).parsebytes(raw[:65536], headersonly=True)
    present = {key.lower() for key in message.keys()}
    if not present.intersection(EMAIL_HEADERS):
        raise EmailRejected('not_email', MSG_NOT_EMAIL)


# --------------------------------------------------------------------------- ingest

def message_key(mailbox: str, parsed: ParsedEmail) -> str:
    """`email:<mailbox>:<message-id or sha256(raw)>` (spec §8.1)."""
    identity = parsed.message_id or ('sha256:' + parsed.sha256)
    return f'email:{mailbox}:{identity}'


def _message_view(parsed: ParsedEmail) -> dict:
    return {'from': parsed.sender, 'from_name': parsed.from_name, 'subject': parsed.subject,
            'date': parsed.date}


def _document_meta(parsed: ParsedEmail) -> dict:
    meta = {'subject': parsed.subject, 'from_name': parsed.from_name, 'message_id': parsed.message_id,
            'date': parsed.date, 'body_preview': parsed.body_preview}
    return {key: value for key, value in meta.items() if value}


def _source_and_entry(entry: str) -> tuple[str, str]:
    """A manual `.eml` was delivered by the office; the connector by the mailbox."""
    if entry == 'manual':
        return 'office', 'manual'
    return 'email', 'connector'


def _sender(db, parsed: ParsedEmail) -> SenderMatch:
    if not parsed.sender:
        return SenderMatch(address='', contact_id=None, client_ids=[])
    return resolve_sender(db, parsed.sender)


@dataclass
class _Context:
    """Everything that is the same for every attachment of one message."""
    key: str
    source: str
    entry: str
    actor: str
    sender: SenderMatch
    meta: dict
    message_id: str


class ScannerUnavailable(Exception):
    """The malware scanner could not give a verdict; the message must be tried again later."""


class StorageFull(ScannerUnavailable):
    """The server is short of space; like an unavailable scanner, the message is tried again later."""


SCANNER_DOWN_MESSAGE = 'סריקת הווירוסים אינה זמינה כרגע; ההודעה לא נקלטה עדיין ותיבדק שוב'


def _store_attachment(db, settings, ctx: _Context, index: int, attachment):
    """Store one attachment through `ingest()`. Returns `(document, duplicate)` or a skip dict."""
    filename, _mime, data = attachment
    key = f'{ctx.key}#{index}'
    prior = db.scalar(select(Intake).where(Intake.key == key))
    if prior is not None and prior.document_id:
        # A previous run stored it and stopped before finishing the message.
        return db.get(Document, prior.document_id), True
    try:
        return ingest(db, settings, data=data, filename=filename, source=ctx.source, key=key, case_id=None,
                      contact_id=ctx.sender.contact_id, actor=ctx.actor, channel='email', entry=ctx.entry,
                      sender=ctx.sender.address, meta=ctx.meta)
    except HTTPException as exc:
        db.rollback()
        if exc.status_code == 507:
            raise StorageFull() from exc
        if exc.status_code == 503:
            # The scanner could not answer (fail-closed outside test). Not the message's fault:
            # stop, keep what was stored, and try the whole message again later.
            raise ScannerUnavailable() from exc
        if exc.detail in (malware.INFECTED_MESSAGE, malware.UNSCANNABLE_MESSAGE):
            return {'filename': filename, 'reason': 'malware', 'detail': exc.detail, 'key': key}
        if isinstance(exc.detail, dict):
            # storage.inspect names the cause (V13): keep its code and words.
            return {'filename': filename, 'reason': exc.detail.get('code') or 'invalid_file',
                    'detail': exc.detail.get('message') or REASONS['invalid_file'], 'key': key}
        detail = exc.detail if isinstance(exc.detail, str) else REASONS['invalid_file']
        return {'filename': filename, 'reason': 'invalid_file', 'detail': detail, 'key': key}
    except IntegrityError:
        raise   # a concurrent run is storing the same message; the caller answers 409 / retries
    except Exception as exc:
        db.rollback()
        logger.warning('Email attachment %d could not be stored (%s)', index, type(exc).__name__)
        return {'filename': filename, 'reason': 'store_failed', 'detail': REASONS['store_failed'], 'key': key}


def _message_status(documents, problems) -> tuple[str, str, str]:
    """(status, reason code, Hebrew detail) of the message intake row."""
    if any(not item['duplicate'] for item in documents):
        return 'stored', 'stored', ''
    if documents:
        return 'duplicate', 'duplicate', ''
    if not problems:
        return 'non_document', 'no_attachments', MSG_NO_ATTACHMENTS
    listed = '; '.join(f"{item['filename']}: {item['detail']}" for item in problems[:5])
    return 'non_document', 'nothing_usable', f'{MSG_NOTHING_USABLE}. {listed}'[:900]


def _problem_rows(ctx: _Context, skipped, delivered: bool):
    """One intake row per attachment that was not stored.

    When the message delivered a document, each unusable attachment is its own problem. When it
    delivered nothing, the message row carries the problem and these rows are only a record.
    """
    rows = []
    for number, item in enumerate(skipped, 1):
        quiet = item['reason'] in QUIET_REASONS
        if quiet or not delivered:
            status = 'ignored'
        elif item['reason'] in FAILED_REASONS:
            status = 'failed'
        else:
            status = 'non_document'
        key = item.get('key') or f'{ctx.key}#skipped-{number}'
        error = f"{item['filename']}: {item['detail']}"[:900]
        rows.append(Intake(key=key, source=ctx.source, status=status, sender=ctx.sender.address,
                           message_id=ctx.message_id[:300], error=error,
                           payload={'type': 'email_attachment', 'filename': item['filename'],
                                    'reason': item['reason']}))
    return rows


def _public_skip(item) -> dict:
    return {'filename': item['filename'], 'reason': item['reason'], 'detail': item['detail']}


def _replay(db, row: Intake, parsed: ParsedEmail) -> dict:
    """The answer for a message that was already taken in: nothing new is stored."""
    payload = row.payload or {}
    documents = []
    for doc_id in payload.get('documents', []):
        document = db.get(Document, doc_id)
        if document is not None:
            documents.append({'document': document, 'duplicate': True})
    message = payload.get('message') or _message_view(parsed)
    return {'message': message, 'documents': documents, 'skipped': list(payload.get('skipped', [])),
            'duplicate': True}


def ingest_email(db, settings, raw: bytes, *, entry: str, actor: str, mailbox: str = 'manual') -> dict:
    """Store every supported attachment of one message.

    Returns `{message: {from, from_name, subject, date}, documents: [{document, duplicate}],
    skipped: [{filename, reason, detail}], duplicate}` where `document` is the Document row.

    Idempotent per message: attachments are stored (and committed) one by one under
    `<message key>#<n>`; the message row is written last. A run that stopped half-way is
    completed by the next one without storing anything twice.
    """
    if len(raw) > settings.email_max_bytes:
        raise EmailRejected('too_large', f'ההודעה גדולה מ־{settings.email_max_bytes // MIB} MB')
    parsed = parse_message(raw, max_attachment_bytes=settings.max_bytes)
    key = message_key(mailbox, parsed)
    existing = db.scalar(select(Intake).where(Intake.key == key))
    if existing is not None:
        return _replay(db, existing, parsed)
    source, doc_entry = _source_and_entry(entry)
    ctx = _Context(key=key, source=source, entry=doc_entry, actor=actor, sender=_sender(db, parsed),
                   meta=_document_meta(parsed), message_id=parsed.message_id)
    documents = []
    skipped = list(parsed.skipped)
    for index, attachment in enumerate(parsed.attachments, 1):
        result = _store_attachment(db, settings, ctx, index, attachment)
        if isinstance(result, dict):
            skipped.append(result)
            continue
        document, duplicate = result
        documents.append({'document': document, 'duplicate': duplicate})
    problems = [item for item in skipped if item['reason'] not in QUIET_REASONS]
    status, reason, detail = _message_status(documents, problems)
    public_skipped = [_public_skip(item) for item in skipped]
    for row in _problem_rows(ctx, skipped, delivered=bool(documents)):
        db.add(row)
    db.add(Intake(key=key, source=source, status=status, sender=ctx.sender.address,
                  message_id=parsed.message_id[:300], error=detail,
                  document_id=documents[0]['document'].id if documents else None,
                  payload={'type': 'email_message', 'mailbox': mailbox, 'reason': reason,
                           'message': _message_view(parsed),
                           'documents': [item['document'].id for item in documents],
                           'skipped': public_skipped}))
    db.commit()
    return {'message': _message_view(parsed), 'documents': documents, 'skipped': public_skipped,
            'duplicate': False}


def record_oversize(db, settings, header_bytes: bytes, size: int, mailbox: str, fallback_id: str) -> bool:
    """A message too large to fetch becomes a visible problem. Returns False if already recorded."""
    parsed = parse_message(header_bytes or b'')
    identity = parsed.message_id or fallback_id
    key = f'email:{mailbox}:{identity}'
    if db.scalar(select(Intake).where(Intake.key == key)) is not None:
        return False
    sender = _sender(db, parsed)
    detail = MSG_OVERSIZE.format(mb=settings.email_max_bytes // MIB)
    if parsed.subject:
        detail = f'{detail} (נושא: {parsed.subject[:120]})'
    db.add(Intake(key=key, source='email', status='failed', sender=sender.address,
                  message_id=parsed.message_id[:300], error=detail,
                  payload={'type': 'email_message', 'mailbox': mailbox, 'reason': 'too_large', 'size': size,
                           'message': _message_view(parsed), 'documents': [], 'skipped': []}))
    db.commit()
    return True


def record_poison(db, raw: bytes, mailbox: str, fallback_id: str):
    """A message that failed to store several times: a visible problem, so the mailbox moves on."""
    try:
        parsed = parse_message(raw)
    except Exception:
        parsed = ParsedEmail()
    key = f'email:{mailbox}:{parsed.message_id or fallback_id}'
    if db.scalar(select(Intake).where(Intake.key == key)) is not None:
        return
    db.add(Intake(key=key, source='email', status='failed', sender=parsed.sender,
                  message_id=parsed.message_id[:300], error=MSG_POISON,
                  payload={'type': 'email_message', 'mailbox': mailbox, 'reason': 'failed',
                           'message': _message_view(parsed), 'documents': [], 'skipped': []}))
    db.commit()


# --------------------------------------------------------------------------- IMAP polling

CONNECT_TIMEOUT = 30
BATCH = 20
MAX_MESSAGE_ATTEMPTS = 3
BACKOFF_MAX_SECONDS = 3600
HEADER_FIELDS = '(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])'


class PollError(Exception):
    """A failure with a plain Hebrew explanation that is safe to show (no credentials)."""

    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code = code
        self.message = message


def _encode_folder(name: str) -> str:
    """IMAP modified UTF-7 (RFC 3501 §5.1.3), quoted, so Hebrew or spaced folder names work."""
    out = []
    pending = []

    def flush():
        if pending:
            encoded = base64.b64encode(''.join(pending).encode('utf-16-be')).decode('ascii')
            out.append('&' + encoded.rstrip('=').replace('/', ',') + '-')
            pending.clear()

    for ch in name:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append('&-' if ch == '&' else ch)
        else:
            pending.append(ch)
    flush()
    text = ''.join(out).replace('\\', '\\\\').replace('"', '\\"')
    return f'"{text}"'


def _check(response, code: str, message: str):
    typ, data = response
    if typ != 'OK':
        raise PollError(code, message)
    return data


def _connect(settings):
    context = ssl.create_default_context()
    return imaplib.IMAP4_SSL(settings.imap_host, settings.imap_port, ssl_context=context,
                             timeout=CONNECT_TIMEOUT)


def _login(conn, settings):
    try:
        conn.login(settings.imap_user, settings.imap_password)
    except imaplib.IMAP4.error:
        raise PollError('login_failed', 'שרת הדואר דחה את ההתחברות: בדקו את שם המשתמש ואת סיסמת האפליקציה')


def _select(conn, settings) -> int:
    """Select the folder and return its UIDVALIDITY."""
    readonly = not settings.imap_mark_seen
    folder_missing = f'התיקייה "{settings.imap_folder}" לא נמצאה בתיבת הדואר'
    try:
        _check(conn.select(_encode_folder(settings.imap_folder), readonly=readonly), 'folder', folder_missing)
    except imaplib.IMAP4.error:
        raise PollError('folder', folder_missing)
    _, values = conn.response('UIDVALIDITY')
    value = values[0] if values else None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise PollError('protocol', 'שרת הדואר לא החזיר UIDVALIDITY')


def _new_uids(conn, last_uid: int) -> list[int]:
    data = _check(conn.uid('SEARCH', None, f'UID {last_uid + 1}:*'), 'protocol', 'חיפוש הודעות חדשות נכשל')
    found = []
    for chunk in data:
        if isinstance(chunk, bytes):
            found.extend(int(token) for token in chunk.split() if token.isdigit())
    # `n:*` always includes the highest UID, even when it is below n.
    return sorted(uid for uid in set(found) if uid > last_uid)


def _flatten(data) -> bytes:
    parts = []
    for item in data or []:
        if isinstance(item, tuple):
            parts.append(item[0])
        elif isinstance(item, bytes):
            parts.append(item)
    return b' '.join(parts)


def _size(conn, uid: int) -> int:
    data = _check(conn.uid('FETCH', str(uid), '(RFC822.SIZE)'), 'protocol', 'קריאת גודל ההודעה נכשלה')
    match = re.search(rb'RFC822\.SIZE (\d+)', _flatten(data))
    if not match:
        raise PollError('protocol', 'שרת הדואר לא החזיר את גודל ההודעה')
    return int(match.group(1))


def _literal(data) -> bytes | None:
    for item in data or []:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
            return item[1]
    return None


def _fetch(conn, uid: int, what: str) -> bytes:
    data = _check(conn.uid('FETCH', str(uid), what), 'protocol', 'הורדת ההודעה נכשלה')
    raw = _literal(data)
    if raw is None:
        raise PollError('protocol', 'שרת הדואר לא החזיר את תוכן ההודעה')
    return raw


def _mark_seen(conn, uid: int):
    _check(conn.uid('STORE', str(uid), '+FLAGS', '(\\Seen)'), 'protocol', 'סימון ההודעה כנקראה נכשל')


def _load_state(factory, key) -> dict:
    with factory() as db:
        row = db.get(ConnectorState, key)
        return dict(row.value or {}) if row else {}


def _save_state(factory, key, value: dict):
    with factory() as db:
        row = db.get(ConnectorState, key)
        now = time.time()
        if row is None:
            db.add(ConnectorState(key=key, value=dict(value), updated_at=now))
        else:
            row.value = dict(value)
            row.updated_at = now
        db.commit()


def _take_message(factory, settings, conn, state: dict, uid: int) -> bool:
    """Fetch, store and (when configured) mark one message. Returns True when a document was stored."""
    mailbox = mailbox_name(settings)
    fallback_id = f"uid:{state['uidvalidity']}:{uid}"
    size = _size(conn, uid)
    if size > settings.email_max_bytes:
        header_bytes = _fetch(conn, uid, HEADER_FIELDS)
        with factory() as db:
            record_oversize(db, settings, header_bytes, size, mailbox, fallback_id)
        return False
    raw = _fetch(conn, uid, '(BODY.PEEK[])')
    try:
        with factory() as db:
            result = ingest_email(db, settings, raw, entry='connector', actor=ACTOR, mailbox=mailbox)
    except ScannerUnavailable as exc:
        # Does not count toward giving up on this message: the scanner, not the mail, is at fault.
        raise PollError('scanner', SCANNER_DOWN_MESSAGE) from exc
    except Exception as exc:
        if not _give_up(factory, state, uid, raw, mailbox, fallback_id):
            raise PollError('store', 'שמירת הודעה נכשלה; ננסה שוב') from exc
        return False
    if settings.imap_mark_seen:
        _mark_seen(conn, uid)
    return any(not item['duplicate'] for item in result['documents'])


def _give_up(factory, state, uid, raw, mailbox, fallback_id) -> bool:
    """Count failures of one UID; after a few, record it as a problem and move past it."""
    retry = state.get('retry') or {}
    count = retry.get('count', 0) + 1 if retry.get('uid') == uid else 1
    state['retry'] = {'uid': uid, 'count': count}
    logger.warning('Email message could not be stored (attempt %d of %d)', count, MAX_MESSAGE_ATTEMPTS)
    if count < MAX_MESSAGE_ATTEMPTS:
        return False
    with factory() as db:
        record_poison(db, raw, mailbox, fallback_id)
    state.pop('retry', None)
    return True


def _run(factory, settings, key, state: dict) -> bool:
    """One connected session: select, list new UIDs, take up to BATCH of them in order."""
    conn = _connect(settings)
    try:
        _login(conn, settings)
        uidvalidity = _select(conn, settings)
        if state.get('uidvalidity') != uidvalidity:
            # The server renumbered the folder: start again. Message keys make this safe.
            state['uidvalidity'] = uidvalidity
            state['last_uid'] = 0
            state.pop('retry', None)
            _save_state(factory, key, state)
        stored = False
        for uid in _new_uids(conn, int(state.get('last_uid', 0)))[:BATCH]:
            try:
                taken = _take_message(factory, settings, conn, state, uid)
            except Exception:
                _save_state(factory, key, state)   # keeps the retry count; last_uid unchanged
                raise
            stored = taken or stored
            # Only now, after the message is durably stored, does the mailbox move past it.
            state['last_uid'] = uid
            state.pop('retry', None)
            _save_state(factory, key, state)
        return stored
    finally:
        _logout(conn)


def _logout(conn):
    try:
        conn.logout()
    except Exception:
        pass


def explain(exc: BaseException) -> str:
    """Plain Hebrew words for a failure. Never the exception text, which may echo the server."""
    if isinstance(exc, PollError):
        return exc.message
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return 'שרת הדואר לא ענה בזמן; ננסה שוב'
    if isinstance(exc, socket.gaierror):
        return 'כתובת שרת הדואר לא נמצאה: בדקו את TIK_IMAP_HOST'
    if isinstance(exc, ssl.SSLError):
        return 'החיבור המאובטח (TLS) לשרת הדואר נכשל: בדקו את הכתובת והפורט (993)'
    if isinstance(exc, ConnectionRefusedError):
        return 'שרת הדואר סירב לחיבור: בדקו את הכתובת והפורט'
    if isinstance(exc, (OSError, imaplib.IMAP4.abort)):
        return 'החיבור לשרת הדואר נותק; ננסה שוב'
    if isinstance(exc, imaplib.IMAP4.error):
        return 'שרת הדואר החזיר שגיאה; ננסה שוב'
    return f'שגיאה בקריאת תיבת הדואר ({type(exc).__name__}); ננסה שוב'


def backoff_seconds(settings, failures: int) -> int:
    base = max(5, settings.imap_poll_seconds)
    return int(min(base * 2 ** max(0, failures - 1), BACKOFF_MAX_SECONDS))


def poll(factory, settings) -> bool:
    """Fetch new mail once. Returns True when a new document was stored.

    Never raises: a failure is recorded in `connector_state` (plain words, no credentials) and
    the next attempt waits longer each time.
    """
    if not configured(settings):
        return False
    key = state_key(settings)
    state = _load_state(factory, key)
    now = time.time()
    if now < float(state.get('next_attempt_at', 0)):
        return False
    state['last_poll_at'] = now
    try:
        stored = _run(factory, settings, key, state)
    except Exception as exc:
        failures = int(state.get('failures', 0)) + 1
        wait = backoff_seconds(settings, failures)
        state.update(failures=failures, last_error=explain(exc), last_error_at=time.time(),
                     next_attempt_at=time.time() + wait)
        _save_state(factory, key, state)
        logger.warning('Email poll failed (%s); next attempt in %d s', type(exc).__name__, wait)
        return False
    state.update(failures=0, last_error=None, next_attempt_at=0, last_success_at=time.time())
    _save_state(factory, key, state)
    return stored


# --------------------------------------------------------------------------- status

def _israel_midnight(now: float) -> float:
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo('Asia/Jerusalem')
    except Exception:
        zone = None
    moment = datetime.fromtimestamp(now, zone) if zone else datetime.fromtimestamp(now)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def counts(db, now: float | None = None) -> dict:
    """Email documents today / this week, still waiting for staff, and recent problems."""
    now = now if now is not None else time.time()
    email_docs = select(func.count()).select_from(Document).where(Document.channel == 'email')
    today = db.scalar(email_docs.where(Document.created_at >= _israel_midnight(now)))
    week = db.scalar(email_docs.where(Document.created_at >= now - 7 * 86400))
    pending = db.scalar(email_docs.where(Document.status.in_(PENDING_STATUSES)))
    failed = db.scalar(select(func.count()).select_from(Intake).where(
        Intake.key.startswith('email:', autoescape=True), Intake.status.in_(PROBLEM_STATUSES),
        Intake.created_at >= now - PROBLEM_DAYS * 86400))
    return {'today': today, 'week': week, 'pending': pending, 'failed': failed}


def status(db, settings) -> dict:
    """The `email` entry of /api/connections, without secrets."""
    numbers = counts(db)
    if not configured(settings):
        return {'state': 'manual_only', 'detail': 'לא מחובר. אפשר להוסיף הודעה שמורה (‎.eml‎) או את הקבצים שהגיעו במייל ידנית.',
                'last_success_at': None, 'last_error': None, 'counts': numbers}
    row = db.get(ConnectorState, state_key(settings))
    value = dict(row.value or {}) if row else {}
    error = value.get('last_error')
    last_success = value.get('last_success_at')
    failing = bool(error) and float(value.get('last_error_at') or 0) >= float(last_success or 0)
    if failing:
        state = 'error'
        detail = f'תיבת הדואר {settings.imap_user} ({settings.imap_folder}): {error}'
    elif last_success:
        state = 'connected'
        detail = f'נבדקת אוטומטית: {settings.imap_user} ({settings.imap_folder})'
    else:
        state = 'connected'
        detail = f'מוגדר; ממתין לבדיקה הראשונה של {settings.imap_user} ({settings.imap_folder})'
    return {'state': state, 'detail': detail, 'last_success_at': last_success,
            'last_error': error if failing else None, 'counts': numbers}
