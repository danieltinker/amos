"""Helpers shared by the routers: application state, sessions and v0.2 error shapes."""
from fastapi import HTTPException, Request, UploadFile

from ..security import session_for


def settings_of(request: Request):
    return request.app.state.settings


def factory_of(request: Request):
    return request.app.state.factory


def runtime_of(request: Request):
    return request.app.state.runtime


def auth(request: Request, db):
    return session_for(request, db)


def error(status: int, code: str, message: str) -> HTTPException:
    """v0.2 error shape: {"detail": {"code", "message"}} (spec §7)."""
    return HTTPException(status, {'code': code, 'message': message})


def require_staff(a):
    if a.role != 'staff':
        raise error(403, 'staff_only', 'פעולה לעובדות המשרד בלבד')


async def read_upload(file: UploadFile, limit: int, too_large: HTTPException) -> bytes:
    """Read an upload in chunks and stop as soon as it passes `limit` bytes."""
    data = bytearray()
    while chunk := await file.read(65536):
        data.extend(chunk)
        if len(data) > limit:
            raise too_large
    return bytes(data)


def upload_too_large(settings) -> HTTPException:
    """413 for a file over TIK_MAX_UPLOAD_MB, in the v0.2 shape with `retriable: false` (V13)."""
    megabytes = max(1, settings.max_bytes // (1024 * 1024))
    return HTTPException(413, {'code': 'too_large', 'message': f'הקובץ גדול מ־{megabytes} MB', 'retriable': False})
