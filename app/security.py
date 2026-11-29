"""Sessions, staff passwords, authenticator codes and the per-request access checks (spec §9).

Everything that decides whether a request may proceed lives here, so that every router gets
the same rules through `session_for` (called by `deps.auth`).
"""
import base64
import hashlib
import hmac
import logging
import re
import secrets
import struct
import time
from urllib.parse import quote

from fastapi import HTTPException, Request
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from .db import AuthEvent, AuthSession, Contact, Grant, StaffUser, audit

logger = logging.getLogger(__name__)

SESSION_COOKIE = 'tik_session'
TEST_EMPLOYEE_PREFIX = 'test-employee-'


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def phone(value):
    value = re.sub(r'[^0-9]', '', value)
    if value.startswith('0'):
        value = '972' + value[1:]
    return value


def keyed_digest(settings, purpose, value):
    """HMAC of `value` under the server secret, so stored keys (addresses, user names) are not readable."""
    message = f'{purpose}:{value}'.encode()
    return hmac.new(settings.secret.encode(), message, hashlib.sha256).hexdigest()


def forbidden(status, code, message):
    """The v0.2 error shape, without importing api.deps (which imports this module)."""
    return HTTPException(status, {'code': code, 'message': message})


# ---------------------------------------------------------------- passwords

SCRYPT_N = 2 ** 15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_LENGTH = 32
SCRYPT_MAXMEM = 128 * 1024 * 1024
PASSWORD_MIN = 12
PASSWORD_MAX = 256

# Lower-cased. A password equal to one of these, or made only of one of the roots plus digits and
# punctuation, is refused.
COMMON_PASSWORDS = frozenset({
    '123456789012', '1234567890123', '12345678901234', 'qwertyuiop12', 'qwerty123456',
    'password1234', 'password12345', 'passwordpassword', 'iloveyou1234', 'welcome12345',
    'changeme1234', 'letmein12345', 'administrator', 'abcdefghijkl', 'aaaaaaaaaaaa',
    'abc123abc123', '1q2w3e4r5t6y', 'zaq12wsxcde3', 'trustno1trustno1', 'sunshine1234',
})
COMMON_ROOTS = frozenset({
    'password', 'passw0rd', 'qwerty', 'qwertyuiop', 'admin', 'administrator', 'welcome', 'letmein',
    'changeme', 'iloveyou', 'tik', 'amos', 'office', 'secret', 'sisma', 'סיסמה', 'סיסמא',
})
SEQUENCES = '01234567890123456789' + 'abcdefghijklmnopqrstuvwxyz' + 'qwertyuiopasdfghjklzxcvbnm'


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, length: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=length, maxmem=SCRYPT_MAXMEM)


def hash_password(password: str) -> str:
    """`scrypt$N$r$p$salt$hash`: the parameters travel with the hash so they can be raised later."""
    salt = secrets.token_bytes(16)
    derived = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_LENGTH)
    return f'scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(derived)}'


def _parse_hash(stored: str):
    parts = (stored or '').split('$')
    if len(parts) != 6 or parts[0] != 'scrypt':
        return None
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = base64.b64decode(parts[4])
        expected = base64.b64decode(parts[5])
    except ValueError:
        return None
    return n, r, p, salt, expected


_dummy_hash = None


