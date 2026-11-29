"""Office user administration, for admins (spec §7, §9).

Guard rails: the last active admin cannot be deactivated or demoted, and an admin cannot
deactivate their own account. Every change is audited (never with a password).
"""
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import security
from ..db import StaffUser, audit
from .deps import auth, error, factory_of

router = APIRouter()


class NewStaffUser(BaseModel):
    username: str = Field(max_length=64)
    display_name: str = Field(default='', max_length=80)
    role: Literal['admin', 'staff'] = 'staff'
    password: str = Field(max_length=1024)
    must_change_password: bool = True


class StaffUserChange(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    role: Literal['admin', 'staff'] | None = None
    active: bool | None = None
    new_password: str | None = Field(default=None, max_length=1024)
    reset_mfa: bool = False


def staff_user_data(user: StaffUser) -> dict:
    return {'id': user.id, 'username': user.username, 'display_name': user.display_name,
            'role': user.role, 'active': bool(user.active), 'mfa_enabled': bool(user.totp_enabled),
            'must_change_password': bool(user.must_change_password),
            'last_login_at': user.last_login_at, 'created_at': user.created_at}


def require_admin(db, a):
    if not security.is_admin(db, a):
        raise error(403, 'admin_only', 'הפעולה זמינה למנהלי המערכת בלבד')


@router.get('/api/staff-users')
def list_staff_users(request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_admin(db, a)
        users = db.scalars(select(StaffUser).order_by(StaffUser.username)).all()
        return [staff_user_data(user) for user in users]


@router.post('/api/staff-users', status_code=201)
def create_staff_user(payload: NewStaffUser, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_admin(db, a)
        try:
            user = security.new_staff_user(db, payload.username, payload.password,
                                           display_name=payload.display_name, role=payload.role,
                                           must_change_password=payload.must_change_password)
        except ValueError as problem:
            raise error(422, 'invalid', str(problem))
        except LookupError as problem:
            raise error(409, 'username_taken', str(problem))
        audit(db, a.actor_id, 'staff_user.created', user.id, username=user.username, role=user.role)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise error(409, 'username_taken', 'שם המשתמש כבר קיים')
        return staff_user_data(user)


def _check_guard_rails(db, a, user, payload):
    stays_active = user.active if payload.active is None else payload.active
    stays_admin = (payload.role or user.role) == 'admin'
    if payload.active is False and user.id == a.actor_id:
        raise error(409, 'cannot_deactivate_self', 'אי אפשר להשבית את החשבון שאתם מחוברים אליו')
    was_active_admin = user.active and user.role == 'admin'
    if was_active_admin and not (stays_active and stays_admin):
        if security.count_active_admins(db, lock=True) <= 1:
            raise error(409, 'last_admin', 'זהו מנהל המערכת הפעיל היחיד. הוסיפו מנהל נוסף לפני השינוי')


def _apply_change(db, user, payload) -> dict:
    """Apply the change and return what changed, for the audit entry (no password)."""
    changed = {}
    if payload.display_name is not None and payload.display_name.strip() != user.display_name:
        user.display_name = payload.display_name.strip()
        changed['display_name'] = user.display_name
    if payload.role is not None and payload.role != user.role:
        changed['role'] = {'from': user.role, 'to': payload.role}
        user.role = payload.role
    if payload.active is not None and payload.active != user.active:
        user.active = payload.active
        changed['active'] = payload.active
        if not payload.active:
            security.revoke_sessions(db, user.id)
    if payload.new_password is not None:
        problem = security.password_problem(payload.new_password, user.username)
        if problem:
            raise error(422, 'weak_password', problem)
        security.set_password(user, payload.new_password, must_change=True)
        security.revoke_sessions(db, user.id)
        changed['password_reset'] = True
    if payload.reset_mfa and (user.totp_enabled or user.totp_secret):
        user.totp_enabled = False
        user.totp_secret = None
        user.totp_last_step = None
        changed['mfa_reset'] = True
    return changed


@router.patch('/api/staff-users/{user_id}')
def update_staff_user(user_id: str, payload: StaffUserChange, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_admin(db, a)
        user = db.get(StaffUser, user_id)
        if user is None:
            raise error(404, 'not_found', 'המשתמש לא נמצא')
        _check_guard_rails(db, a, user, payload)
        changed = _apply_change(db, user, payload)
        if changed:
            audit(db, a.actor_id, 'staff_user.updated', user.id, **changed)
        db.commit()
        return staff_user_data(user)
