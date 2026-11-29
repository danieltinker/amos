import hashlib
import hmac
import re
import secrets
import time
from fastapi import HTTPException, Request
from sqlalchemy import select
from .db import AuthSession, Contact, Grant

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def phone(value):
    value = re.sub(r'[^0-9]', '', value)
    if value.startswith('0'):
        value = '972' + value[1:]
    return value

def issue_session(db, settings, role, actor_id):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    db.add(AuthSession(digest=digest(token), role=role, actor_id=actor_id,
                       csrf=csrf, expires_at=time.time()+settings.session_seconds))
    db.commit()
    return token, csrf

def session_for(request: Request, db):
    token = request.cookies.get('tik_session', '')
    row = db.get(AuthSession, digest(token)) if token else None
    if not row or row.expires_at < time.time():
        raise HTTPException(401, 'נדרשת כניסה מחדש')
    if row.role == 'client':
        contact = db.get(Contact, row.actor_id)
        if not contact or not contact.active:
            raise HTTPException(401, 'הגישה אינה פעילה')
    if request.method not in ['GET', 'HEAD', 'OPTIONS']:
        if not hmac.compare_digest(request.headers.get('X-CSRF-Token', ''), row.csrf):
            raise HTTPException(403, 'בקשה לא מאומתת')
    return row

def staff(auth):
    if auth.role != 'staff':
        raise HTTPException(403, 'פעולה לעובדות המשרד בלבד')

def allowed_case(db, auth, case_id, view_document=False):
    if auth.role == 'staff':
        return True
    grant = db.scalar(select(Grant).where(Grant.contact_id==auth.actor_id, Grant.case_id==case_id))
    if not grant or (view_document and not grant.can_view_documents):
        raise HTTPException(403, 'אין הרשאה לתיק או למסמך')
    return True
