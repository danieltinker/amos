"""Connection cards for the settings screen (spec §7 Operations). No secrets."""
from fastapi import APIRouter, Request
from sqlalchemy import func, select

from ..connectors import email as email_connector
from ..connectors import whatsapp as whatsapp_connector
from ..db import Document, Intake
from .deps import auth, factory_of, require_staff, settings_of

router = APIRouter()


def _card(card_id, label, status):
    return {'id': card_id, 'label': label, 'state': status.get('state', 'manual_only'),
            'detail': status.get('detail', ''), 'last_success_at': status.get('last_success_at'),
            'last_error': status.get('last_error'), 'counts': status.get('counts', {})}


def _safe_status(fn, db, cfg):
    try:
        return fn(db, cfg)
    except Exception as exc:
        return {'state': 'error', 'detail': 'לא ניתן לקרוא את מצב החיבור', 'last_error': type(exc).__name__}


def _channel_counts(db, channel):
    documents = db.scalar(select(func.count()).select_from(Document).where(Document.channel == channel))
    return {'documents': documents}


def analysis_status(cfg):
    try:
        from ..analysis import engine  # noqa: F401
    except ImportError:
        return {'state': 'manual_only', 'detail': 'קריאת מסמכים אוטומטית אינה מותקנת; שיוך ידני בלבד'}
    external = 'claude' if cfg.external_extractor == 'claude' else 'none'
    detail = 'קריאה מקומית בשרת' + (' ועוד ספק חיצוני מאושר' if external != 'none' else '')
    return {'state': 'connected', 'detail': detail, 'counts': {}}


def storage_status(db, cfg):
    objects = sum(1 for p in (cfg.data_dir / 'objects').iterdir() if not p.name.startswith('.'))
    return {'state': 'connected', 'detail': 'אחסון מקומי פרטי בשרת', 'counts': {'objects': objects}}


@router.get('/api/connections')
def connections(request: Request):
    cfg = settings_of(request)
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        email = _safe_status(email_connector.status, db, cfg)
        email.setdefault('counts', {}).update(_channel_counts(db, 'email'))
        whatsapp = _safe_status(whatsapp_connector.status, db, cfg)
        whatsapp.setdefault('counts', {}).update(_channel_counts(db, 'whatsapp'))
        pending = db.scalar(select(func.count()).select_from(Intake).where(Intake.status == 'awaiting_media'))
        whatsapp['counts']['awaiting_media'] = pending
        return [
            _card('email', 'מייל', email),
            _card('whatsapp', 'וואטסאפ', whatsapp),
            _card('analysis', 'קריאת מסמכים', analysis_status(cfg)),
            _card('liram', 'לירם', {'state': 'simulator', 'detail': 'סימולטור בלבד; אין חיבור ללירם'}),
            _card('storage', 'שמירת קבצים', _safe_status(storage_status, db, cfg)),
        ]
