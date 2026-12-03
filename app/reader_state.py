"""The external reader's state and usage: last outcome, the pause after a rejected key or an
exhausted balance, and token counts for the owner's bill. No document content, no key.

State lives in `connector_state['claude_reader']`. Each call to the API (pipeline or self-test)
adds one `external_read` audit row: provider, model, outcome, request id, tokens, seconds.
"""
import hashlib
import logging
import time

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import Audit, ConnectorState, audit

logger = logging.getLogger(__name__)
STATE_KEY = 'claude_reader'
USAGE_ACTION = 'external_read'
# After an authentication, permission or billing error, no document is sent for this long.
PAUSE_SECONDS = 30 * 60
DAY = 86400

# What staff and the owner read on the connections card, by outcome code. Plain Hebrew.
PLAIN_ERRORS = {
    'auth': 'המפתח של שירות הקריאה הנוספת נדחה. הקריאה הנוספת הושהתה; יש לבדוק את המפתח.',
    'permission': 'לשירות הקריאה הנוספת אין הרשאה למפתח הזה. הקריאה הנוספת הושהתה; יש לבדוק את ההגדרות בחשבון.',
    'billing': 'נגמרה היתרה בחשבון של שירות הקריאה הנוספת. הקריאה הנוספת הושהתה עד שתתווסף יתרה.',
    'rate_limited': 'שירות הקריאה הנוספת עמוס מבקשות שלנו כרגע. ננסה שוב במסמכים הבאים.',
    'overloaded': 'שירות הקריאה הנוספת עמוס כרגע. ננסה שוב במסמכים הבאים.',
    'server': 'בשירות הקריאה הנוספת הייתה תקלה. ננסה שוב במסמכים הבאים.',
    'timeout': 'שירות הקריאה הנוספת לא ענה בזמן.',
    'network': 'לא הצלחנו להתחבר לשירות הקריאה הנוספת. ייתכן שהשרת אינו מחובר לאינטרנט.',
    'refused': 'שירות הקריאה הנוספת סירב לקרוא מסמך.',
    'truncated': 'התשובה של שירות הקריאה הנוספת נקטעה.',
    'invalid_reply': 'התשובה של שירות הקריאה הנוספת לא הייתה תקינה, ולכן לא השתמשנו בה.',
    'too_large': 'מסמך היה גדול מדי לשירות הקריאה הנוספת.',
    'rejected': 'שירות הקריאה הנוספת דחה את הבקשה.',
    'redirect': 'שירות הקריאה הנוספת ענה בהפניה לכתובת אחרת, ולא המשכנו.',
    'error': 'הקריאה הנוספת נכשלה.',
}
PAUSED_TEXT = 'הקריאה הנוספת מושהית עד {until} כי {why}'
PAUSE_WHY = {'auth': 'המפתח נדחה', 'permission': 'למפתח אין הרשאה', 'billing': 'נגמרה היתרה בחשבון'}


def key_fingerprint(settings) -> str:
    """Tells whether the key changed since the pause, without storing the key."""
    return hashlib.sha256((settings.anthropic_api_key or '').encode()).hexdigest()[:12]


def read_state(db) -> dict:
    row = db.get(ConnectorState, STATE_KEY)
    return dict(row.value or {}) if row else {}


def _write(db, changes):
    row = db.get(ConnectorState, STATE_KEY)
    now = time.time()
    if row is None:
        db.add(ConnectorState(key=STATE_KEY, value=dict(changes), updated_at=now))
    else:
        row.value = {**(row.value or {}), **changes}
        row.updated_at = now


def pause_of(state, settings, now=None) -> dict | None:
    """`{until, reason}` while external reading is paused for the configured key, else None.
    A new key ends the pause at once."""
    now = time.time() if now is None else now
    until = float(state.get('paused_until') or 0)
    if until > now and state.get('key_fingerprint') == key_fingerprint(settings):
        return {'until': until, 'reason': state.get('pause_reason') or 'auth'}
    return None


def paused(db, settings, now=None) -> dict | None:
    return pause_of(read_state(db), settings, now)


def record_call(bind, settings, *, object_id, actor, model, outcome, request_id=None, status=None,
                input_tokens=0, output_tokens=0, seconds=None, pauses=False, sent=True):
    """Write the usage row and the state in their own transaction, so tokens already spent are
    counted even if the rest of the processing fails. Never raises."""
    now = time.time()
    details = {'provider': 'claude', 'model': model, 'outcome': outcome, 'request_id': request_id,
               'status': status, 'input_tokens': int(input_tokens or 0),
               'output_tokens': int(output_tokens or 0), 'seconds': seconds, 'sent': sent}
    if outcome == 'ok':
        changes = {'last_success_at': now, 'last_error': None, 'paused_until': 0, 'pause_reason': None}
    else:
        changes = {'last_error': outcome, 'last_error_at': now, 'last_error_status': status,
                   'last_error_request_id': request_id}
        if pauses:
            changes |= {'paused_until': now + PAUSE_SECONDS, 'pause_reason': outcome,
                        'key_fingerprint': key_fingerprint(settings)}
    for _ in range(2):
        try:
            with Session(bind=bind) as db:
                if sent:
                    audit(db, actor, USAGE_ACTION, object_id, **details)
                _write(db, changes)
                db.commit()
            return
        except IntegrityError:
            continue
        except Exception as exc:
            logger.warning('Could not record the external reader call (%s)', type(exc).__name__)
            return


def _start_of_today(now):
    from .connectors.email import _israel_midnight
    return _israel_midnight(now)


def usage_summary(db, now=None) -> dict:
    """Documents read and tokens used today and in the last 7 days (all calls, self-tests too)."""
    now = time.time() if now is None else now
    today = _start_of_today(now)
    week = now - 7 * DAY
    rows = db.scalars(select(Audit).where(Audit.action == USAGE_ACTION, Audit.created_at >= min(today, week)))
    out = {f'{key}_{span}': 0 for key in ('read', 'calls', 'input_tokens', 'output_tokens')
           for span in ('today', 'week')}
    for row in rows:
        details = row.details or {}
        spans = [span for span, start in (('today', today), ('week', week)) if row.created_at >= start]
        for span in spans:
            out[f'calls_{span}'] += 1
            out[f'input_tokens_{span}'] += int(details.get('input_tokens') or 0)
            out[f'output_tokens_{span}'] += int(details.get('output_tokens') or 0)
            if details.get('outcome') == 'ok' and row.actor == 'worker':
                out[f'read_{span}'] += 1
    return out