def _dummy():
    """A real hash of a random value, computed once, so unknown users cost the same work."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(secrets.token_urlsafe(16))
    return _dummy_hash


def verify_password(password: str, stored: str | None) -> bool:
    """Constant-time check. With no stored hash, a dummy hash is checked instead and False returned."""
    parsed = _parse_hash(stored) if stored else None
    known = parsed is not None
    if not known:
        parsed = _parse_hash(_dummy())
    n, r, p, salt, expected = parsed
    actual = _scrypt(password, salt, n, r, p, len(expected))
    matches = hmac.compare_digest(actual, expected)
    return matches and known


def needs_rehash(stored: str) -> bool:
    parsed = _parse_hash(stored)
    if parsed is None:
        return True
    n, r, p, _, expected = parsed
    return n < SCRYPT_N or r < SCRYPT_R or p < SCRYPT_P or len(expected) < SCRYPT_LENGTH


def _is_sequence(value: str) -> bool:
    return value in SEQUENCES or value in SEQUENCES[::-1]


def _is_common_root(letters: str) -> bool:
    """`password`, `Password!2024` or `tik-tik-tik-1`: only a common word (repeated), digits and symbols."""
    for root in COMMON_ROOTS:
        times = len(letters) // len(root)
        if times and letters == root * times:
            return True
    return False


def password_problem(password: str, username: str = '') -> str | None:
    """A Hebrew sentence saying why the password is refused, or None when it is acceptable."""
    if len(password) < PASSWORD_MIN:
        return f'הסיסמה צריכה להיות באורך {PASSWORD_MIN} תווים לפחות'
    if len(password) > PASSWORD_MAX:
        return f'הסיסמה ארוכה מדי (עד {PASSWORD_MAX} תווים)'
    lowered = password.lower()
    letters_only = re.sub(r'[^a-zא-ת]', '', lowered)
    if lowered in COMMON_PASSWORDS or _is_common_root(letters_only) or _is_sequence(lowered):
        return 'הסיסמה נפוצה מדי. בחרו משפט או צירוף מילים שקשה לנחש'
    if len(set(password)) < 5:
        return 'הסיסמה חוזרת על אותם תווים. בחרו סיסמה מגוונת יותר'
    name = (username or '').strip().lower()
    if len(name) >= 3 and name in lowered:
        return 'הסיסמה לא יכולה לכלול את שם המשתמש'
    return None


# ---------------------------------------------------------------- authenticator codes (RFC 6238)

TOTP_STEP = 30
TOTP_DIGITS = 6
TOTP_WINDOW = 1
TOTP_ISSUER = 'Tik'
TOTP_CIPHER_PREFIX = 'f1:'


def new_totp_secret() -> str:
    """20 random bytes (160 bits, as RFC 4226 recommends), base32 without padding."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def _b32decode(secret: str) -> bytes:
    cleaned = secret.replace(' ', '').upper()
    padding = '=' * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + padding)


def hotp(key: bytes, counter: int, digits: int = TOTP_DIGITS, algorithm=hashlib.sha1) -> str:
    """RFC 4226 HOTP; RFC 6238 TOTP is HOTP over the time step."""
    mac = hmac.new(key, struct.pack('>Q', counter), algorithm).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack('>I', mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** digits)).zfill(digits)


def totp_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // TOTP_STEP)


def matching_totp_step(secret: str, code: str, now: float | None = None) -> int | None:
    """The time step whose code equals `code` within ±1 step, or None. Every candidate is compared."""
    code = (code or '').strip().replace(' ', '')
    if len(code) != TOTP_DIGITS or not code.isdigit():
        return None
    key = _b32decode(secret)
    current = totp_step(now)
    found = None
    for step in range(current - TOTP_WINDOW, current + TOTP_WINDOW + 1):
        if hmac.compare_digest(hotp(key, step), code):
            found = step
    return found


def otpauth_uri(secret: str, username: str) -> str:
    label = quote(f'{TOTP_ISSUER}:{username}')
    return (f'otpauth://totp/{label}?secret={secret}&issuer={quote(TOTP_ISSUER)}'
            f'&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP}')


