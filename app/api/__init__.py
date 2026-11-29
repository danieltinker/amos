"""HTTP routers. `register_routes` mounts them; test tools only when TIK_ENV=test."""
from . import (auth, cases, clients, connections, documents, email, health, imports, intake, packets,
               staff, testing, whatsapp)

ROUTERS = [health.router, auth.router, staff.router, cases.router, clients.router, intake.router,
           email.router, documents.router, imports.router, packets.router, whatsapp.router,
           connections.router]


def register_routes(app, settings):
    for router in ROUTERS:
        app.include_router(router)
    if settings.is_test:
        app.include_router(auth.test_router)
        app.include_router(testing.router)
