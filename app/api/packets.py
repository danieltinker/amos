"""Annual packet preparation and the Liram contract simulator (v0.1.0 endpoints, moved)."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from ..db import Case, Packet, audit
from ..integration import prepare_packet, execute_simulator
from ..security import staff
from .deps import auth, factory_of

router = APIRouter()


class PacketAction(BaseModel):
    action: str
    lose_response: bool = False


@router.post('/api/cases/{case_id}/packets')
def packet_prepare(case_id:str,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a);p=prepare_packet(db,case_id,a.actor_id)
        return {'id':p.id,'status':p.status,'payload':p.payload,'digest':p.digest}


@router.get('/api/packets')
def packets(request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a)
        return [{'id':p.id,'case_id':p.case_id,'status':p.status,'payload':p.payload,'result':p.result,'digest':p.digest}
                for p in db.scalars(select(Packet))]


@router.post('/api/packets/{packet_id}')
def packet_action(packet_id:str,payload:PacketAction,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a);p=db.get(Packet,packet_id)
        if not p: raise HTTPException(404,'חבילה לא נמצאה')
        if payload.action=='approve':
            if p.status!='prepared' or db.get(Case,p.case_id).version!=p.case_version:
                raise HTTPException(409,'החבילה התיישנה')
            p.status='approved';audit(db,a.actor_id,'packet_approved',p.id);db.commit()
        elif payload.action=='execute': p=execute_simulator(db,p,a.actor_id,payload.lose_response)
        else: raise HTTPException(422,'פעולה לא מוכרת')
        return {'id':p.id,'status':p.status,'result':p.result}
