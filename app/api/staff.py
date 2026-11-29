"""Office user administration (admin). Owned by the staff-access package (spec §9).

First version: stubs that answer 501.
"""
from fastapi import APIRouter

from .deps import error

router = APIRouter()


def _not_implemented():
    raise error(501, 'not_implemented', 'ניהול משתמשי המשרד עדיין לא זמין בגרסה זו')


@router.get('/api/staff-users')
def list_staff_users():
    _not_implemented()


@router.post('/api/staff-users')
def create_staff_user():
    """`{username, display_name, role, password}`."""
    _not_implemented()


@router.patch('/api/staff-users/{user_id}')
def update_staff_user(user_id: str):
    """`{display_name?, role?, active?, new_password?}`."""
    _not_implemented()
