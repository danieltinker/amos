from contextlib import asynccontextmanager
from pathlib import Path
import hashlib
import hmac
import json
import secrets
import threading
import time
from fastapi import FastAPI, HTTPException, Request, Response, UploadFile, File, Form
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, update, func
from sqlalchemy.exc import IntegrityError
from .config import Settings, ROOT
from .db import *
from .contracts import NewClient, Review, KINDS
from .security import digest, phone, issue_session, session_for, staff, allowed_case
from .seed import seed
from .pipeline import ingest, process_job, touch_case
from .extraction import FixtureExtractor
from .storage import read_original
from .integration import prepare_packet, execute_simulator
from . import importer

class LoginRequest(BaseModel):
    phone: str = Field(max_length=30)
class VerifyRequest(BaseModel):
    challenge_id: str
    code: str = Field(min_length=6,max_length=6)
class RequirementRequest(BaseModel):
    kind: str
    owner_identifier: str = Field(pattern=r'^\d{9}$')
    issuer: str = Field(default='',max_length=100)
    label: str = Field(default='',max_length=120)
class RequirementAction(BaseModel):
    version: int
    reason: str = Field(min_length=2,max_length=500)
class PacketAction(BaseModel):
    action: str
    lose_response: bool = False

def serialize_doc(d,client=False):
    out={k:getattr(d,k) for k in ['id','case_id','filename','mime','pages','source','status','requirement_id','version','created_at','explanation']}
    if not client: out.update(proposal=d.proposal,sha256=d.sha256,byte_count=d.byte_count,supersedes=d.supersedes)
    return out

def case_data(db,c,client_view=False):
    customer=db.get(Client,c.client_id)
    reqs=list(db.scalars(select(Requirement).where(Requirement.case_id==c.id)))
    docs=list(db.scalars(select(Document).where(Document.case_id==c.id).order_by(Document.created_at.desc())))
    requirements=[{k:getattr(r,k) for k in ['id','kind','label','issuer','status','reason','document_id','version']} |
                  ({} if client_view else {'owner_identifier':r.owner_identifier}) for r in reqs]
    result={'id':c.id,'client_id':c.client_id,'name':customer.name,'year':c.year,'version':c.version,'closed':c.closed,
            'requirements':requirements,'documents':[serialize_doc(d,client_view) for d in docs],
            'missing':sum(r.status in ['missing','needs_completion'] for r in reqs),
            'received':sum(r.status in ['received','approved'] for r in reqs),'total':len(reqs),
            'approved':sum(r.status in ['approved','not_required'] for r in reqs)}
    if not client_view:
        kinds=['mandatory_insurance','comprehensive_insurance','vehicle_license'] if customer.sector=='services' else ['arnona','business_insurance'] if customer.sector=='shop' else []
        result.update(profit_agorot=c.profit_agorot,profit_source=c.profit_source,
            suggestions=[{'kind':k,'label':KINDS[k]} for k in kinds if not any(r.kind==k for r in reqs)]
                        if c.profit_agorot is not None and c.profit_agorot>7_000_000 else [],
            client={k:getattr(customer,k) for k in ['id','name','identifier','entity_type','sector','occupation','phone','email','license','version']})
    return result

