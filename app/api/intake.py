"""Manual "add documents" upload and the office inbox (spec §7 Intake)."""
import time

from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ..db import Case, Client, Document, Intake
from ..pipeline import ingest
from ..senders import normalize_sender
from .cases import upload_response
from .deps import auth, error, factory_of, read_upload, require_staff, settings_of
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
            return case.id, {}
        return None, {'hint_client_id': client.id, 'hint_year': year}
    return None, {'hint_client_id': client.id}


@router.post('/api/intake/uploads')
async def intake_upload(request: Request, file: UploadFile = File(...), upload_id: str = Form(...),
                        channel: str = Form(...), sender: str = Form(''), client_id: str = Form(''),
                        year: int | None = Form(None)):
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
        case_id, meta = _scope_upload(db, client_id, year)
        data = await read_upload(file, cfg.max_bytes, HTTPException(413, 'הקובץ גדול מדי'))
        try:
            d, duplicate = ingest(db, cfg, data=data, filename=file.filename or 'document', source='office',
                                  key=f'{a.actor_id}:{upload_id}', case_id=case_id, contact_id=None,
                                  actor=a.actor_id, channel=channel, entry='manual',
                                  sender=normalize_sender(channel, sender), meta=meta)
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, 'העלאה מקבילה זוהתה; רעננו לפני ניסיון נוסף')
        return upload_response(d, duplicate, False)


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


def _problems(db):
    since = time.time() - PROBLEM_DAYS * 86400
    rows = db.scalars(select(Intake).where(Intake.status.in_(PROBLEM_STATUSES), Intake.created_at >= since)
                      .order_by(Intake.created_at.desc()).limit(50))
    problems = []
    for row in rows:
        channel = 'whatsapp' if row.source == 'whatsapp' else ('email' if row.key.startswith('email:') else row.source)
        address = row.sender or (row.payload or {}).get('sender', '')
        problems.append({'id': row.id, 'channel': channel, 'sender_label': sender_label(db, address),
                         'created_at': row.created_at, 'reason': row.status,
                         'detail': row.error or PROBLEM_REASONS.get(row.status, '')})
    return problems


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
