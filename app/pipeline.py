import hashlib
import json
import time
from pathlib import Path
from sqlalchemy import select, update, or_, and_
from fastapi import HTTPException
from .db import Document, Intake, Job, Requirement, Case, Grant, Packet, audit, uid
from .storage import inspect, save_original, read_original

def touch_case(db, case_id):
    db.execute(update(Case).where(Case.id==case_id).values(version=Case.version+1))
    db.execute(update(Packet).where(Packet.case_id==case_id, Packet.status.in_(['prepared','approved']))
               .values(status='stale'))

def ingest(db, settings, *, data, filename, source, key, case_id, contact_id, actor):
    existing_event = db.scalar(select(Intake).where(Intake.key==key))
    if existing_event:
        if existing_event.document_id:
            existing = db.get(Document, existing_event.document_id)
            expected_context={'case_id':case_id,'contact_id':contact_id,'sha256':hashlib.sha256(data).hexdigest()}
            if existing_event.payload != expected_context:
                raise HTTPException(409, 'מזהה ההעלאה כבר שימש לקובץ אחר')
            return existing, True
        raise HTTPException(409, 'אירוע זה כבר בטיפול')
    mime, pages = inspect(data, settings)
    sha = save_original(data, settings)
    context={'case_id':case_id,'contact_id':contact_id,'sha256':sha}
    # Scope deduplication to the authorized case; don't disclose other clients' files.
    same = db.scalar(select(Document).where(Document.sha256==sha, Document.case_id==case_id,
                    Document.contact_id==contact_id if case_id is None else True))
    if not same and case_id is None and contact_id:
        allowed = select(Grant.case_id).where(Grant.contact_id==contact_id)
        matches = list(db.scalars(select(Document).where(Document.sha256==sha,Document.case_id.in_(allowed))))
        if len(matches)==1: same=matches[0]
    if same:
        db.add(Intake(key=key,document_id=same.id,source=source,status='duplicate',payload=context))
        audit(db, actor, 'duplicate_received', same.id, source=source)
        db.commit()
        return same, True
    name = Path(filename.replace('\\','/')).name[:180] or 'document'
    doc = Document(id=uid(),case_id=case_id,contact_id=contact_id,filename=name,sha256=sha,
                   mime=mime,byte_count=len(data),pages=pages,source=source)
    db.add(doc)
    db.flush()
    db.add(Intake(key=key,document_id=doc.id,source=source,status='stored',payload=context))
    db.add(Job(document_id=doc.id))
    if case_id: touch_case(db, case_id)
    audit(db, actor, 'document_stored', doc.id, source=source, pages=pages)
    db.commit()
    return doc, False

def match(db, doc, proposal):
    if any(f.page>doc.pages or f.target_code for f in proposal.fields):
        return None, 'הפניית מקור או מיפוי יעד לא תקינים; נדרשת בדיקה'
    if not proposal.complete or sorted(set(proposal.pages_covered)) != list(range(1,doc.pages+1)):
        return None, 'חסרים עמודים או שנדרשת בדיקת שלמות'
    if not proposal.owner_identifier or not proposal.year:
        return None, 'לא זוהו בוודאות בעל המסמך או שנת המס'
    if doc.case_id:
        cases = [db.get(Case, doc.case_id)]
    elif doc.contact_id:
        cases = list(db.scalars(select(Case).join(Grant,Grant.case_id==Case.id)
                                .where(Grant.contact_id==doc.contact_id)))
    else:
        return None, 'השולח אינו מזוהה; נדרש שיוך במשרד'
    candidates = []
    for case in cases:
        if not case or case.closed or case.year != proposal.year: continue
        reqs = db.scalars(select(Requirement).where(Requirement.case_id==case.id,
            Requirement.kind==proposal.kind,Requirement.owner_identifier==proposal.owner_identifier))
        for req in reqs:
            if req.issuer and req.issuer != proposal.issuer: continue
            if req.status=='not_required': continue
            candidates.append(req)
    if len(candidates)!=1:
        return None, 'נדרש בירור של תיק, שנה, בעל מסמך או מנפיק'
    req = candidates[0]
    if req.document_id and req.document_id != doc.id:
        return None, 'כבר קיים מסמך לדרישה; ייתכן שזהו תיקון או מסמך נוסף'
    return req, ''

def process_job(factory, settings, extractor):
    now = time.time()
    with factory() as db:
        eligible = or_(Job.status=='pending', and_(Job.status=='processing',Job.lease_until<now))
        exhausted=list(db.scalars(select(Job).where(eligible,Job.attempts>=3).limit(20)))
        for item in exhausted:
            item.status='failed';item.error='Retry budget exhausted; original retained.'
            original=db.get(Document,item.document_id)
            original.status='needs_matching';original.explanation='ניסיונות העיבוד הסתיימו; נדרשת בדיקה ידנית'
        if exhausted: db.commit()
        job = db.scalar(select(Job).where(eligible,Job.attempts<3).limit(1))
        if not job: return False
        taken = db.execute(update(Job).where(Job.id==job.id,eligible).values(
                    status='processing',lease_until=now+180,attempts=Job.attempts+1))
        if taken.rowcount != 1:
            db.rollback()
            return False
        job_id, doc_id = job.id, job.document_id
        db.commit()
    try:
        with factory() as db:
            doc = db.get(Document, doc_id)
            proposal = extractor.extract(doc.sha256,read_original(doc,settings),doc.mime)
            # Sensitive WhatsApp content stays out of automatic matching/external extraction.
            if doc.source=='whatsapp' and (proposal is None or proposal.kind in ['106','867','id']):
                doc.status,doc.explanation = 'restricted','חומר רגיש או לא מזוהה: טיפול במשרד והעלאה דרך הפורטל'
            elif proposal is None:
                doc.status,doc.explanation = 'needs_matching','הקובץ נשמר. חילוץ חי טרם הוגדר; אפשר לשייך ולבדוק ידנית'
            else:
                doc.proposal = proposal.model_dump()
                req, reason = match(db,doc,proposal)
                if req:
                    # Compare-and-set prevents two concurrent documents taking the same slot.
                    updated = db.execute(update(Requirement).where(Requirement.id==req.id,
                        Requirement.version==req.version,Requirement.document_id.is_(None))
                        .values(document_id=doc.id,status='received',version=Requirement.version+1))
                    if updated.rowcount:
                        doc.case_id,doc.requirement_id,doc.status = req.case_id,req.id,'review'
                        touch_case(db,req.case_id)
                    else:
                        doc.status,doc.explanation = 'needs_matching','דרישה זו השתנתה; נדרשת בדיקה'
                else:
                    doc.status,doc.explanation = 'needs_matching',reason
            doc.version += 1
            db.get(Job,job_id).status='done'
            audit(db,'worker','document_processed',doc.id,status=doc.status,provider='fixture' if proposal else 'none')
            db.commit()
        return True
    except Exception:
        with factory() as db:
            job = db.get(Job,job_id)
            job.status='failed'
            job.error='Processing failed; original retained. Review manually.'
            doc = db.get(Document,doc_id)
            doc.status,doc.explanation='needs_matching','העיבוד נכשל; הקובץ נשמר לבדיקה ידנית'
            db.commit()
        return True
