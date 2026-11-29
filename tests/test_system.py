from pathlib import Path
from io import BytesIO
import hashlib
import hmac
import json
import time
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from app.main import create_app
from app.config import Settings, ROOT
from app.db import Document, Requirement, Case, Grant, Contact, Challenge, Job, SimulatedOperation, Packet

CASE='demo-maya-2025'

@pytest.fixture
def env(tmp_path):
    settings=Settings(data_dir=tmp_path,workers=False)
    app=create_app(settings)
    with TestClient(app) as client:
        yield app,client

def staff(client,n=1):
    r=client.post('/api/test/staff-login',params={'employee':n})
    assert r.status_code==200
    client.headers['X-CSRF-Token']=r.json()['csrf']

def portal(client,number='0500000001'):
    challenge=client.post('/api/auth/request-code',json={'phone':number}).json()
    r=client.post('/api/auth/verify',json={'challenge_id':challenge['challenge_id'],'code':challenge['test_outbox_code']})
    if r.status_code==200: client.headers['X-CSRF-Token']=r.json()['csrf']
    return r

def upload(client,key='106',case=CASE,token=None,data=None):
    content=data if data is not None else (ROOT/'fixtures'/(key+'.pdf')).read_bytes()
    return client.post('/api/cases/'+case+'/uploads',data={'upload_id':token or str(time.time_ns())},
                       files={'file':(key+'.pdf',content,'application/pdf')})

def drain(client):
    staff(client)
    r=client.post('/api/test/process-jobs');assert r.status_code==200

def doc(client,id): return next(x for x in client.get('/api/documents').json() if x['id']==id)

def approve(client,id,requirement=None):
    d=doc(client,id)
    return client.post('/api/documents/'+id+'/review',json={
        'version':d['version'],'requirement_id':requirement or d['requirement_id'],'decision':'approve'})

def complete_case(client):
    staff(client)
    for kind in ['106','provident']:
        id=upload(client,kind).json()['receipt_id'];drain(client)
        assert approve(client,id).status_code==200

def test_production_cannot_be_enabled(tmp_path):
    with pytest.raises(RuntimeError): create_app(Settings(data_dir=tmp_path,environment='production'))

def test_no_anonymous_case_access(env):
    _,c=env
    assert c.get('/api/cases').status_code==401
    assert c.get('/api/documents/not-there/content').status_code==401

def test_phone_verification_and_unknown_contact(env):
    _,c=env
    assert portal(c,'0500009999').status_code==401
    assert portal(c).status_code==200
    assert {x['client_id'] for x in c.get('/api/cases').json()}=={'demo-maya'}

def test_otp_one_time_and_expiry(env):
    app,c=env
    p=c.post('/api/auth/request-code',json={'phone':'0500000001'}).json()
    body={'challenge_id':p['challenge_id'],'code':p['test_outbox_code']}
    assert c.post('/api/auth/verify',json=body).status_code==200
    assert c.post('/api/auth/verify',json=body).status_code==401
    p=c.post('/api/auth/request-code',json={'phone':'0500000001'}).json()
    with app.state.factory() as db:
        db.get(Challenge,p['challenge_id']).expires_at=0;db.commit()
    assert c.post('/api/auth/verify',json={'challenge_id':p['challenge_id'],'code':p['test_outbox_code']}).status_code==401

def test_otp_attempt_limit(env):
    _,c=env
    p=c.post('/api/auth/request-code',json={'phone':'0500000001'}).json()
    wrong='000000' if p['test_outbox_code']!='000000' else '111111'
    for _ in range(5): assert c.post('/api/auth/verify',json={'challenge_id':p['challenge_id'],'code':wrong}).status_code==401
    assert c.post('/api/auth/verify',json={'challenge_id':p['challenge_id'],'code':p['test_outbox_code']}).status_code==401

def test_cross_case_authorization(env):
    _,c=env;portal(c)
    assert c.get('/api/cases/demo-noam-2025').status_code==403
    assert upload(c,case='demo-noam-2025').status_code==403
    assert c.get('/api/documents').status_code==403

def test_revoked_contact_cannot_use_session(env):
    app,c=env;portal(c)
    with app.state.factory() as db:
        db.get(Contact,'demo-maya-contact').active=False;db.commit()
    assert c.get('/api/cases').status_code==401

def test_csrf_required(env):
    _,c=env;portal(c);c.headers.pop('X-CSRF-Token')
    assert upload(c).status_code==403

