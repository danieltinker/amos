"""Annual cases, their requirements and case-scoped uploads (v0.1.0 endpoints, moved)."""
import time

from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from ..contracts import KINDS
from ..db import Case, Client, Grant, Requirement, audit
from ..pipeline import ingest, touch_case
from ..security import staff, allowed_case
from .deps import upload_too_large, auth, error, factory_of, read_upload, require_staff, settings_of
from .serializers import case_data, requirement_brief, serialize_doc

router = APIRouter()


class RequirementRequest(BaseModel):
    kind: str
    owner_identifier: str = Field(pattern=r'^\d{9}$')
    issuer: str = Field(default='',max_length=100)
    label: str = Field(default='',max_length=120)


class RequirementAction(BaseModel):
    version: int
    reason: str = Field(min_length=2,max_length=500)


def upload_response(d, duplicate, client_view, db=None):
    out = {'receipt_id':d.id,'stored':True,'duplicate':duplicate,'document':serialize_doc(d,client_view),
           'case_id':d.case_id or (None if client_view else (d.meta or {}).get('hint_case_id')),
           'message':'הקובץ כבר התקבל. אין צורך לשלוח שוב' if duplicate else 'קיבלנו את הקובץ. הוא ממתין לבדיקת המשרד'}
    if duplicate and not client_view and db is not None:
        out['duplicate_of'] = duplicate_of(db, d)
    return out


def duplicate_of(db, d):
    """Staff only: where the earlier copy is (V5)."""
    case = db.get(Case, d.case_id) if d.case_id else None
    client = db.get(Client, case.client_id) if case else None
    return {'document_id': d.id, 'status': d.status,
            'client': {'id': client.id, 'name': client.name} if client else None,
            'year': case.year if case else None}


@router.get('/api/cases')
def cases(request:Request,year:int|None=None):
    with factory_of(request)() as db:
        a=auth(request,db);q=select(Case).order_by(Case.year.desc(),Case.id)
        if a.role=='client': q=q.join(Grant,Grant.case_id==Case.id).where(Grant.contact_id==a.actor_id)
        if year: q=q.where(Case.year==year)
        viewer=a.actor_id if a.role=='client' else None
        return [case_data(db,c,a.role=='client',viewer) for c in db.scalars(q)]


@router.get('/api/cases/{case_id}')
def get_case(case_id:str,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);allowed_case(db,a,case_id)
        c=db.get(Case,case_id)
        if not c: raise HTTPException(404,'תיק לא נמצא')
        return case_data(db,c,a.role=='client',a.actor_id if a.role=='client' else None)


@router.post('/api/cases/{case_id}/requirements')
def add_requirement(case_id:str,payload:RequirementRequest,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a)
        case=db.get(Case,case_id)
        if not case or case.closed: raise HTTPException(409,'התיק אינו פתוח')
        if payload.kind not in KINDS: raise HTTPException(422,'סוג לא מוכר')
        existing=db.scalar(select(Requirement).where(Requirement.case_id==case_id,Requirement.kind==payload.kind,
            Requirement.owner_identifier==payload.owner_identifier,Requirement.issuer==payload.issuer))
        if existing: raise HTTPException(409,'הדרישה כבר קיימת')
        r=Requirement(case_id=case_id,**payload.model_dump(exclude={'label'}),label=payload.label or KINDS[payload.kind])
        db.add(r);touch_case(db,case_id);audit(db,a.actor_id,'requirement_added',case_id,kind=payload.kind)
        db.commit();return case_data(db,case)


@router.post('/api/requirements/{requirement_id}/not-required')
def not_required(requirement_id:str,payload:RequirementAction,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);r=db.get(Requirement,requirement_id)
        if not r: raise HTTPException(404,'דרישה לא נמצאה')
        allowed_case(db,a,r.case_id)
        if a.role=='client':
            # Kept on the requirement until staff waive it or resolve the request.
            r.client_request=payload.reason
            r.client_request_at=time.time()
            audit(db,a.actor_id,'not_required_requested',r.id,reason=payload.reason)
        else:
            changed=db.execute(update(Requirement).where(Requirement.id==r.id,Requirement.version==payload.version)
                .values(status='not_required',reason=payload.reason,version=Requirement.version+1,
                        client_request='',client_request_at=0))
            if not changed.rowcount: raise HTTPException(409,'הדרישה השתנתה')
            touch_case(db,r.case_id);audit(db,a.actor_id,'requirement_waived',r.id,reason=payload.reason)
        db.commit();return {'ok':True,'pending_office_review':a.role=='client'}


class ResolveRequest(BaseModel):
    version: int
    note: str = Field(default='', max_length=500)


@router.post('/api/requirements/{requirement_id}/client-request/resolve')
def resolve_client_request(requirement_id: str, payload: ResolveRequest, request: Request):
    """Staff answer a client's "I don't have this": the item stays required; the note goes to `reason`."""
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        r = db.get(Requirement, requirement_id)
        if not r:
            raise error(404, 'not_found', 'הפריט לא נמצא')
        if not r.client_request:
            raise error(409, 'no_request', 'אין בקשה פתוחה מהלקוח לפריט זה')
        values = {'client_request': '', 'client_request_at': 0, 'version': Requirement.version + 1}
        if payload.note.strip():
            values['reason'] = payload.note.strip()
        changed = db.execute(update(Requirement).where(Requirement.id == r.id, Requirement.version == payload.version)
                             .values(**values))
        if not changed.rowcount:
            raise error(409, 'conflict', 'הפריט עודכן בינתיים; רעננו')
        touch_case(db, r.case_id)
        audit(db, a.actor_id, 'client_request_resolved', r.id, note=payload.note.strip())
        db.commit()
        db.refresh(r)
        return requirement_brief(r)


@router.post('/api/cases/{case_id}/uploads')
async def upload(case_id:str,request:Request,file:UploadFile=File(...),upload_id:str=Form(...)):
    cfg=settings_of(request)
    with factory_of(request)() as db:
        a=auth(request,db);allowed_case(db,a,case_id)
        case=db.get(Case,case_id)
        if not case or case.closed: raise HTTPException(409,'התיק אינו פתוח להעלאות')
        if len(upload_id)>100: raise HTTPException(422,'Invalid upload key')
        data=await read_upload(file,cfg.max_bytes,upload_too_large(cfg))
        source='portal' if a.role=='client' else 'office'
        try:
            d,duplicate=ingest(db,cfg,data=data,filename=file.filename or 'document',source=source,
                key=f'{a.actor_id}:{upload_id}',case_id=case_id,contact_id=a.actor_id if a.role=='client' else None,actor=a.actor_id)
        except IntegrityError:
            db.rollback();raise HTTPException(409,'העלאה מקבילה זוהתה; רעננו לפני ניסיון נוסף')
        return upload_response(d,duplicate,a.role=='client',db)
