"""Documents: list, original, preview, review and the v0.2 triage actions."""
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from .. import analysis
from .. import corrections, triage
from ..identity import identity_against
from ..contracts import Review
from ..db import Audit, Case, Document, Requirement, audit
from ..pipeline import touch_case
from ..security import staff, allowed_case
from ..filing import issuer_compatible
from ..storage import read_original
from ..warnings_he import staff_notes
from .deps import auth, error, factory_of, require_staff, settings_of
from .history import Resolver
from .serializers import client_may_open, case_data, inbox_item, requirement_brief, serialize_doc

router = APIRouter()


class AssignRequest(BaseModel):
    version: int
    client_id: str
    year: int = Field(ge=2000, le=2100)
    kind: str
    owner_identifier: str | None = Field(default=None, pattern=r'^\d{9}$')
    issuer: str | None = Field(default=None, max_length=100)
    requirement_id: str | None = None
    create_case: bool = False
    create_requirement: bool = True
    # File into a new requirement line (with `issuer`, else the document's issuer) instead of an
    # existing line of the same kind.
    new_line: bool = False
    # Replace the document already filed in that line (V3).
    replace: bool = False
    # Needed when the document's own ID numbers do not include the line's owner (V1); audited.
    override_reason: str | None = Field(default=None, min_length=5, max_length=500)
    # A new line for someone other than the case's client (principle B); audited.
    other_owner_reason: str | None = Field(default=None, min_length=5, max_length=500)
    # Moving a portal upload to another client's case (principle D); audited.
    move_reason: str | None = Field(default=None, min_length=5, max_length=500)


class VersionRequest(BaseModel):
    version: int


class UnassignRequest(BaseModel):
    version: int
    # Also remove the line this document's filing created, when nothing else uses it (N4).
    remove_created_line: bool = False


class DismissRequest(BaseModel):
    version: int
    reason: str = Field(min_length=5, max_length=500)


@router.get('/api/documents')
def documents(request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a)
        return [serialize_doc(d) for d in db.scalars(select(Document).order_by(Document.created_at.desc()))]


def _history(db, document_id):
    """This document's audit entries, oldest first, in the same shape as `/api/history` items."""
    rows = db.scalars(select(Audit).where(Audit.object_id == document_id).order_by(Audit.created_at, Audit.id))
    resolver = Resolver(db)
    return [resolver.item(row) for row in rows]


def document_detail(db, d):
    """The inbox item shape plus the staff-only evidence (spec §7)."""
    return inbox_item(db, d) | {'proposal': d.proposal, 'analysis': d.analysis, 'sha256': d.sha256,
                                'byte_count': d.byte_count, 'supersedes': d.supersedes,
                                'history': _history(db, d.id),
                                'notes': staff_notes((d.analysis or {}).get('warnings'),
                                                     (d.proposal or {}).get('warnings')),
                                'created_line': triage.created_line_of(db, d)}


@router.get('/api/documents/{document_id}')
def get_document(document_id: str, request: Request):
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        d = db.get(Document, document_id)
        if not d:
            raise error(404, 'not_found', 'המסמך לא נמצא')
        return document_detail(db, d)


def _viewable(db, a, d):
    """Staff see everything; a client only what `client_may_open` allows (principle C)."""
    if a.role == 'staff':
        return
    if not client_may_open(db, a.actor_id, d):
        raise HTTPException(403, 'אין הרשאה לתיק או למסמך')


@router.get('/api/documents/{document_id}/content')
def content(document_id:str,request:Request):
    cfg=settings_of(request)
    with factory_of(request)() as db:
        a=auth(request,db);d=db.get(Document,document_id)
        if not d: raise HTTPException(404,'המסמך לא נמצא')
        _viewable(db,a,d)
        return Response(read_original(d,cfg),media_type=d.mime,headers={'Content-Disposition':'inline'})


@router.get('/api/documents/{document_id}/preview')
def preview(document_id: str, request: Request, page: int = 1):
    cfg = settings_of(request)
    with factory_of(request)() as db:
        a = auth(request, db)
        d = db.get(Document, document_id)
        if not d:
            raise error(404, 'not_found', 'המסמך לא נמצא')
        _viewable(db, a, d)
        if page < 1 or page > d.pages:
            raise error(422, 'bad_page', 'אין עמוד כזה במסמך')
        data = read_original(d, cfg)
    return Response(_render_preview(cfg, data, d.mime, page), media_type='image/png')