def test_store_real_bytes_and_pages(env):
    app,c=env;portal(c)
    r=upload(c);assert r.status_code==200,r.text
    d=r.json()['document'];assert d['pages']==2 and r.json()['stored']
    assert c.get('/api/documents/'+d['id']+'/content').content==(ROOT/'fixtures/106.pdf').read_bytes()
    assert len(list((app.state.settings.data_dir/'objects').iterdir()))==1

def test_restart_preserves_receipt(env):
    app,c=env;portal(c);r=upload(c).json()
    reopened=create_app(Settings(data_dir=app.state.settings.data_dir,workers=False))
    with TestClient(reopened) as other:
        portal(other)
        assert r['receipt_id'] in [d['id'] for d in other.get('/api/cases/'+CASE).json()['documents']]

def test_idempotency_and_changed_payload(env):
    _,c=env;portal(c)
    first=upload(c,token='one');second=upload(c,token='one')
    assert first.json()['receipt_id']==second.json()['receipt_id']
    assert second.json()['duplicate']
    assert upload(c,'provident',token='one').status_code==409

def test_same_file_different_upload_key_deduplicates(env):
    _,c=env;portal(c)
    assert upload(c).json()['receipt_id']==upload(c).json()['receipt_id']

def test_portal_whatsapp_deduplication(env):
    _,c=env;portal(c)
    id=upload(c,'provident').json()['receipt_id'];drain(c)
    r=c.post('/api/test/whatsapp?fixture=provident&message_id=cross-channel').json()
    assert r['duplicate'] and r['document']['id']==id
    assert c.post('/api/test/whatsapp?fixture=provident&message_id=cross-channel').json()['duplicate']

def test_auto_match_does_not_approve(env):
    _,c=env;portal(c);id=upload(c).json()['receipt_id'];drain(c)
    d=doc(c,id);assert d['status']=='review' and d['requirement_id']==CASE+'-106'
    r=c.get('/api/cases/'+CASE).json();assert r['received']==1 and r['approved']==0
    assert c.post('/api/cases/'+CASE+'/packets').status_code==409

@pytest.mark.parametrize('fixture',['106-old-year','106-other-person','106-employer-b','partial'])
def test_mismatch_does_not_complete_requirement(env,fixture):
    _,c=env;portal(c);id=upload(c,fixture).json()['receipt_id'];drain(c)
    assert doc(c,id)['status']=='needs_matching'
    assert c.get('/api/cases/'+CASE).json()['received']==0

def test_two_employers_remain_separate(env):
    _,c=env;staff(c)
    r=c.post('/api/cases/'+CASE+'/requirements',json={'kind':'106','owner_identifier':'000000001','issuer':'EMPLOYER-B'})
    assert r.status_code==200
    upload(c);drain(c)
    reqs=c.get('/api/cases/'+CASE).json()['requirements']
    assert next(r for r in reqs if r['issuer']=='EMPLOYER-B')['status']=='missing'

def test_unknown_sender_queues_without_case(env):
    _,c=env;staff(c)
    r=c.post('/api/test/whatsapp?fixture=provident&sender=972500009999').json();drain(c)
    d=doc(c,r['document']['id']);assert d['case_id'] is None and d['status']=='needs_matching'

def test_sensitive_whatsapp_attachment_is_restricted(env):
    _,c=env;staff(c)
    r=c.post('/api/test/whatsapp?fixture=106').json();drain(c)
    assert doc(c,r['document']['id'])['status']=='restricted'

def test_whatsapp_retry_after_match(env):
    _,c=env;staff(c)
    r=c.post('/api/test/whatsapp?fixture=provident&message_id=again').json();drain(c)
    s=c.post('/api/test/whatsapp?fixture=provident&message_id=again')
    assert s.status_code==200 and s.json()['document']['id']==r['document']['id']

def test_webhook_signature_and_duplicate(env):
    app,c=env
    payload={'entry':[{'changes':[{'value':{'metadata':{'phone_number_id':'test'},'messages':[{
      'id':'msg-1','from':'972500000001','type':'document','document':{'id':'media-1'}}]}}]}]}
    raw=json.dumps(payload).encode()
    assert c.post('/api/whatsapp/webhook',content=raw).status_code==403
    signature='sha256='+hmac.new(app.state.settings.webhook_secret.encode(),raw,hashlib.sha256).hexdigest()
    for _ in range(2):
        r=c.post('/api/whatsapp/webhook',content=raw,headers={'X-Hub-Signature-256':signature})
        assert r.status_code==200 and r.json()['files_stored'] is False
    from app.db import Intake
    with app.state.factory() as db: assert db.scalar(select(func.count()).select_from(Intake))==1

