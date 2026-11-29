"""Email intake (spec §8.1). First version: interfaces only.

The email package implements parsing, idempotent ingestion and IMAP polling here.
"""
from dataclasses import dataclass, field

from ..db import ConnectorState


@dataclass
class ParsedEmail:
    message_id: str = ''
    sender: str = ''
    from_name: str = ''
    subject: str = ''
    date: str = ''
    body_preview: str = ''
    attachments: list = field(default_factory=list)   # [(filename, mime, bytes)]
    skipped: list = field(default_factory=list)       # [{'filename', 'reason'}]


def configured(settings) -> bool:
    return bool(settings.imap_host and settings.imap_user and settings.imap_password)


def state_key(settings) -> str:
    return f'imap:{settings.imap_user}@{settings.imap_host}/{settings.imap_folder}'


def parse_message(raw: bytes) -> ParsedEmail:
    raise NotImplementedError('Email parsing is not implemented yet')


def ingest_email(db, settings, raw: bytes, *, entry: str, actor: str, mailbox: str = 'manual') -> dict:
    """Store every supported attachment of one message.

    Returns `{message: {from, from_name, subject, date}, documents: [{document, duplicate}],
    skipped: [{filename, reason}]}` where `document` is the Document row.
    """
    raise NotImplementedError('Email intake is not implemented yet')


def poll(factory, settings) -> bool:
    """Fetch new mail once. Returns True when anything was stored."""
    if not configured(settings):
        return False
    raise NotImplementedError('IMAP polling is not implemented yet')


def status(db, settings) -> dict:
    """The `email` entry of /api/connections, without secrets."""
    if not configured(settings):
        return {'state': 'manual_only', 'detail': 'לא מחובר. אפשר להעלות מסמכים שהגיעו במייל ידנית.',
                'last_success_at': None, 'last_error': None, 'counts': {}}
    row = db.get(ConnectorState, state_key(settings))
    value = row.value if row else {}
    return {'state': 'error' if value.get('last_error') else 'connected',
            'detail': f'תיבת דואר {settings.imap_folder}',
            'last_success_at': value.get('last_success_at'), 'last_error': value.get('last_error'),
            'counts': {}}
