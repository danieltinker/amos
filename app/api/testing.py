"""Test-environment tools. Registered only when TIK_ENV=test (spec §7)."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select

from ..config import ROOT
from ..db import Contact, uid
from ..pipeline import ingest, process_job
from ..security import phone, staff
from .deps import auth, factory_of, runtime_of, settings_of
from .serializers import serialize_doc

router = APIRouter()


@router.post('/api/test/whatsapp')
def test_whatsapp(request:Request,fixture:str='provident',sender:str='972500000001',message_id:str=''):
    cfg,runtime=settings_of(request),runtime_of(request)
    with factory_of(request)() as db:
        a=auth(request,db);staff(a)
        item=runtime.extractor.items.get(fixture)
        if not item: raise HTTPException(404,'קובץ בדיקה לא נמצא')
        contact=db.scalar(select(Contact).where(Contact.phone==phone(sender),Contact.active==True))
        # No case is selected from the sender alone; matcher checks year, owner and requirements.
        d,dup=ingest(db,cfg,data=(ROOT/'fixtures'/item['file']).read_bytes(),filename=item['file'],
            source='whatsapp',key='test-wa:'+(message_id or uid()),case_id=None,
            contact_id=contact.id if contact else None,actor=a.actor_id,sender=phone(sender))
        return {'document':serialize_doc(d),'duplicate':dup,'simulated':True}


@router.post('/api/test/process-jobs')
def test_jobs(request:Request):
    cfg,runtime=settings_of(request),runtime_of(request)
    with factory_of(request)() as db: staff(auth(request,db))
    processed=0
    while processed<50 and process_job(runtime.factory,cfg,runtime.extractor,runtime.analyzer,runtime.external):
        processed+=1
    return {'processed':processed}


@router.get('/api/test/fixtures')
def fixtures(request:Request):
    with factory_of(request)() as db: auth(request,db)
    return [{'id':k,'filename':v['file'],'label':v['label']} for k,v in runtime_of(request).extractor.items.items()]


@router.get('/api/test/fixtures/{fixture}')
def fixture_download(fixture:str,request:Request):
    with factory_of(request)() as db: auth(request,db)
    item=runtime_of(request).extractor.items.get(fixture)
    if not item: raise HTTPException(404,'קובץ לא נמצא')
    return FileResponse(ROOT/'fixtures'/item['file'],filename=item['file'])
