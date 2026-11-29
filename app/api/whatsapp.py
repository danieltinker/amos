"""WhatsApp Business webhook. First version: the v0.1.0 signed POST, plus the handshake.

The WhatsApp package owns this file (spec §8.2) and extends it: phone_number_id
filtering, the full intake payload, status callbacks and `connector_state`.
"""
import hashlib
import hmac
import json

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..db import Intake
from ..senders import normalize_phone
from .deps import error, factory_of, settings_of

router = APIRouter()


@router.get('/api/whatsapp/webhook')
def webhook_verify(request: Request):
    """Meta's verification handshake: echo hub.challenge for the configured token."""
    cfg = settings_of(request)
    params = request.query_params
    token = params.get('hub.verify_token', '')
    configured = cfg.whatsapp_verify_token
    if params.get('hub.mode') != 'subscribe' or not configured or not hmac.compare_digest(token, configured):
        raise HTTPException(403, 'Verification failed')
    return PlainTextResponse(params.get('hub.challenge', ''))


@router.post('/api/whatsapp/webhook')
async def webhook(request:Request):
    cfg=settings_of(request)
    if not cfg.webhook_secret:
        raise error(503,'not_configured','חיבור וואטסאפ אינו מוגדר')
    body=await request.body()
    expected='sha256='+hmac.new(cfg.webhook_secret.encode(),body,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected,request.headers.get('X-Hub-Signature-256','')):
        raise HTTPException(403,'Invalid signature')
    try: event=json.loads(body)
    except Exception: raise HTTPException(422,'Invalid JSON')
    with factory_of(request)() as db:
        for entry in event.get('entry',[]):
            for change in entry.get('changes',[]):
                value=change.get('value',{})
                account=value.get('metadata',{}).get('phone_number_id','unknown')
                for message in value.get('messages',[]):
                    if not message.get('id'): continue
                    key='wa:'+account+':'+message['id']
                    if db.scalar(select(Intake.id).where(Intake.key==key)): continue
                    # Persist media identifiers only; the connector downloads later.
                    kind=message.get('type')
                    media=message.get(kind,{}) if kind in ['document','image'] else {}
                    sender=normalize_phone(message.get('from',''))
                    db.add(Intake(key=key,source='whatsapp',status='awaiting_media' if media else 'non_document',
                        message_id=str(message['id'])[:300],sender=sender,
                        payload={'media_id':media.get('id'),'sender':sender,'kind':kind}))
        try: db.commit()
        except IntegrityError: db.rollback()
    return {'received':True,'files_stored':False}