def _fernet(settings):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    kdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b'tik/totp-secret/v1')
    key = kdf.derive(settings.secret.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(settings, secret: str) -> str:
    return TOTP_CIPHER_PREFIX + _fernet(settings).encrypt(secret.encode()).decode()


def decrypt_secret(settings, stored: str) -> str:
    if not stored or not stored.startswith(TOTP_CIPHER_PREFIX):
        raise ValueError('unknown authenticator secret format')
    token = stored[len(TOTP_CIPHER_PREFIX):].encode()
    return _fernet(settings).decrypt(token).decode()


def use_totp_code(db, settings, user, code: str, now: float | None = None) -> bool:
    """Accept a code once, and only for a time step later than the last accepted one.

    RFC 6238 §5.2: after a code for step S has been used, no code for S or an earlier step is
    accepted, even while it is still inside the ±1 step window. The check is a compare-and-set
    on `staff_users.totp_last_step`, so two simultaneous sign-ins with the same code cannot
    both succeed.
    """
    if not user.totp_secret:
        return False
    try:
        secret = decrypt_secret(settings, user.totp_secret)
    except Exception:
        logger.warning('Authenticator secret for a staff user could not be decrypted')
        return False
    step = matching_totp_step(secret, code, now)
    if step is None:
        return False
    newer = or_(StaffUser.totp_last_step.is_(None), StaffUser.totp_last_step < step)
    taken = db.execute(update(StaffUser).where(StaffUser.id == user.id, newer)
                       .values(totp_last_step=step).execution_options(synchronize_session=False))
    if taken.rowcount != 1:
        return False
    user.totp_last_step = step
    return True


# ---------------------------------------------------------------- staff users

USERNAME_PATTERN = re.compile(r'^[a-z0-9][a-z0-9._-]{2,31}$')
ROLES = ('admin', 'staff')


def normalize_username(value: str) -> str:
    return (value or '').strip().lower()


def username_problem(username: str) -> str | None:
    if not USERNAME_PATTERN.match(username):
        return 'שם המשתמש: 3–32 תווים באנגלית קטנה, ספרות, נקודה, מקף או קו תחתון'
    return None


def find_user(db, username: str):
    return db.scalar(select(StaffUser).where(StaffUser.username == normalize_username(username)))


def new_staff_user(db, username, password, *, display_name='', role='staff', must_change_password=True):
    """Validate and add a user. Raises ValueError with a Hebrew message when the input is refused."""
    username = normalize_username(username)
    problem = username_problem(username) or password_problem(password, username)
    if problem:
        raise ValueError(problem)
    if role not in ROLES:
        raise ValueError('תפקיד לא מוכר')
    if find_user(db, username):
        raise LookupError('שם המשתמש כבר קיים')
    now = time.time()
    user = StaffUser(username=username, display_name=(display_name or '').strip(),
                     password_hash=hash_password(password), role=role, active=True,
                     must_change_password=must_change_password, password_changed_at=now, created_at=now)
    db.add(user)
    db.flush()
    return user


def set_password(user, password: str, *, must_change: bool):
    user.password_hash = hash_password(password)
    user.password_changed_at = time.time()
    user.must_change_password = must_change
    user.failed_attempts = 0
    user.locked_until = 0


def count_active_admins(db, lock=False) -> int:
    query = select(StaffUser.id).where(StaffUser.role == 'admin', StaffUser.active == True)  # noqa: E712
    if lock:
        query = query.with_for_update()
    return len(db.scalars(query).all())


def bootstrap_admin(db, settings):
    """Create the bootstrap admin once, when no staff user exists and both settings are present.

    Returns the new user, or None. The account must change its password at first sign-in.
    """
    username = settings.bootstrap_admin_username
    password = settings.bootstrap_admin_password
    if not username or not password:
        return None
    if db.scalar(select(func.count()).select_from(StaffUser)):
        return None
    try:
        user = new_staff_user(db, username, password, display_name='מנהל/ת המערכת', role='admin',
                              must_change_password=True)
        audit(db, 'system', 'staff_user.bootstrap', user.id, username=user.username)
        db.commit()
    except ValueError as problem:
        db.rollback()
        logger.warning('Bootstrap admin was not created: %s', problem)
        return None
    except (LookupError, IntegrityError):
        # Another process created it first.
        db.rollback()
        return None
    logger.info('Bootstrap admin %s created; it must change its password at first sign-in', user.username)
    return user


# ---------------------------------------------------------------- sessions

def issue_session(db, settings, role, actor_id):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    now = time.time()
    db.add(AuthSession(digest=digest(token), role=role, actor_id=actor_id,
                       csrf=csrf, expires_at=now + settings.session_seconds, created_at=now))
    db.commit()
    return token, csrf


def revoke_sessions(db, actor_id, keep_digest=None):
    """End every staff session of `actor_id` except `keep_digest`."""
    query = delete(AuthSession).where(AuthSession.role == 'staff', AuthSession.actor_id == actor_id)
    if keep_digest:
        query = query.where(AuthSession.digest != keep_digest)
    db.execute(query)


def end_request_session(db, request: Request):
    """Delete the session the request carries, if any (used when a new one is issued)."""
    token = request.cookies.get(SESSION_COOKIE, '')
    if token:
        db.execute(delete(AuthSession).where(AuthSession.digest == digest(token)))


def set_session_cookie(response, settings, token):
    """HttpOnly, SameSite=Strict; Secure outside the test environment."""
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite='strict',
                        secure=settings.secure_cookies, max_age=settings.session_seconds, path='/')