def create_app(settings=None):
    cfg=(settings or Settings()).prepare()
    engine,factory=database(cfg)
    extractor=FixtureExtractor(ROOT)
    if cfg.seed:
        with factory() as db: seed(db)
    stop=threading.Event()
    def worker():
        while not stop.is_set():
            try:
                if process_job(factory,cfg,extractor): continue
            except Exception: pass
            stop.wait(.4)
    @asynccontextmanager
    async def lifespan(app):
        thread=None
        if cfg.workers:
            thread=threading.Thread(target=worker,daemon=True);thread.start()
        yield
        stop.set()
        if thread: thread.join(timeout=3)
    app=FastAPI(title='Tik isolated test API',version='0.1.0',lifespan=lifespan)
    app.state.settings,app.state.factory,app.state.extractor=cfg,factory,extractor

    @app.middleware('http')
    async def security_headers(request,call_next):
        if request.headers.get('content-length','').isdigit() and int(request.headers['content-length'])>cfg.max_bytes+2_000_000:
            return Response('File too large',status_code=413)
        if request.method not in ['GET','HEAD','OPTIONS'] and request.headers.get('sec-fetch-site')=='cross-site':
            return Response('Cross-site request blocked',status_code=403)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['Cache-Control']='no-store'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'"
        return response

    def auth(request,db): return session_for(request,db)
    def set_session(response,token):
        response.set_cookie('tik_session',token,httponly=True,samesite='strict',max_age=cfg.session_seconds,path='/')

    @app.get('/api/health')
    def health():
        return {'status':'ok','environment':'isolated_test','live_connections':False,'version':'0.1.0'}

    @app.get('/api/capabilities')
    def capabilities():
        return {'environment':'test','storage':'persistent local private objects','database':engine.dialect.name,
            'sms':'test_outbox','whatsapp':'signed_webhook + simulator; live media disabled',
            'extraction':'exact synthetic fixtures; other files require manual review',
            'liram':'contract simulator only','production_enabled':False,'heic':False,'malware_scanner':'not configured'}

    @app.post('/api/test/staff-login')
    def test_staff_login(request:Request,response:Response,employee:int=1):
        if employee not in [1,2,3,4]: raise HTTPException(422,'Unknown test employee')
        with factory() as db:
            token,csrf=issue_session(db,cfg,'staff',f'test-employee-{employee}')
            set_session(response,token)
            return {'role':'staff','actor_id':f'test-employee-{employee}','csrf':csrf,'test_only':True}

    @app.post('/api/auth/request-code')
    def request_code(payload:LoginRequest):
        normalized=phone(payload.phone)
        with factory() as db:
            recent=db.scalar(select(func.count()).select_from(Challenge).where(
                Challenge.phone_digest==digest(normalized),Challenge.expires_at>time.time()-300))
            if recent>=5: raise HTTPException(429,'המתינו מעט לפני בקשת קוד נוסף')
            contact=db.scalar(select(Contact).where(Contact.phone==normalized,Contact.active==True))
            code=f'{secrets.randbelow(1_000_000):06d}'
            challenge=Challenge(id=uid(),contact_id=contact.id if contact else None,phone_digest=digest(normalized),
                code_digest=digest(cfg.secret+code),expires_at=time.time()+300)
            db.add(challenge);db.commit()
            # Deliberate isolated-test delivery. Never enabled outside TIK_ENV=test.
            return {'challenge_id':challenge.id,'message':'אם הפרטים מוכרים למשרד, נשלח קוד כניסה',
                    'test_outbox_code':code,'test_only':True}

    @app.post('/api/auth/verify')
    def verify(payload:VerifyRequest,response:Response):
        with factory() as db:
            c=db.get(Challenge,payload.challenge_id)
            valid=c and not c.used and c.attempts<5 and c.expires_at>time.time()
            if not valid: raise HTTPException(401,'הקוד אינו תקף או שפג תוקפו')
            changed=db.execute(update(Challenge).where(Challenge.id==c.id,Challenge.attempts==c.attempts,
                Challenge.used==False).values(attempts=Challenge.attempts+1))
            if not changed.rowcount: raise HTTPException(409,'נסו שוב')
            if not c.contact_id or not hmac.compare_digest(c.code_digest,digest(cfg.secret+payload.code)):
                db.commit();raise HTTPException(401,'הקוד אינו תקף או שפג תוקפו')
            c.used=True
            token,csrf=issue_session(db,cfg,'client',c.contact_id)
            set_session(response,token)
            return {'role':'client','csrf':csrf}

    @app.get('/api/me')
    def me(request:Request):
        with factory() as db:
            a=auth(request,db)
            return {'role':a.role,'actor_id':a.actor_id,'csrf':a.csrf,'environment':'test'}

    @app.post('/api/auth/logout')
    def logout(request:Request,response:Response):
        with factory() as db:
            a=auth(request,db);db.delete(a);db.commit()
        response.delete_cookie('tik_session',path='/')
        return {'ok':True}

    @app.get('/api/cases')
    def cases(request:Request,year:int|None=None):
        with factory() as db:
            a=auth(request,db);q=select(Case).order_by(Case.year.desc(),Case.id)
            if a.role=='client': q=q.join(Grant,Grant.case_id==Case.id).where(Grant.contact_id==a.actor_id)
            if year: q=q.where(Case.year==year)
            return [case_data(db,c,a.role=='client') for c in db.scalars(q)]

    @app.get('/api/cases/{case_id}')
    def get_case(case_id:str,request:Request):
        with factory() as db:
            a=auth(request,db);allowed_case(db,a,case_id)
            c=db.get(Case,case_id)
            if not c: raise HTTPException(404,'תיק לא נמצא')
            return case_data(db,c,a.role=='client')

    @app.post('/api/clients')
    def add_client(payload:NewClient,request:Request):
        with factory() as db:
            a=auth(request,db);staff(a)
            if any(k not in KINDS for k in payload.requirements): raise HTTPException(422,'סוג חומר לא מוכר')
            if db.scalar(select(Client).where(Client.identifier==payload.identifier)): raise HTTPException(409,'מזהה לקוח כבר קיים')
            c=Client(**payload.model_dump(exclude={'year','requirements'}));db.add(c);db.flush()
            case=Case(client_id=c.id,year=payload.year);db.add(case);db.flush()
            for k in set(payload.requirements): db.add(Requirement(case_id=case.id,kind=k,label=KINDS[k],owner_identifier=c.identifier))
            audit(db,a.actor_id,'client_created',c.id)
            db.commit();return case_data(db,case)

    @app.post('/api/cases/{case_id}/requirements')
    def add_requirement(case_id:str,payload:RequirementRequest,request:Request):
        with factory() as db:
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

    @app.post('/api/requirements/{requirement_id}/not-required')
    def not_required(requirement_id:str,payload:RequirementAction,request:Request):
        with factory() as db:
            a=auth(request,db);r=db.get(Requirement,requirement_id)
            if not r: raise HTTPException(404,'דרישה לא נמצאה')
            allowed_case(db,a,r.case_id)
            if a.role=='client':
                audit(db,a.actor_id,'not_required_requested',r.id,reason=payload.reason)
            else:
                changed=db.execute(update(Requirement).where(Requirement.id==r.id,Requirement.version==payload.version)
                    .values(status='not_required',reason=payload.reason,version=Requirement.version+1))
                if not changed.rowcount: raise HTTPException(409,'הדרישה השתנתה')
                touch_case(db,r.case_id);audit(db,a.actor_id,'requirement_waived',r.id,reason=payload.reason)
            db.commit();return {'ok':True,'pending_office_review':a.role=='client'}

    @app.post('/api/cases/{case_id}/uploads')
    async def upload(case_id:str,request:Request,file:UploadFile=File(...),upload_id:str=Form(...)):
        with factory() as db:
            a=auth(request,db);allowed_case(db,a,case_id)
            case=db.get(Case,case_id)
            if not case or case.closed: raise HTTPException(409,'התיק אינו פתוח להעלאות')
            if len(upload_id)>100: raise HTTPException(422,'Invalid upload key')
            data=bytearray()
            while chunk:=await file.read(65536):
                data.extend(chunk)
                if len(data)>cfg.max_bytes: raise HTTPException(413,'הקובץ גדול מדי')
            source='portal' if a.role=='client' else 'office'
            try:
                d,duplicate=ingest(db,cfg,data=bytes(data),filename=file.filename or 'document',source=source,
                    key=f'{a.actor_id}:{upload_id}',case_id=case_id,contact_id=a.actor_id if a.role=='client' else None,actor=a.actor_id)
            except IntegrityError:
                db.rollback();raise HTTPException(409,'העלאה מקבילה זוהתה; רעננו לפני ניסיון נוסף')
            return {'receipt_id':d.id,'stored':True,'duplicate':duplicate,'document':serialize_doc(d,a.role=='client'),
                    'message':'הקובץ כבר התקבל. אין צורך לשלוח שוב' if duplicate else 'קיבלנו את הקובץ. הוא ממתין לבדיקת המשרד'}

    @app.get('/api/documents')
    def documents(request:Request):
        with factory() as db:
            a=auth(request,db);staff(a)
            return [serialize_doc(d) for d in db.scalars(select(Document).order_by(Document.created_at.desc()))]

    @app.get('/api/documents/{document_id}/content')
    def content(document_id:str,request:Request):
        with factory() as db:
            a=auth(request,db);d=db.get(Document,document_id)
            if not d: raise HTTPException(404,'המסמך לא נמצא')
            if d.case_id: allowed_case(db,a,d.case_id,view_document=True)
            else: staff(a)
            return Response(read_original(d,cfg),media_type=d.mime,headers={'Content-Disposition':'inline'})

    @app.post('/api/documents/{document_id}/review')
    def review(document_id:str,payload:Review,request:Request):
        with factory() as db:
            a=auth(request,db);staff(a);d=db.get(Document,document_id);r=db.get(Requirement,payload.requirement_id)
            if not d or not r: raise HTTPException(404,'מסמך או דרישה לא נמצאו')
            if d.status=='queued': raise HTTPException(409,'העיבוד עדיין בתור; המתינו לסיומו')
            if d.status in ['approved','superseded']: raise HTTPException(409,'המסמך כבר אושר או הוחלף')
            if d.case_id and d.case_id!=r.case_id: raise HTTPException(409,'המסמך הגיע לתיק אחר; נדרש בירור הרשאה נפרד')
            case=db.get(Case,r.case_id)
            if case.closed: raise HTTPException(409,'התיק סגור')
            p=d.proposal
            if payload.decision=='approve' and p and (
                p.get('year')!=case.year or p.get('owner_identifier')!=r.owner_identifier or p.get('kind')!=r.kind
                or (r.issuer and p.get('issuer')!=r.issuer)):
                raise HTTPException(409,'השיוך סותר את המסמך; יש לתקן את החומר לפני אישור')
            changed=db.execute(update(Document).where(Document.id==d.id,Document.version==payload.version)
                               .values(version=Document.version+1))
            if not changed.rowcount: raise HTTPException(409,'עובדת אחרת עדכנה את המסמך; רעננו')
            if payload.decision=='request_completion':
                if not payload.reason: raise HTTPException(422,'נדרש הסבר להשלמה')
                d.status,r.status,d.explanation='needs_completion','needs_completion',payload.reason
            else:
                if p and (not p.get('complete') or set(p.get('pages_covered',[]))!=set(range(1,d.pages+1))):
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
            d.case_id,d.requirement_id=r.case_id,r.id
            r.version+=1;touch_case(db,r.case_id)
            audit(db,a.actor_id,'document_'+payload.decision,d.id,requirement_id=r.id)
            db.commit();return serialize_doc(d)

    @app.get('/api/catalog')
    def catalog(): return KINDS

    @app.get('/api/audit')
    def audit_list(request:Request):
        with factory() as db:
            a=auth(request,db);staff(a)
            return [{'id':r.id,'actor':r.actor,'action':r.action,'object_id':r.object_id,'details':r.details,'time':r.created_at}
                    for r in db.scalars(select(Audit).order_by(Audit.created_at.desc()).limit(100))]

    @app.post('/api/cases/{case_id}/packets')
    def packet_prepare(case_id:str,request:Request):
        with factory() as db:
            a=auth(request,db);staff(a);p=prepare_packet(db,case_id,a.actor_id)
            return {'id':p.id,'status':p.status,'payload':p.payload,'digest':p.digest}

    @app.get('/api/packets')
    def packets(request:Request):
        with factory() as db:
            a=auth(request,db);staff(a)
            return [{'id':p.id,'case_id':p.case_id,'status':p.status,'payload':p.payload,'result':p.result,'digest':p.digest}
                    for p in db.scalars(select(Packet))]

    @app.post('/api/packets/{packet_id}')
    def packet_action(packet_id:str,payload:PacketAction,request:Request):
        with factory() as db:
            a=auth(request,db);staff(a);p=db.get(Packet,packet_id)
            if not p: raise HTTPException(404,'חבילה לא נמצאה')
            if payload.action=='approve':
                if p.status!='prepared' or db.get(Case,p.case_id).version!=p.case_version:
                    raise HTTPException(409,'החבילה התיישנה')
                p.status='approved';audit(db,a.actor_id,'packet_approved',p.id);db.commit()
            elif payload.action=='execute': p=execute_simulator(db,p,a.actor_id,payload.lose_response)
            else: raise HTTPException(422,'פעולה לא מוכרת')
            return {'id':p.id,'status':p.status,'result':p.result}

    @app.post('/api/imports/preview')
    async def import_preview(request:Request,file:UploadFile=File(...),year:int=Form(2025)):
        with factory() as db:
            a=auth(request,db);staff(a)
            if not 2020<=year<=2100: raise HTTPException(422,'שנה לא תקינה')
            batch=importer.preview(db,await file.read(5*1024*1024+1),file.filename or '',year)
            return {'id':batch.id,'diff':batch.diff,'status':batch.status}

    @app.post('/api/imports/{batch_id}/apply')
    def import_apply(batch_id:str,request:Request):
        with factory() as db:
            a=auth(request,db);staff(a);batch=db.get(ImportBatch,batch_id)
            if not batch: raise HTTPException(404,'ייבוא לא נמצא')
            batch=importer.apply(db,batch,a.actor_id)
            return {'id':batch.id,'status':batch.status,'absent_clients_deleted':False}

    @app.post('/api/whatsapp/webhook')
    async def webhook(request:Request):
        body=await request.body()
        expected='sha256='+hmac.new(cfg.webhook_secret.encode(),body,hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected,request.headers.get('X-Hub-Signature-256','')):
            raise HTTPException(403,'Invalid signature')
        try: event=json.loads(body)
        except Exception: raise HTTPException(422,'Invalid JSON')
        with factory() as db:
            for entry in event.get('entry',[]):
                for change in entry.get('changes',[]):
                    value=change.get('value',{})
                    account=value.get('metadata',{}).get('phone_number_id','unknown')
                    for message in value.get('messages',[]):
                        if not message.get('id'): continue
                        key='wa:'+account+':'+message['id']
                        if db.scalar(select(Intake.id).where(Intake.key==key)): continue
                        # Persist media identifiers only. Live fetch is intentionally disabled.
                        kind=message.get('type')
                        media=message.get(kind,{}) if kind in ['document','image'] else {}
                        db.add(Intake(key=key,source='whatsapp',status='awaiting_connector' if media else 'non_document',
                            payload={'media_id':media.get('id'),'sender':phone(message.get('from','')),'kind':kind}))
            try: db.commit()
            except IntegrityError: db.rollback()
        return {'received':True,'files_stored':False}

    @app.post('/api/test/whatsapp')
    def test_whatsapp(request:Request,fixture:str='provident',sender:str='972500000001',message_id:str=''):
        with factory() as db:
            a=auth(request,db);staff(a)
            item=extractor.items.get(fixture)
            if not item: raise HTTPException(404,'קובץ בדיקה לא נמצא')
            contact=db.scalar(select(Contact).where(Contact.phone==phone(sender),Contact.active==True))
            grants=list(db.scalars(select(Grant).where(Grant.contact_id==contact.id))) if contact else []
            # No case is selected from the sender alone; matcher checks year, owner and requirements.
            d,dup=ingest(db,cfg,data=(ROOT/'fixtures'/item['file']).read_bytes(),filename=item['file'],
                source='whatsapp',key='test-wa:'+(message_id or uid()),case_id=None,
                contact_id=contact.id if contact else None,actor=a.actor_id)
            return {'document':serialize_doc(d),'duplicate':dup,'simulated':True}

    @app.post('/api/test/process-jobs')
    def test_jobs(request:Request):
        with factory() as db: staff(auth(request,db))
        processed=0
        while processed<50 and process_job(factory,cfg,extractor): processed+=1
        return {'processed':processed}

    @app.get('/api/test/fixtures')
    def fixtures(request:Request):
        with factory() as db: auth(request,db)
        return [{'id':k,'filename':v['file'],'label':v['label']} for k,v in extractor.items.items()]

    @app.get('/api/test/fixtures/{fixture}')
    def fixture_download(fixture:str,request:Request):
        with factory() as db: auth(request,db)
        item=extractor.items.get(fixture)
        if not item: raise HTTPException(404,'קובץ לא נמצא')
        return FileResponse(ROOT/'fixtures'/item['file'],filename=item['file'])

    static=ROOT/'dist'
    if static.exists(): app.mount('/',StaticFiles(directory=static,html=True),name='frontend')
    return app

app=create_app()
