"""Manual "add documents" upload and the office inbox (spec §7 Intake)."""
import time

from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ..db import Case, Client, Document, Intake, Requirement, audit
from ..pipeline import ingest
from ..senders import normalize_sender
from .cases import upload_response
from .deps import upload_too_large, auth, error, factory_of, read_upload, require_staff, settings_of
from .serializers import inbox_item, sender_label

router = APIRouter()

MANUAL_CHANNELS = ('paper', 'email', 'whatsapp')
TABS = {
    'todo': ('queued', 'needs_matching', 'restricted'),
    'review': ('review', 'needs_completion'),
    'done': ('approved', 'dismissed', 'superseded'),
}
DONE_LIMIT = 100
PROBLEM_DAYS = 14
PROBLEM_STATUSES = ('failed', 'non_document')
PROBLEM_REASONS = {'failed': 'הורדת הקובץ נכשלה', 'non_document': 'ההודעה לא כללה קובץ שאפשר לקלוט'}


def _scope_upload(db, client_id, year):
    """`client_id` + `year` of an existing open case scopes the upload; `client_id` alone is a hint."""
    if not client_id:
        return None, {}
    client = db.get(Client, client_id)
    if not client:
        raise error(404, 'not_found', 'הלקוח לא נמצא')
    if year:
        case = db.scalar(select(Case).where(Case.client_id == client.id, Case.year == year))
        if case and not case.closed:
            # A hint until someone files it (principle C): not stored in the case, so the client's
            # portal never sees it, and matched only against this case.
            return None, {'hint_client_id': client.id, 'hint_year': year, 'hint_case_id': case.id}
        return None, {'hint_client_id': client.id, 'hint_year': year}
    return None, {'hint_client_id': client.id}


def _hint_line(db, requirement_id, actor):
    """Staff chose a line on the client page (V14): kept as a hint, checked after reading."""
    req = db.get(Requirement, requirement_id)
    if not req:
        raise error(404, 'not_found', 'הפריט ברשימה לא נמצא')
    case = db.get(Case, req.case_id)
    if not case or case.closed:
        raise error(409, 'case_closed', 'התיק של הפריט סגור')
    return {'hint_requirement_id': req.id, 'hint_client_id': case.client_id, 'hint_year': case.year,
            'hint_case_id': case.id, 'hint_by': actor}


@router.post('/api/intake/uploads')
async def intake_upload(request: Request, file: UploadFile = File(...), upload_id: str = Form(...),
                        channel: str = Form(...), sender: str = Form(''), client_id: str = Form(''),
                        year: int | None = Form(None), requirement_id: str = Form('')):
    cfg = settings_of(request)
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        if channel not in MANUAL_CHANNELS:
            raise error(422, 'bad_channel', 'יש לבחור איך המסמך הגיע: מייל, וואטסאפ או במשרד')
        if not upload_id or len(upload_id) > 100:
            raise error(422, 'bad_upload_id', 'מזהה העלאה לא תקין')
        if len(sender) > 200:
            raise error(422, 'bad_sender', 'פרטי השולח ארוכים מדי')
        if requirement_id:
            case_id, meta = None, _hint_line(db, requirement_id, a.actor_id)
        else:
            case_id, meta = _scope_upload(db, client_id, year)
        data = await read_upload(file, cfg.max_bytes, upload_too_large(cfg))
        try:
            d, duplicate = ingest(db, cfg, data=data, filename=file.filename or 'document', source='office',
                                  key=f'{a.actor_id}:{upload_id}', case_id=case_id, contact_id=None,
                                  actor=a.actor_id, channel=channel, entry='manual',
                                  sender=normalize_sender(channel, sender), meta=meta)
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, 'העלאה מקבילה זוהתה; רעננו לפני ניסיון נוסף')
        return upload_response(d, duplicate, False, db)


def _filtered(query, channel, q):
    if channel:
        query = query.where(Document.channel == channel)
    if q:
        like = f'%{q.strip()}%'
        matching_clients = select(Case.id).join(Client, Client.id == Case.client_id).where(
            or_(Client.name.ilike(like), Client.identifier.ilike(like), Client.phone.ilike(like),
                Client.email.ilike(like)))
        query = query.where(or_(Document.filename.ilike(like), Document.sender.ilike(like),
                                Document.case_id.in_(matching_clients)))
    return query


def _counts(db):
    counts = {}
    for tab, statuses in TABS.items():
        counts[tab] = db.scalar(select(func.count()).select_from(Document).where(Document.status.in_(statuses)))
    return counts