def clear_session_cookie(response, settings):
    response.delete_cookie(SESSION_COOKIE, path='/', secure=settings.secure_cookies,
                           httponly=True, samesite='strict')


def is_test_employee(actor_id: str) -> bool:
    return actor_id.startswith(TEST_EMPLOYEE_PREFIX)


def staff_profile(db, auth):
    """The /api/me additions for a session. Test employees count as admins (spec §7)."""
    if auth.role == 'client':
        contact = db.get(Contact, auth.actor_id)
        return {'display_name': contact.name if contact else '', 'is_admin': False,
                'must_change_password': False, 'mfa_enabled': False}
    if is_test_employee(auth.actor_id):
        number = auth.actor_id[len(TEST_EMPLOYEE_PREFIX):]
        return {'display_name': f'עובדת בדיקה {number}', 'is_admin': True,
                'must_change_password': False, 'mfa_enabled': False}
    user = db.get(StaffUser, auth.actor_id)
    if not user:
        return {'display_name': '', 'is_admin': False, 'must_change_password': False, 'mfa_enabled': False}
    return {'display_name': user.display_name or user.username, 'is_admin': user.role == 'admin',
            'must_change_password': bool(user.must_change_password), 'mfa_enabled': bool(user.totp_enabled)}


# Requests a user with a pending forced step may still make.
FORCED_STEP_ALLOWED = frozenset({
    ('GET', '/api/me'),
    ('HEAD', '/api/me'),
    ('POST', '/api/auth/logout'),
    ('POST', '/api/auth/staff/password'),
})
MFA_ENROLMENT_ALLOWED = FORCED_STEP_ALLOWED | frozenset({
    ('POST', '/api/auth/staff/mfa/setup'),
    ('POST', '/api/auth/staff/mfa/enable'),
})


def _settings_of(request: Request):
    return request.app.state.settings


def _check_staff_user(db, request: Request, row):
    """Live checks for a staff session: the user still exists, is active, and the session is newer
    than the last password change. Test employees are valid only in the test environment."""
    if is_test_employee(row.actor_id):
        if not _settings_of(request).is_test:
            raise HTTPException(401, 'נדרשת כניסה מחדש')
        return None
    user = db.get(StaffUser, row.actor_id)
    if not user or not user.active:
        raise HTTPException(401, 'נדרשת כניסה מחדש')
    if (row.created_at or 0) < (user.password_changed_at or 0):
        raise HTTPException(401, 'נדרשת כניסה מחדש')
    return user


def forced_step(settings, user) -> str | None:
    """`password_change_required`, `mfa_enrollment_required` or None."""
    if user is None:
        return None
    if user.must_change_password:
        return 'password_change_required'
    if settings.require_mfa and not user.totp_enabled:
        return 'mfa_enrollment_required'
    return None


def _enforce_forced_step(request: Request, user):
    step = forced_step(_settings_of(request), user)
    if step is None:
        return
    endpoint = (request.method, request.url.path.rstrip('/') or '/')
    if step == 'password_change_required' and endpoint not in FORCED_STEP_ALLOWED:
        raise forbidden(403, step, 'יש להחליף את הסיסמה לפני שממשיכים')
    if step == 'mfa_enrollment_required' and endpoint not in MFA_ENROLMENT_ALLOWED:
        raise forbidden(403, step, 'יש להגדיר אפליקציית אימות לפני שממשיכים')


