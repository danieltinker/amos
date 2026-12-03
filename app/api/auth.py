"""Sign-in endpoints: the portal one-time code, staff password sign-in, password change and the
authenticator app (spec §7, §9). The test staff login is on a router mounted only when TIK_ENV=test.
"""
import hmac
import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update, func

from ..db import AuthEvent, Challenge, Contact, StaffUser, audit, uid
from ..security import digest, phone, issue_session, set_session_cookie, clear_session_cookie, staff_profile
from .. import otp_delivery
from .. import security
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


# Per-address limits for the public portal endpoints, on top of the per-phone and per-challenge
# limits: one address may not spray code requests over many phone numbers or guess codes at scale.
OTP_ADDRESS_WINDOW = 15 * 60
OTP_REQUESTS_PER_ADDRESS = 30
OTP_FAILURES_PER_ADDRESS = 30
OTP_THROTTLED = 'יותר מדי ניסיונות מהמחשב הזה. נסו שוב מאוחר יותר'


def _otp_address_key(cfg, request):
    return security.keyed_digest(cfg, 'otp-address', client_address(request))


def _otp_throttle(db, key, kind, limit, now):
    security.prune_events(db, now)
    if security.count_events(db, key, kind, now - OTP_ADDRESS_WINDOW) >= limit:
        db.commit()
        raise error(429, 'throttled', OTP_THROTTLED)


@router.post('/api/auth/request-code')
def request_code(payload:LoginRequest,request:Request):
    cfg,factory=settings_of(request),factory_of(request)
    _portal_guard(cfg)
    normalized=phone(payload.phone)
    now=time.time()
    address_key=_otp_address_key(cfg,request)
    with factory() as db:
        _otp_throttle(db,address_key,'otp_request',OTP_REQUESTS_PER_ADDRESS,now)
        db.add(AuthEvent(key_digest=address_key,kind='otp_request',created_at=now))
        db.commit()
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
    now=time.time()
    address_key=_otp_address_key(cfg,request)
    with factory() as db:
        _otp_throttle(db,address_key,'otp_failure',OTP_FAILURES_PER_ADDRESS,now)
        c=db.get(Challenge,payload.challenge_id)
        valid=c and not c.used and c.attempts<5 and c.expires_at>time.time()
        if not valid: raise HTTPException(401,'הקוד אינו תקף או שפג תוקפו')
        changed=db.execute(update(Challenge).where(Challenge.id==c.id,Challenge.attempts==c.attempts,
            Challenge.used==False).values(attempts=Challenge.attempts+1))
        if not changed.rowcount: raise HTTPException(409,'נסו שוב')
        if not c.contact_id or not hmac.compare_digest(c.code_digest,digest(cfg.secret+payload.code)):
            db.add(AuthEvent(key_digest=address_key,kind='otp_failure',created_at=now))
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




# ---- Staff password sign-in, password change and the authenticator app (spec §9).

INVALID_MESSAGE = 'שם המשתמש, הסיסמה או הקוד שגויים'
LOCKED_MESSAGE = 'החשבון נחסם זמנית אחרי כמה ניסיונות שגויים. נסו שוב בעוד 15 דקות'
MFA_REQUIRED_MESSAGE = 'הזינו את הקוד מאפליקציית האימות'
THROTTLED_MESSAGE = 'יותר מדי ניסיונות כניסה מהמחשב הזה. נסו שוב מאוחר יותר'

LOGIN_ERRORS = {
    'unknown_user': (401, 'invalid', INVALID_MESSAGE),
    'inactive': (401, 'invalid', INVALID_MESSAGE),
    'wrong_password': (401, 'invalid', INVALID_MESSAGE),
    'wrong_code': (401, 'invalid', INVALID_MESSAGE),
    'locked': (423, 'locked', LOCKED_MESSAGE),
    'mfa_required': (401, 'mfa_required', MFA_REQUIRED_MESSAGE),
}