@pytest.mark.parametrize('data',[b'',b'<script>alert(1)</script>',b'%PDF-1.7 corrupt',b'PK\x03\x04invalid'])
def test_bad_files_do_not_create_documents(env,data):
    app,c=env;portal(c)
    assert upload(c,data=data).status_code==422
    with app.state.factory() as db: assert db.scalar(select(func.count()).select_from(Document))==0

def test_encrypted_and_active_pdf_rejected(env):
    from pypdf import PdfWriter
    _,c=env;portal(c)
    for kind in ['encrypted','javascript']:
        writer=PdfWriter();writer.add_blank_page(100,100)
        if kind=='encrypted': writer.encrypt('secret')
        else: writer.add_js('alert(1)')
        out=BytesIO();writer.write(out)
        assert upload(c,data=out.getvalue()).status_code==422

def test_unrecognized_safe_file_goes_to_manual_review(env):
    from pypdf import PdfWriter
    _,c=env;portal(c)
    w=PdfWriter();w.add_blank_page(300,300);b=BytesIO();w.write(b)
    id=upload(c,data=b.getvalue()).json()['receipt_id'];drain(c)
    assert doc(c,id)['status']=='needs_matching' and not doc(c,id)['proposal']

def test_partial_batch_preserves_success(env):
    _,c=env;portal(c)
    ok=upload(c,'provident').json()['receipt_id']
    assert upload(c,data=b'bad').status_code==422
    assert ok in [d['id'] for d in c.get('/api/cases/'+CASE).json()['documents']]

def test_concurrent_approval_conflict(env):
    _,c=env;staff(c);id=upload(c).json()['receipt_id'];drain(c)
    stale=doc(c,id)
    assert approve(c,id).status_code==200
    r=c.post('/api/documents/'+id+'/review',json={'version':stale['version'],'requirement_id':stale['requirement_id'],'decision':'approve'})
    assert r.status_code==409

def test_corrected_document_invalidates_packet(env):
    app,c=env;complete_case(c)
    packet=c.post('/api/cases/'+CASE+'/packets').json()
    corrected=upload(c,'106-corrected').json()['receipt_id'];drain(c)
    assert doc(c,corrected)['status']=='needs_matching'
    assert approve(c,corrected,CASE+'-106').status_code==200
    assert any(x['status']=='superseded' for x in c.get('/api/documents').json())
    assert c.post('/api/packets/'+packet['id'],json={'action':'approve'}).status_code==409

def test_client_cannot_waive_requirement(env):
    _,c=env;portal(c)
    r=c.post('/api/requirements/'+CASE+'-106/not-required',json={'version':1,'reason':'אין לי'})
    assert r.status_code==200 and r.json()['pending_office_review']
    assert c.get('/api/cases/'+CASE).json()['missing']==2

def test_prepare_approve_execute_and_readback(env):
    app,c=env;complete_case(c)
    p=c.post('/api/cases/'+CASE+'/packets').json()
    assert c.post('/api/packets/'+p['id'],json={'action':'execute'}).status_code==409
    assert c.post('/api/packets/'+p['id'],json={'action':'approve'}).status_code==200
    r=c.post('/api/packets/'+p['id'],json={'action':'execute','lose_response':True}).json()
    assert r['status']=='unknown_outcome'
    r=c.post('/api/packets/'+p['id'],json={'action':'execute'}).json()
    assert r['status']=='verified' and not r['result']['financial_posting']
    assert r['result']['packet_sha256']==p['digest']
    c.post('/api/packets/'+p['id'],json={'action':'execute'})
    with app.state.factory() as db: assert db.scalar(select(func.count()).select_from(SimulatedOperation))==1

def test_source_codes_are_not_liram_mapping(env):
    _,c=env;complete_case(c)
    p=c.post('/api/cases/'+CASE+'/packets').json()['payload']
    assert p['mapping_version']=='UNVERIFIED-LIRAM-MAPPING'
    assert all(f.get('target_code') is None for f in p['fields'])

def test_profit_threshold_is_strict_and_unknown_is_not_zero(env):
    app,c=env;staff(c)
    for amount,has_suggestions in [(7_000_000,False),(7_000_001,True),(None,False)]:
        with app.state.factory() as db:
            db.get(Case,CASE).profit_agorot=amount;db.commit()
        assert bool(c.get('/api/cases/'+CASE).json()['suggestions'])==has_suggestions