def _render_preview(cfg, data, mime, page):
    """One page as PNG. In staging (`analysis_isolation == 'process'`) the rendering runs in the
    same limited child process as analysis, so a hostile file cannot hurt the web process."""
    try:
        if cfg.analysis_isolation == 'process':
            from ..analysis import engine
            try:
                return engine.render_page_isolated(data, mime, page)
            except engine.PreviewFailed as failed:
                if failed.timed_out:
                    raise error(504, 'preview_timeout', 'הצגת העמוד לקחה יותר מדי זמן; אפשר לפתוח את הקובץ המקורי')
                raise error(422, 'preview_failed', 'לא הצלחנו להציג את העמוד; אפשר לפתוח את הקובץ המקורי')
        return analysis.render_page(data, mime, page)
    except ImportError:
        raise error(501, 'preview_unavailable', 'תצוגה מקדימה אינה זמינה בשרת זה')
    except HTTPException:
        raise
    except Exception:
        raise error(422, 'preview_failed', 'לא הצלחנו להציג את העמוד; אפשר לפתוח את הקובץ המקורי')


def _contradicts(p, case, r, analysis=None):
    """A proposal value of null is not a contradiction; staff corrections win over observations.

    The issuer follows the same rule as filing (`filing.issuer_compatible`). The page text is not
    in memory here, so a match that filing established for this same requirement (recorded in
    `analysis.issuer_match`: exact, in the document's text, or chosen by staff) is honoured; a
    document moved to another requirement is judged again."""
    values = {**p, **{k: v for k, v in (p.get('staff_correction') or {}).items() if v is not None}}
    def differs(key, expected):
        return values.get(key) is not None and values.get(key) != expected
    match = (analysis or {}).get('issuer_match') or {}
    issuer_settled = match.get('requirement_id') == r.id
    issuer_differs = (bool(r.issuer) and values.get('issuer') is not None and not issuer_settled
                      and not issuer_compatible(r.issuer, values.get('issuer')))
    return (differs('year', case.year) or differs('owner_identifier', r.owner_identifier)
            or differs('kind', r.kind) or issuer_differs)


def _completion_identity(db, d, r, override_reason, actor):
    """F3: a completion request goes to the client in the portal. When the document names another
    person than the line's owner (it was filed under an identity override), the client would be
    asked to complete someone else's document, so the request needs its own recorded reason."""
    if d.requirement_id != r.id or d.status not in triage.LINKED:
        raise error(409, 'not_filed_here', 'אפשר לבקש השלמה רק על מסמך ששויך לשורה הזו ברשימה. קודם שייכו אותו')
    # W4: without a successful reading there is no evidence either way, so a reason is required.
    unread = (d.analysis or {}).get('engine') in (None, '', 'none')
    people = [] if unread else identity_against(db, d.analysis, r.owner_identifier, d.proposal, strict=True)
    if not people and not unread:
        return
    if not override_reason or len(override_reason.strip()) < triage.MIN_REASON:
        message = ('לא הצלחנו לקרוא את המסמך, ולכן לא בדקנו על שם מי הוא. כדי לבקש השלמה מהלקוח יש לכתוב סיבה'
                   if unread else 'המסמך שויך למרות ת״ז של אדם אחר. כדי לבקש השלמה מהלקוח יש לכתוב סיבה')
        raise error(409, 'identity_override_blocks_request', message)
    audit(db, actor, 'identity_override', d.id, identifiers=people, owner_identifier=r.owner_identifier,
          requirement_id=r.id, reason=override_reason.strip(), decision='request_completion')


