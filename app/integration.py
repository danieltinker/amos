"""Deterministic simulator for the contract we will ask Liram to implement."""
import hashlib
import json
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .db import Case, Requirement, Document, Packet, SimulatedOperation, audit
from .contracts import LiramTaxPacket

def fingerprint(payload):
    return hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def prepare_packet(db,case_id,actor):
    case = db.get(Case,case_id)
    if not case or case.closed: raise HTTPException(409,'התיק אינו פתוח')
    reqs = list(db.scalars(select(Requirement).where(Requirement.case_id==case_id)))
    if not reqs or any(r.status not in ['approved','not_required'] for r in reqs):
        raise HTTPException(409,'כל הדרישות חייבות להיבדק ולאושר לפני הכנת חבילה')
    unresolved = db.scalar(select(Document.id).where(Document.case_id==case_id,
                          Document.status.not_in(['approved','superseded','dismissed'])).limit(1))
    if unresolved: raise HTTPException(409,'יש חומר נוסף בתיק שעדיין לא הוכרע')
    docs = [db.get(Document,r.document_id) for r in reqs if r.document_id and r.status=='approved']
    packet = LiramTaxPacket(case_id=case.id,year=case.year,case_version=case.version,
        document_versions={d.id:d.version for d in docs},fields=[
            {'document_id':d.id,'requirement_id':d.requirement_id,**f}
            for d in docs for f in d.proposal.get('approved_fields',d.proposal.get('fields',[]))])
    payload = packet.model_dump()
    sha=fingerprint(payload)
    prior=db.scalar(select(Packet).where(Packet.case_id==case.id,Packet.digest==sha))
    if prior: return prior
    row = Packet(case_id=case.id,case_version=case.version,payload=payload,digest=sha)
    try:
        db.add(row); db.flush()
        audit(db,actor,'packet_prepared',row.id,environment='simulator')
        db.commit()
    except IntegrityError:
        db.rollback()
        return db.scalar(select(Packet).where(Packet.case_id==case_id,Packet.digest==sha))
    return row

def execute_simulator(db,packet,actor,lose_response=False):
    existing = db.get(SimulatedOperation,packet.id)
    if existing:
        if existing.digest!=packet.digest: raise HTTPException(409,'Operation key conflict')
        packet.status,packet.result='verified',existing.result
        audit(db,actor,'simulator_read_back',packet.id)
        db.commit()
        return packet
    case = db.get(Case,packet.case_id)
    if case.version!=packet.case_version or packet.status not in ['approved','unknown_outcome']:
        raise HTTPException(409,'האישור אינו תקף; יש להכין ולאשר חבילה מחדש')
    result={'environment':'simulator','operation_id':packet.id,'packet_sha256':packet.digest,
            'field_count':len(packet.payload['fields']),'read_back':packet.payload,
            'financial_posting':False,'reports':[],
            'notice':'הוכחת חוזה פנימי בלבד. אין חיבור ללירם, חישוב מס או דוח רשמי.'}
    db.add(SimulatedOperation(operation_id=packet.id,digest=packet.digest,result=result))
    packet.status='unknown_outcome' if lose_response else 'verified'
    packet.result={} if lose_response else result
    audit(db,actor,'simulator_executed',packet.id,status=packet.status)
    packet_id=packet.id
    try: db.commit()
    except IntegrityError:
        db.rollback()
        packet=db.get(Packet,packet_id)
        return execute_simulator(db,packet,actor,False)
    return packet