def session_for(request: Request, db):
    token = request.cookies.get(SESSION_COOKIE, '')
    row = db.get(AuthSession, digest(token)) if token else None
    if not row or row.expires_at < time.time():
        raise HTTPException(401, 'נדרשת כניסה מחדש')
    user = None
    if row.role == 'client':
        contact = db.get(Contact, row.actor_id)
        if not contact or not contact.active:
            raise HTTPException(401, 'הגישה אינה פעילה')
    elif row.role == 'staff':
        user = _check_staff_user(db, request, row)
    if request.method not in ['GET', 'HEAD', 'OPTIONS']:
        if not hmac.compare_digest(request.headers.get('X-CSRF-Token', ''), row.csrf):
            raise HTTPException(403, 'בקשה לא מאומתת')
    _enforce_forced_step(request, user)
    return row


def staff(auth):
    if auth.role != 'staff':
        raise HTTPException(403, 'פעולה לעובדות המשרד בלבד')


def is_admin(db, auth) -> bool:
    if auth.role != 'staff':
        return False
    if is_test_employee(auth.actor_id):
        return True
    user = db.get(StaffUser, auth.actor_id)
    return bool(user and user.active and user.role == 'admin')


def allowed_case(db, auth, case_id, view_document=False):
    if auth.role == 'staff':
        return True
    grant = db.scalar(select(Grant).where(Grant.contact_id==auth.actor_id, Grant.case_id==case_id))
    if not grant or (view_document and not grant.can_view_documents):
        raise HTTPException(403, 'אין הרשאה לתיק או למסמך')
    return True


# ---------------------------------------------------------------- login throttling

LOCK_THRESHOLD = 5            # wrong passwords inside a signed-in session (password change, MFA)
PAIR_LOCK_THRESHOLD = 5       # sign-in failures for one account from one address (V17)
ACCOUNT_LOCK_THRESHOLD = 50   # sign-in failures for one account from all addresses together
LOCK_SECONDS = 15 * 60
ADDRESS_LIMIT = 20
ADDRESS_WINDOW = 15 * 60
EVENT_RETENTION = 24 * 3600


def count_events(db, key, kind, since) -> int:
    return db.scalar(select(func.count()).select_from(AuthEvent).where(
        AuthEvent.key_digest == key, AuthEvent.kind == kind, AuthEvent.created_at >= since)) or 0


def prune_events(db, now):
    db.execute(delete(AuthEvent).where(AuthEvent.created_at < now - EVENT_RETENTION))


def register_login_failure(db, user, now) -> bool:
    """A failed sign-in for a real account. Only many failures from many places lock the whole
    account (the backstop); the usual lock is per address (see `pair_key`). True when it locked."""
    db.execute(update(StaffUser).where(StaffUser.id == user.id)
               .values(failed_attempts=StaffUser.failed_attempts + 1))
    db.refresh(user)
    if user.failed_attempts < ACCOUNT_LOCK_THRESHOLD:
        return False
    user.failed_attempts = 0
    user.locked_until = now + LOCK_SECONDS
    return True


def pair_key(settings, username: str, address: str) -> str:
    """HMAC of (user name, address): five failures lock that address out of that account only,
    so a stranger cannot lock the real user out from another address."""
    return keyed_digest(settings, 'login-pair', f'{normalize_username(username)}|{address}')


def register_user_failure(db, user, now) -> bool:
    """Count a failed attempt; returns True when this failure locked the account."""
    db.execute(update(StaffUser).where(StaffUser.id == user.id)
               .values(failed_attempts=StaffUser.failed_attempts + 1))
    db.refresh(user)
    if user.failed_attempts < LOCK_THRESHOLD:
        return False
    user.failed_attempts = 0
    user.locked_until = now + LOCK_SECONDS
    return True