@router.post('/api/documents/{document_id}/review')
def review(document_id:str,payload:Review,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a);d=db.get(Document,document_id);r=db.get(Requirement,payload.requirement_id)
        if not d or not r: raise HTTPException(404,'מסמך או דרישה לא נמצאו')
        if d.status=='queued': raise HTTPException(409,'העיבוד עדיין בתור; המתינו לסיומו')
        if d.status in ['approved','superseded','dismissed']: raise HTTPException(409,'המסמך כבר אושר או הוחלף')
        if d.case_id and d.case_id!=r.case_id: raise HTTPException(409,'המסמך הגיע לתיק אחר; נדרש בירור הרשאה נפרד')
        case=db.get(Case,r.case_id)
        if case.closed: raise HTTPException(409,'התיק סגור')
        p=d.proposal
        before=corrections.snapshot(db,d)
        if payload.decision=='request_completion':
            _completion_identity(db,d,r,payload.override_reason,a.actor_id)
        if payload.decision=='approve':
            triage.check_identity(db,d,r,payload.override_reason,a.actor_id)
        if payload.decision=='approve' and p and not payload.override_reason and _contradicts(p,case,r,d.analysis):
            raise HTTPException(409,'השיוך סותר את המסמך; יש לתקן את החומר לפני אישור')
        changed=db.execute(update(Document).where(Document.id==d.id,Document.version==payload.version)
                           .values(version=Document.version+1))
        if not changed.rowcount: raise HTTPException(409,'עובדת אחרת עדכנה את המסמך; רעננו')
        if payload.decision=='request_completion':
            if not payload.reason: raise HTTPException(422,'נדרש הסבר להשלמה')
            d.status,r.status,d.explanation='needs_completion','needs_completion',payload.reason
            chosen=corrections.approve_choice(db,r)
            corrections.record(db,d,before,'request_completion',a.actor_id,kind=chosen['kind'],year=chosen['year'],
                               owner=chosen['owner'],requirement_id=chosen['requirement_id'])
        else:
            complete=payload.confirm_complete or (p.get('complete') and set(p.get('pages_covered',[]))==set(range(1,d.pages+1)))
            if p and not complete:
                raise HTTPException(409,'לא אושרה שלמות המסמך')
            if r.document_id and r.document_id!=d.id:
                previous=db.get(Document,r.document_id)
                previous.status='superseded';previous.version+=1;d.supersedes=previous.id
            d.status,r.status='approved','approved'
            values=[f.model_dump() for f in payload.fields] if payload.fields is not None else p.get('fields',[])
            if any(f.get('target_code') for f in values): raise HTTPException(422,'מיפוי לירם טרם אומת; אין קוד יעד מאושר')
            if any(f.get('page',0)<1 or f.get('page',0)>d.pages for f in values):
                raise HTTPException(422,'הפניית מקור לעמוד שאינו קיים')
            d.proposal={**p,'approved_fields':values,'reviewed_by':a.actor_id,'reviewed_at':time.time()}
            r.document_id=d.id
            chosen=corrections.approve_choice(db,r)
            corrections.record(db,d,before,'approve',a.actor_id,kind=chosen['kind'],year=chosen['year'],
                               owner=chosen['owner'],requirement_id=chosen['requirement_id'])
        d.case_id,d.requirement_id=r.case_id,r.id
        r.version+=1;touch_case(db,r.case_id)
        audit(db,a.actor_id,'document_'+payload.decision,d.id,requirement_id=r.id,
              override_reason=payload.override_reason,confirm_complete=payload.confirm_complete)
        db.commit();return serialize_doc(d)


@router.post('/api/documents/{document_id}/assign')
def assign(document_id: str, payload: AssignRequest, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        doc, case, req, created, replaced = triage.assign(db, document_id, payload, a.actor_id)
        return {'document': document_detail(db, doc), 'case': case_data(db, case),
                'requirement': requirement_brief(req), 'created': created, 'replaced': replaced}


class ReopenRequest(BaseModel):
    version: int
    reason: str = Field(min_length=5, max_length=500)


@router.post('/api/documents/{document_id}/reopen')
def reopen(document_id: str, payload: ReopenRequest, request: Request):
    """An approved document back to review (V4), with a reason kept in the audit."""
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        return document_detail(db, triage.reopen(db, document_id, payload.version, payload.reason, a.actor_id))


@router.post('/api/documents/{document_id}/unassign')
def unassign(document_id: str, payload: UnassignRequest, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        return document_detail(db, triage.unassign(db, document_id, payload.version, a.actor_id,
                                                   payload.remove_created_line))


@router.post('/api/documents/{document_id}/dismiss')
def dismiss(document_id: str, payload: DismissRequest, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        return document_detail(db, triage.dismiss(db, document_id, payload.version, payload.reason, a.actor_id))


@router.post('/api/documents/{document_id}/reanalyze')
def reanalyze(document_id: str, payload: VersionRequest, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        return document_detail(db, triage.reanalyze(db, document_id, payload.version, a.actor_id))


@router.post('/api/documents/{document_id}/restore')
def restore(document_id: str, payload: VersionRequest, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        doc = triage.restore(db, document_id, payload.version, a.actor_id, settings_of(request))
        return document_detail(db, doc)


@router.get('/api/audit')
def audit_list(request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a)
        return [{'id':r.id,'actor':r.actor,'action':r.action,'object_id':r.object_id,'details':r.details,'time':r.created_at}
                for r in db.scalars(select(Audit).order_by(Audit.created_at.desc()).limit(100))]
