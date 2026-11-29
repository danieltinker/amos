"""Connection cards for the settings screen (spec §7 Operations). No secrets.

Every card's `counts` uses only the keys `today`, `week`, `pending`, `failed`; a key that does
not apply to a card is left out. When a connector's own `status()` reports a count, that number
wins: the connector knows what it counts (for WhatsApp every received message, for email the
documents still waiting and the problems of the last 14 days). The generic counts here only fill
keys a connector does not report.
"""
import time

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from .. import malware
from ..connectors import email as email_connector
from ..connectors import whatsapp as whatsapp_connector
from ..db import Document, Intake, Job
from .deps import auth, factory_of, require_staff, settings_of

router = APIRouter()
COUNT_KEYS = ('today', 'week', 'pending', 'failed')
DAY = 86400
SCANNER_STATES = {'ok': 'connected', 'not_configured': 'off', 'unreachable': 'error', 'error': 'error'}


def _standard(counts):
    return {k: v for k, v in (counts or {}).items() if k in COUNT_KEYS and v is not None}


def _card(card_id, label, status, counts):
    return {'id': card_id, 'label': label, 'state': status.get('state', 'manual_only'),
            'detail': status.get('detail', ''), 'last_success_at': status.get('last_success_at'),
            'last_error': status.get('last_error'),
            'counts': _standard(counts) | _standard(status.get('counts'))}


def _safe_status(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        return {'state': 'error', 'detail': 'לא ניתן לקרוא את מצב החיבור', 'last_error': type(exc).__name__}


def _count(db, model, *conditions):
    return db.scalar(select(func.count()).select_from(model).where(*conditions))


def _arrivals(db, *conditions):
    now = time.time()
    return {'today': _count(db, Document, Document.created_at >= now - DAY, *conditions),
            'week': _count(db, Document, Document.created_at >= now - 7 * DAY, *conditions)}


def email_counts(db):
    failed = _count(db, Intake, Intake.key.like('email:%'), Intake.status == 'failed')
    return _arrivals(db, Document.channel == 'email') | {'failed': failed}


def whatsapp_counts(db):
    pending = _count(db, Intake, Intake.source == 'whatsapp', Intake.status.in_(['awaiting_media', 'fetching']))
    failed = _count(db, Intake, Intake.source == 'whatsapp', Intake.status == 'failed')
    return _arrivals(db, Document.channel == 'whatsapp') | {'pending': pending, 'failed': failed}


def analysis_counts(db):
    pending = _count(db, Job, Job.status.in_(['pending', 'processing']))
    failed = _count(db, Job, Job.status == 'failed')
    return _arrivals(db) | {'pending': pending, 'failed': failed}


def analysis_status(cfg):
    try:
        from ..analysis import engine  # noqa: F401
    except ImportError:
        return {'state': 'manual_only', 'detail': 'קריאת מסמכים אוטומטית אינה מותקנת; שיוך ידני בלבד'}
    external = cfg.external_extractor == 'claude'
    detail = 'קריאה מקומית בשרת' + (' ועוד ספק חיצוני מאושר' if external else '')
    return {'state': 'connected', 'detail': detail}


def storage_status(cfg):
    (cfg.data_dir / 'objects').stat()
    return {'state': 'connected', 'detail': 'אחסון מקומי פרטי בשרת'}


def scanner_status(cfg):
    status = malware.status(cfg)
    return {'state': SCANNER_STATES.get(status.get('state'), 'error'), 'detail': status.get('detail', ''),
            'last_error': None if status.get('state') in ('ok', 'not_configured') else status.get('state')}


@router.get('/api/connections')
def connections(request: Request):
    cfg = settings_of(request)
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        return [
            _card('email', 'מייל', _safe_status(email_connector.status, db, cfg), email_counts(db)),
            _card('whatsapp', 'וואטסאפ', _safe_status(whatsapp_connector.status, db, cfg), whatsapp_counts(db)),
            _card('analysis', 'קריאת מסמכים', analysis_status(cfg), analysis_counts(db)),
            _card('liram', 'לירם', {'state': 'simulator', 'detail': 'סימולטור בלבד; אין חיבור ללירם'}, {}),
            _card('storage', 'שמירת קבצים', _safe_status(storage_status, cfg), _arrivals(db)),
            _card('scanner', 'בדיקת וירוסים', _safe_status(scanner_status, cfg), {}),
        ]