PROBLEM_TEXT = {
    'email_no_attachments': 'הגיעה הודעת מייל בלי קובץ מצורף. אם נשלח קישור, הורידו את הקובץ והוסיפו אותו ב"הוספת מסמכים".',
    'email_nothing_usable': 'הגיעה הודעת מייל, אבל אף קובץ בה לא נקלט (הסיבה בפירוט). בקשו מהשולח PDF או תמונה.',
    'email_too_large': 'הודעת מייל גדולה מדי ולא נקלטה. היא נשארה בתיבת הדואר; שמרו ממנה את הקבצים והוסיפו אותם ידנית.',
    'email_not_stored': 'הודעת מייל לא נקלטה בגלל שגיאה חוזרת. היא נשארה בתיבת הדואר; פתחו אותה והוסיפו את הקבצים ידנית.',
    'attachment_refused': 'קובץ מצורף לא נשמר (הסיבה בפירוט). בקשו מהשולח עותק תקין.',
    'attachment_unsupported': 'קובץ מצורף מסוג שאיננו קוראים לא נקלט. בקשו מהשולח PDF או תמונה.',
    'whatsapp_not_a_file': 'בוואטסאפ הגיעה הודעה בלי קובץ (טקסט, הקלטה או מיקום). אם צריך מסמך, בקשו לשלוח אותו כקובץ.',
    'whatsapp_download_failed': 'קובץ שנשלח בוואטסאפ לא הורד. בקשו מהשולח לשלוח אותו שוב, או הוסיפו אותו ידנית.',
    'failed': 'קליטה של קובץ נכשלה. הוסיפו אותו ידנית ב"הוספת מסמכים".',
    'non_document': 'הגיע משהו שאינו קובץ שאפשר לקלוט. אם צריך מסמך, בקשו אותו שוב.',
}
# Only these can succeed if tried again (V13): a message that failed to store, a failed download.
RETRIABLE_PROBLEMS = {'email_not_stored', 'whatsapp_download_failed'}
EMAIL_MESSAGE_REASONS = {'no_attachments': 'email_no_attachments', 'nothing_usable': 'email_nothing_usable',
                         'too_large': 'email_too_large', 'failed': 'email_not_stored'}


def problem_reason(row) -> str:
    """A stable code for what went wrong (V10)."""
    payload = row.payload or {}
    if row.source == 'whatsapp':
        return 'whatsapp_download_failed' if row.status == 'failed' else 'whatsapp_not_a_file'
    if payload.get('type') == 'email_message':
        return EMAIL_MESSAGE_REASONS.get(payload.get('reason'), 'email_not_stored')
    if payload.get('type') == 'email_attachment':
        return 'attachment_refused' if row.status == 'failed' else 'attachment_unsupported'
    return row.status


def _problems(db):
    since = time.time() - PROBLEM_DAYS * 86400
    rows = db.scalars(select(Intake).where(Intake.status.in_(PROBLEM_STATUSES), Intake.created_at >= since,
                                           Intake.acknowledged_at == 0)
                      .order_by(Intake.created_at.desc()).limit(50))
    problems = []
    for row in rows:
        channel = 'whatsapp' if row.source == 'whatsapp' else ('email' if row.key.startswith('email:') else row.source)
        address = row.sender or (row.payload or {}).get('sender', '')
        reason = problem_reason(row)
        problems.append({'id': row.id, 'channel': channel, 'sender_label': sender_label(db, address),
                         'created_at': row.created_at, 'status': row.status, 'reason': reason,
                         'reason_text': PROBLEM_TEXT.get(reason, PROBLEM_TEXT['failed']),
                         'retriable': reason in RETRIABLE_PROBLEMS,
                         'detail': row.error or PROBLEM_REASONS.get(row.status, '')})
    return problems


@router.post('/api/intake/{intake_id}/acknowledge')
def acknowledge(intake_id: str, request: Request):
    """Staff mark a problem as handled; it leaves the list (V10). Idempotent."""
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        row = db.get(Intake, intake_id)
        if row is None or row.status not in PROBLEM_STATUSES:
            raise error(404, 'not_found', 'הבעיה לא נמצאה')
        if not row.acknowledged_at:
            row.acknowledged_at = time.time()
            audit(db, a.actor_id, 'problem_acknowledged', row.id, reason=problem_reason(row))
            db.commit()
        return {'id': row.id, 'acknowledged_at': row.acknowledged_at}


@router.get('/api/inbox')
def inbox(request: Request, tab: str = 'todo', channel: str = '', q: str = '', limit: int = 50, offset: int = 0):
    if tab not in TABS:
        raise error(422, 'bad_tab', 'לשונית לא מוכרת')
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    if tab == 'done':
        limit = min(limit, DONE_LIMIT)
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        query = _filtered(select(Document).where(Document.status.in_(TABS[tab])), channel, q)
        rows = db.scalars(query.order_by(Document.created_at.desc()).offset(offset).limit(limit))
        items = [inbox_item(db, d) for d in rows]
        problems = _problems(db)
        return {'counts': _counts(db) | {'problems': len(problems)}, 'items': items, 'problems': problems}
