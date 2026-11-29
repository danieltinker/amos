"""Sign-in endpoints. First version: the v0.1.0 portal OTP and test staff login.

The staff-access package owns this file and replaces the 501 stubs below with password
login, MFA and password change (spec §9).
"""
import hmac
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update, func

from ..db import Challenge, Contact, uid
from ..security import digest, phone, issue_session, set_session_cookie, clear_session_cookie, staff_profile
from .. import otp_delivery
from .deps import auth, error, factory_of, settings_of

router = APIRouter()
test_router = APIRouter()


class LoginRequest(BaseModel):
    phone: str = Field(max_length=30)


class VerifyRequest(BaseModel):
    challenge_id: str
    code: str = Field(min_length=6,max_length=6)


@test_router.post('/api/test/staff-login')
def test_staff_login(request:Request,response:Response,employee:int=1):
    cfg,factory=settings_of(request),factory_of(request)
    if employee not in [1,2,3,4]: raise HTTPException(422,'Unknown test employee')
    with factory() as db:
        token,csrf=issue_session(db,cfg,'staff',f'test-employee-{employee}')
        set_session_cookie(response,cfg,token)
        return {'role':'staff','actor_id':f'test-employee-{employee}','csrf':csrf,'test_only':True}


def _portal_guard(cfg):
    if not cfg.portal_enabled:
        raise error(404, 'portal_disabled', 'הכניסה ללקוחות אינה פעילה כרגע')


@router.post('/api/auth/request-code')
def request_code(payload:LoginRequest,request:Request):
    cfg,factory=settings_of(request),factory_of(request)
    _portal_guard(cfg)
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
        body={'challenge_id':challenge.id,'message':'אם הפרטים מוכרים למשרד, נשלח קוד כניסה'}
        if cfg.is_test:
            # Deliberate isolated-test delivery. Never enabled outside TIK_ENV=test.
            return body|{'test_outbox_code':code,'test_only':True}
        if contact:
            otp_delivery.deliver_code(cfg,contact,code)
        return body


@router.post('/api/auth/verify')
def verify(payload:VerifyRequest,request:Request,response:Response):
    cfg,factory=settings_of(request),factory_of(request)
    _portal_guard(cfg)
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
        set_session_cookie(response,cfg,token)
        return {'role':'client','csrf':csrf}


@router.get('/api/me')
def me(request:Request):
    cfg,factory=settings_of(request),factory_of(request)
    with factory() as db:
        a=auth(request,db)
        return {'role':a.role,'actor_id':a.actor_id,'csrf':a.csrf,'environment':cfg.environment} | staff_profile(db,a)


@router.post('/api/auth/logout')
def logout(request:Request,response:Response):
    cfg,factory=settings_of(request),factory_of(request)
    with factory() as db:
        a=auth(request,db);db.delete(a);db.commit()
    clear_session_cookie(response,cfg)
    return {'ok':True}


# ---- Staff password sign-in and MFA: owned by the staff-access package (spec §9).

def _not_implemented():
    raise error(501, 'not_implemented', 'כניסת עובדים עם סיסמה עדיין לא זמינה בגרסה זו')


@router.post('/api/auth/staff-login')
def staff_login():
    """`{username, password, code?}` → `{role, actor_id, display_name, csrf, is_admin}`."""
    _not_implemented()


@router.post('/api/auth/staff/password')
def staff_password():
    """`{current, new}`."""
    _not_implemented()


@router.post('/api/auth/staff/mfa/setup')
def staff_mfa_setup():
    """→ `{secret, otpauth_uri}`."""
    _not_implemented()


@router.post('/api/auth/staff/mfa/enable')
def staff_mfa_enable():
    """`{code}`."""
    _not_implemented()


@router.post('/api/auth/staff/mfa/disable')
def staff_mfa_disable():
    """`{password, code}`."""
    _not_implemented()
