"""Saved-message (.eml) upload by staff (spec §7 Intake). Owned by the email package.

First version: the endpoint, size cap and response contract; the parsing lives in
`connectors.email.ingest_email`, which answers 501 until implemented.
"""
from fastapi import APIRouter, Request, UploadFile, File, Form
from sqlalchemy.exc import IntegrityError

from ..connectors import email as email_connector
from .deps import auth, error, factory_of, read_upload, require_staff, settings_of
from .serializers import serialize_doc

router = APIRouter()


@router.post('/api/intake/email-file')
async def email_file(request: Request, file: UploadFile = File(...), upload_id: str = Form(...)):
    """→ `{message: {from, from_name, subject, date}, documents: [{document, duplicate}],
    skipped: [{filename, reason}]}`."""
    cfg = settings_of(request)
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        if not upload_id or len(upload_id) > 100:
            raise error(422, 'bad_upload_id', 'מזהה העלאה לא תקין')
        too_large = error(413, 'too_large', 'ההודעה גדולה מדי')
        raw = await read_upload(file, cfg.email_max_bytes, too_large)
        try:
            result = email_connector.ingest_email(db, cfg, raw, entry='manual', actor=a.actor_id)
        except NotImplementedError:
            raise error(501, 'not_implemented', 'קליטת הודעות מייל שמורות עדיין לא זמינה בגרסה זו')
        except IntegrityError:
            db.rollback()
            raise error(409, 'conflict', 'העלאה מקבילה זוהתה; רעננו לפני ניסיון נוסף')
        documents = [{'document': serialize_doc(item['document']), 'duplicate': item['duplicate']}
                     for item in result['documents']]
        return {'message': result['message'], 'documents': documents, 'skipped': result['skipped']}