def test_import_is_previewed_idempotent_and_never_deletes_absent(env):
    _,c=env;staff(c)
    r=c.post('/api/imports/preview',data={'year':'2025'},files={'file':('customers.csv',(ROOT/'fixtures/customers-example.csv').read_bytes())})
    assert r.status_code==200,r.text
    batch=r.json();assert len(batch['diff']['added'])==1 and len(batch['diff']['absent'])==2
    assert len(c.get('/api/cases?year=2025').json())==3
    for _ in range(2): assert c.post('/api/imports/'+batch['id']+'/apply').status_code==200
    assert len(c.get('/api/cases?year=2025').json())==4

def test_import_rejects_duplicate_identifiers(env):
    _,c=env;staff(c)
    raw=b'identifier,name\n000000001,A\n000000001,B\n'
    assert c.post('/api/imports/preview',files={'file':('x.csv',raw)}).status_code==422

def test_four_staff_sessions_and_stale_version(env):
    app,c=env;staff(c);id=upload(c).json()['receipt_id'];drain(c);d=doc(c,id)
    def act(n):
        with TestClient(app) as other:
            staff(other,n)
            return other.post('/api/documents/'+id+'/review',json={'version':d['version'],'requirement_id':d['requirement_id'],'decision':'approve'}).status_code
    with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(act,[1,2,3,4]))
    assert results.count(200)==1 and results.count(409)==3

def test_receipt_is_not_given_a_vat_deduction(env):
    _,c=env;staff(c)
    id=upload(c,'receipt').json()['receipt_id'];drain(c)
    d=doc(c,id)
    assert d['status']=='needs_matching'
    assert not any(f.get('target_code') for f in d['proposal']['fields'])
    assert not any('vat_deductible' in f for f in d['proposal']['fields'])

def test_out_of_range_source_page_is_rejected(env):
    _,c=env;staff(c);id=upload(c).json()['receipt_id'];drain(c);d=doc(c,id)
    fields=d['proposal']['fields'];fields[0]['page']=99
    r=c.post('/api/documents/'+id+'/review',json={'version':d['version'],'requirement_id':d['requirement_id'],'fields':fields})
    assert r.status_code==422 and doc(c,id)['status']=='review'

def test_model_output_cannot_choose_destination_or_tools():
    from app.contracts import Proposal
    from pydantic import ValidationError
    p=json.loads((ROOT/'fixtures/manifest.json').read_text())['106']['proposal']
    p['execute_sql']='DELETE FROM clients'
    with pytest.raises(ValidationError): Proposal.model_validate(p)

def test_model_failure_keeps_original_for_manual_review(env):
    from app.pipeline import process_job
    app,c=env;staff(c);id=upload(c).json()['receipt_id']
    class Failed:
        def extract(self,*args): raise RuntimeError('provider unavailable')
    assert process_job(app.state.factory,app.state.settings,Failed())
    assert doc(c,id)['status']=='needs_matching'
    assert c.get('/api/documents/'+id+'/content').status_code==200

def test_expired_job_lease_is_recovered(env):
    app,c=env;staff(c);id=upload(c).json()['receipt_id']
    with app.state.factory() as db:
        j=db.scalar(select(Job).where(Job.document_id==id));j.status='processing';j.lease_until=0;j.attempts=1;db.commit()
    drain(c);assert doc(c,id)['status']=='review'

def test_exhausted_job_goes_to_visible_manual_queue(env):
    app,c=env;staff(c);id=upload(c).json()['receipt_id']
    with app.state.factory() as db:
        j=db.scalar(select(Job).where(Job.document_id==id));j.status='processing';j.lease_until=0;j.attempts=3;db.commit()
    drain(c);assert doc(c,id)['status']=='needs_matching'

def test_same_approved_snapshot_reuses_packet(env):
    _,c=env;complete_case(c)
    a=c.post('/api/cases/'+CASE+'/packets').json()
    b=c.post('/api/cases/'+CASE+'/packets').json()
    assert a['id']==b['id']

def test_concurrent_simulator_execution_is_idempotent(env):
    app,c=env;complete_case(c)
    p=c.post('/api/cases/'+CASE+'/packets').json()
    c.post('/api/packets/'+p['id'],json={'action':'approve'})
    def execute(n):
        with TestClient(app) as other:
            staff(other,n)
            return other.post('/api/packets/'+p['id'],json={'action':'execute'}).status_code
    with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(execute,[1,2,3,4]))
    assert results==[200]*4
    with app.state.factory() as db: assert db.scalar(select(func.count()).select_from(SimulatedOperation))==1
