"""Staff notes: the office's feedback channel (spec v0.3 section 5).

Any staff member may write a note about a document or about the system. Notes are free text
written by staff: they stay in the database, are listed only to admins, and never enter the
learning report, the audit or a log.
"""
import time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import Document, StaffNote
from .deps import auth, error, factory_of, require_staff
from .serializers import actor_name
from .staff import require_admin

router = APIRouter()


class NewNote(BaseModel):
    document_id: str | None = Field(default=None, max_length=64)
    text: str = Field(min_length=1, max_length=2000)


class NoteChange(BaseModel):
    status: Literal['open', 'closed']


def note_data(db, note: StaffNote) -> dict:
    return {'id': note.id, 'document_id': note.document_id, 'text': note.text, 'status': note.status,
            'actor_id': note.actor_id, 'by': note.actor_id, 'by_name': actor_name(db, note.actor_id), 'at': note.at,
            'closed_by': note.closed_by, 'closed_at': note.closed_at}


@router.post('/api/notes', status_code=201)
def create_note(payload: NewNote, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        text = payload.text.strip()
        if not text:
            raise error(422, 'empty_note', 'כתבו כמה מילים על הבעיה')
        if payload.document_id and not db.get(Document, payload.document_id):
            raise error(404, 'not_found', 'המסמך לא נמצא')
        note = StaffNote(document_id=payload.document_id or None, text=text, actor_id=a.actor_id)
        db.add(note)
        db.commit()
        # The writer gets back their own note, not the list (the list is for admins).
        return note_data(db, note) | {'message': 'תודה, ההערה נשמרה ותגיע למנהל/ת המערכת'}


@router.get('/api/notes')
def list_notes(request: Request, status: Literal['open', 'closed', 'all'] = 'all',
               document_id: str | None = None):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        require_admin(db, a)
        query = select(StaffNote).order_by(StaffNote.at.desc(), StaffNote.id)
        if status != 'all':
            query = query.where(StaffNote.status == status)
        if document_id:
            query = query.where(StaffNote.document_id == document_id)
        return [note_data(db, note) for note in db.scalars(query.limit(500))]


@router.patch('/api/notes/{note_id}')
def change_note(note_id: str, payload: NoteChange, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        require_admin(db, a)
        note = db.get(StaffNote, note_id)
        if not note:
            raise error(404, 'not_found', 'ההערה לא נמצאה')
        note.status = payload.status
        if payload.status == 'closed':
            note.closed_by, note.closed_at = a.actor_id, time.time()
        else:
            note.closed_by, note.closed_at = None, None
        db.commit()
        return note_data(db, note)
