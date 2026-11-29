"""Connection cards for the settings screen (spec §7 Operations). No secrets.

Every card's `counts` uses only the keys `today`, `week`, `pending`, `failed`; a key that does
not apply to a card is left out. The counts are computed here, with one meaning for both channel
cards (see `channel_counts`); the connectors' own `status()` counts are not used for the cards.
"""
import time

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from .. import malware
from ..connectors import email as email_connector
from ..connectors import whatsapp as whatsapp_connector
from ..db import Document, Intake, Job
from ..security import is_admin
from .deps import auth, factory_of, require_staff, settings_of

router = APIRouter()
COUNT_KEYS = ('today', 'week', 'pending', 'failed')
DAY = 86400
PROBLEM_DAYS = 14
PROBLEM_STATUSES = ('failed', 'non_document')
WAITING = ('queued', 'needs_matching', 'restricted')
SCANNER_STATES = {'ok': 'connected', 'not_configured': 'off', 'unreachable': 'error', 'error': 'error'}


def _standard(counts):
    return {k: v for k, v in (counts or {}).items() if k in COUNT_KEYS and v is not None}


# What a clerk reads on each card, by card and state. Plain words only: no system names,
# settings or protocols. The connector's own (technical) wording goes to `technical`, admins only.
PLAIN = {
    'email': {
        'manual_only': 'המייל עדיין לא מחובר. מסמכים שהגיעו במייל מוסיפים דרך "הוספת מסמכים".',
        'connected': 'מסמכים שמגיעים לתיבת המייל של המשרד נקלטים אוטומטית.',
        'error': 'יש בעיה בחיבור לתיבת המייל, ומסמכים לא נקלטים ממנה כרגע. אפשר להוסיף אותם דרך "הוספת מסמכים".',
    },
    'whatsapp': {
        'manual_only': 'וואטסאפ עדיין לא מחובר. מסמכים שהגיעו בוואטסאפ מוסיפים דרך "הוספת מסמכים".',
        'connected': 'קבצים שנשלחים למספר הוואטסאפ של המשרד נקלטים אוטומטית.',
        'error': 'יש בעיה בחיבור לוואטסאפ, וקבצים לא נקלטים ממנו כרגע. אפשר להוסיף אותם דרך "הוספת מסמכים".',
    },
    'analysis': {
        'manual_only': 'קריאה אוטומטית של מסמכים אינה פעילה; את המסמכים משייכים ידנית.',
        'connected': 'המערכת קוראת כל מסמך שמגיע ומציעה של מי הוא ומה הוא.',
        'error': 'קריאת המסמכים האוטומטית אינה פועלת כרגע; את המסמכים משייכים ידנית.',
    },
    'liram': {
        'simulator': 'לירם עדיין לא מחובר. שום דבר לא נשלח ללירם.',
    },
    'storage': {
        'connected': 'המסמכים נשמרים בשרת של המשרד.',
        'error': 'יש בעיה בשמירת מסמכים בשרת. פנו למנהל המערכת.',
    },
    'scanner': {
        'connected': 'כל קובץ נבדק לווירוסים לפני שהוא נשמר.',
        'off': 'בדיקת וירוסים אינה מופעלת.',
        'error': 'בדיקת הווירוסים אינה זמינה כרגע, ולכן קבצים חדשים לא נקלטים עד שתחזור.',
    },
}
EXTERNAL_NOTE = ' חלק מהמסמכים נקראים גם בעזרת שירות חיצוני שאושר.'
PLAIN_ERROR = 'החיבור נכשל לאחרונה. הפרטים אצל מנהל המערכת.'


def _card(card_id, label, status, counts, admin=False, extra_detail=''):
    state = status.get('state', 'manual_only')
    detail = PLAIN.get(card_id, {}).get(state, '') + extra_detail
    raw_error = status.get('last_error')
    technical = {'detail': status.get('detail', ''), 'last_error': raw_error} if admin else None
    return {'id': card_id, 'label': label, 'state': state, 'detail': detail,
            'last_success_at': status.get('last_success_at'),
            'last_error': PLAIN_ERROR if raw_error else None, 'technical': technical,
            'counts': _standard(counts)}


def _safe_status(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:
        return {'state': 'error', 'detail': 'לא ניתן לקרוא את מצב החיבור', 'last_error': type(exc).__name__}


def _count(db, model, *conditions):
    return db.scalar(select(func.count()).select_from(model).where(*conditions))


def _start_of_today(now):
    from ..connectors.email import _israel_midnight
    return _israel_midnight(now)


def _arrivals(db, *conditions):
    now = time.time()
    return {'today': _count(db, Document, Document.created_at >= _start_of_today(now), *conditions),
            'week': _count(db, Document, Document.created_at >= now - 7 * DAY, *conditions)}


def _open_problems(db, *conditions):
    since = time.time() - PROBLEM_DAYS * DAY
    return _count(db, Intake, Intake.status.in_(PROBLEM_STATUSES), Intake.acknowledged_at == 0,
                  Intake.created_at >= since, *conditions)


def channel_counts(db, channel):
    """One meaning on every channel card (V16): `today`/`week` = documents that arrived through the
    channel by any entry (manual upload or connected); `pending` = still waiting for staff, plus,
    for WhatsApp, files not yet downloaded; `failed` = open problems (not acknowledged)."""
    pending = _count(db, Document, Document.channel == channel, Document.status.in_(WAITING))
    if channel == 'whatsapp':
        pending += _count(db, Intake, Intake.source == 'whatsapp', Intake.status.in_(['awaiting_media', 'fetching']))
        failed = _open_problems(db, Intake.source == 'whatsapp')
    else:
        failed = _open_problems(db, Intake.key.like('email:%'))
    return _arrivals(db, Document.channel == channel) | {'pending': pending, 'failed': failed}


def email_counts(db):
    return channel_counts(db, 'email')


def whatsapp_counts(db):
    return channel_counts(db, 'whatsapp')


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
        a = auth(request, db)
        require_staff(a)
        admin = is_admin(db, a)
        external = EXTERNAL_NOTE if cfg.external_extractor != 'none' else ''
        return [
            _card('email', 'מייל', _safe_status(email_connector.status, db, cfg), email_counts(db), admin),
            _card('whatsapp', 'וואטסאפ', _safe_status(whatsapp_connector.status, db, cfg), whatsapp_counts(db),
                  admin),
            _card('analysis', 'קריאת מסמכים', analysis_status(cfg), analysis_counts(db), admin,
                  external if analysis_status(cfg)['state'] == 'connected' else ''),
            _card('liram', 'לירם', {'state': 'simulator', 'detail': 'liram: contract simulator only, no connection'},
                  {}, admin),
            _card('storage', 'שמירת קבצים', _safe_status(storage_status, cfg), _arrivals(db), admin),
            _card('scanner', 'בדיקת וירוסים', _safe_status(scanner_status, cfg), {}, admin),
        ]
