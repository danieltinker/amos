"""Saved-message (.eml) upload by staff (spec §7 Intake). Owned by the email package.

Staff use this until the mailbox is connected, or for a message that reached someone's own
mailbox. The message goes through the same `connectors.email.ingest_email` as the connector;
the documents get `source='office'`, `entry='manual'`, `channel='email'`.
"""
from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form
from sqlalchemy.exc import IntegrityError

from ..connectors import email as email_connector
from ..pipeline import STORAGE_FULL_MESSAGE
from .deps import auth, error, factory_of, read_upload, require_staff, settings_of
from .serializers import serialize_doc

router = APIRouter()


def _too_large(cfg):
    megabytes = cfg.email_max_bytes // email_connector.MIB
    return HTTPException(413, {'code': 'too_large', 'retriable': False,
                               'message': f'ההודעה גדולה מ־{megabytes} MB. שמרו את הקבצים המצורפים והוסיפו אותם ישירות'})


@router.post('/api/intake/email-file')
async def email_file(request: Request, file: UploadFile = File(...), upload_id: str = Form(...)):
    """→ `{message: {from, from_name, subject, date}, documents: [{document, duplicate}],
    skipped: [{filename, reason, detail}], duplicate}`."""
    cfg = settings_of(request)
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        if not upload_id or len(upload_id) > 100:
            raise error(422, 'bad_upload_id', 'מזהה העלאה לא תקין')
        raw = await read_upload(file, cfg.email_max_bytes, _too_large(cfg))
        try:
            email_connector.check_upload(raw, file.filename or '')
            result = email_connector.ingest_email(db, cfg, raw, entry='manual', actor=a.actor_id)
        except email_connector.EmailRejected as rejected:
            status = 413 if rejected.code == 'too_large' else 422
            raise error(status, rejected.code, rejected.message)
        except email_connector.StorageFull:
            db.rollback()
            raise HTTPException(507, {'code': 'storage_full', 'retriable': False,
                                      'message': STORAGE_FULL_MESSAGE})
        except email_connector.ScannerUnavailable:
            db.rollback()
            raise error(503, 'scanner_unavailable', email_connector.SCANNER_DOWN_MESSAGE)
        except IntegrityError:
            db.rollback()
            raise error(409, 'conflict', 'העלאה מקבילה זוהתה; רעננו לפני ניסיון נוסף')
        documents = [{'document': serialize_doc(item['document']), 'duplicate': item['duplicate']}
                     for item in result['documents']]
        # Sending the same saved message again never changes the result (V13).
        return {'message': result['message'], 'documents': documents, 'skipped': result['skipped'],
                'duplicate': result['duplicate'], 'retriable': False}
