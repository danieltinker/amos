"""HTTP routers. `register_routes` mounts them; test tools only when TIK_ENV=test."""
from fastapi import APIRouter

from . import (analytics, auth, cases, clients, connections, documents, email, health, history, imports, intake,
               notes, packets, staff, testing, whatsapp)
from .deps import error

ROUTERS = [health.router, auth.router, staff.router, cases.router, clients.router, intake.router,
           email.router, documents.router, imports.router, packets.router, whatsapp.router,
           connections.router, history.router, notes.router, analytics.router]
METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS']

unknown_api = APIRouter()


@unknown_api.api_route('/api/{path:path}', methods=METHODS, include_in_schema=False)
def unknown_api_path(path: str):
    """Unregistered /api paths answer 404 instead of falling through to the static UI."""
    raise error(404, 'not_found', 'הכתובת לא נמצאה')


def register_routes(app, settings):
    for router in ROUTERS:
        app.include_router(router)
    if settings.is_test:
        app.include_router(auth.test_router)
        app.include_router(testing.router)
    app.include_router(unknown_api)