class StaffLoginRequest(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    code: str | None = Field(default=None, max_length=12)


class PasswordChangeRequest(BaseModel):
    current: str = Field(max_length=1024)
    new: str = Field(max_length=1024)


class MfaEnableRequest(BaseModel):
    code: str = Field(max_length=12)


class MfaDisableRequest(BaseModel):
    password: str = Field(max_length=1024)
    code: str = Field(max_length=12)


def client_address(request: Request) -> str:
    """The caller's address. Behind the proxy, uvicorn's proxy-headers support fills this in."""
    return request.client.host if request.client else 'unknown'


PAIR_EVENT = 'login_failure_pair'


def _login_outcome(db, cfg, user, payload, now, pair) -> str:
    """Check the credentials. Exactly one password hash is computed on every path.

    Unknown and inactive user names are counted like real accounts (per name and address), so a
    lockout cannot be used to tell who exists."""
    if security.count_events(db, pair, PAIR_EVENT, now - security.LOCK_SECONDS) >= security.PAIR_LOCK_THRESHOLD:
        security.verify_password(payload.password, None)
        return 'locked'
    if user is None or not user.active:
        security.verify_password(payload.password, user.password_hash if user else None)
        db.add(AuthEvent(key_digest=pair, kind=PAIR_EVENT, created_at=now))
        return 'inactive' if user is not None else 'unknown_user'
    if (user.locked_until or 0) > now:
        security.verify_password(payload.password, None)
        return 'locked'
    if not security.verify_password(payload.password, user.password_hash):
        _count_failure(db, user, pair, now)
        return 'wrong_password'
    if not user.totp_enabled:
        return 'ok'
    if not payload.code:
        return 'mfa_required'
    if not security.use_totp_code(db, cfg, user, payload.code, now):
        _count_failure(db, user, pair, now)
        return 'wrong_code'
    return 'ok'


def _count_failure(db, user, pair, now):
    db.add(AuthEvent(key_digest=pair, kind=PAIR_EVENT, created_at=now))
    security.register_login_failure(db, user, now)


def _record_login_failure(db, user, outcome, address_key, now):
    if outcome != 'mfa_required':
        db.add(AuthEvent(key_digest=address_key, kind='login_failure', created_at=now))
    object_id = user.id if user else ''
    audit(db, 'anonymous', 'staff.login_failed', object_id, reason=outcome)
    db.commit()


def _complete_login(db, cfg, request, user, now):
    user.failed_attempts = 0
    user.locked_until = 0
    user.last_login_at = now
    security.end_request_session(db, request)
    audit(db, user.id, 'staff.login', user.id, mfa=bool(user.totp_enabled))
    db.commit()


@router.post('/api/auth/staff-login')
def staff_login(payload: StaffLoginRequest, request: Request, response: Response):
    cfg, factory = settings_of(request), factory_of(request)
    now = time.time()
    address = client_address(request)
    address_key = security.keyed_digest(cfg, 'login-address', address)
    with factory() as db:
        security.bootstrap_admin(db, cfg)
        security.prune_events(db, now)
        recent = security.count_events(db, address_key, 'login_failure', now - security.ADDRESS_WINDOW)
        if recent >= security.ADDRESS_LIMIT:
            audit(db, 'anonymous', 'staff.login_failed', '', reason='address_throttled')
            db.commit()
            raise error(429, 'throttled', THROTTLED_MESSAGE)
        user = security.find_user(db, payload.username)
        pair = security.pair_key(cfg, payload.username, address)
        outcome = _login_outcome(db, cfg, user, payload, now, pair)
        if outcome != 'ok':
            _record_login_failure(db, user, outcome, address_key, now)
            status, code, message = LOGIN_ERRORS[outcome]
            raise error(status, code, message)
        if security.needs_rehash(user.password_hash):
            user.password_hash = security.hash_password(payload.password)
        db.execute(delete(AuthEvent).where(AuthEvent.key_digest == pair, AuthEvent.kind == PAIR_EVENT))
        _complete_login(db, cfg, request, user, now)
        token, csrf = issue_session(db, cfg, 'staff', user.id)
        set_session_cookie(response, cfg, token)
        return {'role': 'staff', 'actor_id': user.id, 'display_name': user.display_name or user.username,
                'csrf': csrf, 'is_admin': user.role == 'admin',
                'must_change_password': bool(user.must_change_password),
                'mfa_enabled': bool(user.totp_enabled)}


def _signed_in_user(db, a) -> StaffUser:
    """The real staff user behind a session; test employees and clients have no password."""
    user = db.get(StaffUser, a.actor_id) if a.role == 'staff' else None
    if user is None:
        raise error(403, 'not_available', 'הפעולה זמינה רק למשתמשי משרד עם סיסמה')
    return user


def _check_password_or_fail(db, user, password, action, now):
    """Wrong password on an authenticated request counts toward the lockout; a lock ends all sessions."""
    if security.verify_password(password, user.password_hash):
        return
    locked = security.register_user_failure(db, user, now)
    audit(db, user.id, action, user.id, reason='wrong_password')
    if locked:
        security.revoke_sessions(db, user.id)
    db.commit()
    raise error(403, 'invalid', 'הסיסמה שגויה')


@router.post('/api/auth/staff/password')
def staff_password(payload: PasswordChangeRequest, request: Request, response: Response):
    cfg, factory = settings_of(request), factory_of(request)
    now = time.time()
    with factory() as db:
        a = auth(request, db)
        user = _signed_in_user(db, a)
        _check_password_or_fail(db, user, payload.current, 'staff.password_change_failed', now)
        problem = security.password_problem(payload.new, user.username)
        if problem:
            raise error(422, 'weak_password', problem)
        if hmac.compare_digest(payload.new.encode(), payload.current.encode()):
            raise error(422, 'same_password', 'הסיסמה החדשה צריכה להיות שונה מהנוכחית')
        security.set_password(user, payload.new, must_change=False)
        security.revoke_sessions(db, user.id)
        audit(db, user.id, 'staff.password_changed', user.id)
        db.commit()
        token, csrf = issue_session(db, cfg, 'staff', user.id)
        set_session_cookie(response, cfg, token)
        return {'ok': True, 'csrf': csrf}


@router.post('/api/auth/staff/mfa/setup')
def staff_mfa_setup(request: Request):
    """Start enrolment: a new secret, stored encrypted and not yet active. Shown once, here."""
    cfg, factory = settings_of(request), factory_of(request)
    with factory() as db:
        a = auth(request, db)
        user = _signed_in_user(db, a)
        if user.totp_enabled:
            raise error(409, 'mfa_already_enabled', 'אפליקציית אימות כבר מוגדרת לחשבון הזה')
        secret = security.new_totp_secret()
        user.totp_secret = security.encrypt_secret(cfg, secret)
        user.totp_last_step = None
        audit(db, user.id, 'staff.mfa_setup_started', user.id)
        db.commit()
        return {'secret': secret, 'otpauth_uri': security.otpauth_uri(secret, user.username)}


@router.post('/api/auth/staff/mfa/enable')
def staff_mfa_enable(payload: MfaEnableRequest, request: Request):
    cfg, factory = settings_of(request), factory_of(request)
    with factory() as db:
        a = auth(request, db)
        user = _signed_in_user(db, a)
        if user.totp_enabled:
            raise error(409, 'mfa_already_enabled', 'אפליקציית אימות כבר מוגדרת לחשבון הזה')
        if not user.totp_secret:
            raise error(409, 'mfa_not_started', 'התחילו בהגדרת אפליקציית האימות')
        if not security.use_totp_code(db, cfg, user, payload.code):
            raise error(422, 'invalid_code', 'הקוד שגוי או שפג תוקפו. נסו את הקוד הבא שמופיע באפליקציה')
        user.totp_enabled = True
        audit(db, user.id, 'staff.mfa_enabled', user.id)
        db.commit()
        return {'ok': True, 'mfa_enabled': True}


@router.post('/api/auth/staff/mfa/disable')
def staff_mfa_disable(payload: MfaDisableRequest, request: Request):
    cfg, factory = settings_of(request), factory_of(request)
    now = time.time()
    with factory() as db:
        a = auth(request, db)
        user = _signed_in_user(db, a)
        if not user.totp_enabled:
            raise error(409, 'mfa_not_enabled', 'אין אפליקציית אימות מוגדרת לחשבון הזה')
        _check_password_or_fail(db, user, payload.password, 'staff.mfa_disable_failed', now)
        if not security.use_totp_code(db, cfg, user, payload.code, now):
            locked = security.register_user_failure(db, user, now)
            audit(db, user.id, 'staff.mfa_disable_failed', user.id, reason='wrong_code')
            if locked:
                security.revoke_sessions(db, user.id)
            db.commit()
            raise error(403, 'invalid', 'הקוד שגוי')
        user.totp_enabled = False
        user.totp_secret = None
        user.totp_last_step = None
        audit(db, user.id, 'staff.mfa_disabled', user.id)
        db.commit()
        return {'ok': True, 'mfa_enabled': False}
