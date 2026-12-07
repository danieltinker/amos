"""Client-list import: preview, then explicit apply (v0.1.0 endpoints, moved)."""
from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form

from ..db import ImportBatch
from ..security import staff
from .. import importer
from .deps import auth, factory_of, settings_of

router = APIRouter()


@router.post('/api/imports/preview')
async def import_preview(request:Request,file:UploadFile=File(...),year:int=Form(2025),
                         sheet:str|None=Form(default=None,max_length=100),
                         id_column:str|None=Form(default=None,max_length=3)):
    """`rejected` lists the rows that will not be imported ({row, reason_code}); the good rows
    are imported only by an explicit apply."""
    with factory_of(request)() as db:
        a=auth(request,db);staff(a)
        if not 2020<=year<=2100: raise HTTPException(422,'שנה לא תקינה')
        # Staging rejects IDs that fail the check digit; test keeps the synthetic ones (with a warning).
        batch=importer.preview(db,await file.read(5*1024*1024+1),file.filename or '',year,sheet or None,
                               strict=not settings_of(request).is_test,id_column=id_column or None)
        return {'id':batch.id,'diff':batch.diff,'status':batch.status,'rejected':batch.diff.get('rejected',[]),'warnings':batch.diff.get('warnings',[]),
                'sheet':batch.diff.get('sheet'),'sheets':batch.diff.get('sheets',[])}


@router.post('/api/imports/{batch_id}/apply')
def import_apply(batch_id:str,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a);batch=db.get(ImportBatch,batch_id)
        if not batch: raise HTTPException(404,'ייבוא לא נמצא')
        batch=importer.apply(db,batch,a.actor_id)
        return {'id':batch.id,'status':batch.status,'absent_clients_deleted':False}
