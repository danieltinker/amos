"""FastAPI application factory. `app.main:app` is what uvicorn serves."""
from contextlib import asynccontextmanager
import json
import logging
import secrets

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles

from . import security
from .api import register_routes
from .config import APP_VERSION, ROOT, Settings
from .seed import seed
from .worker import build_runtime, quiet_http_logging, start_thread

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'")
# Must equal the value in deploy/Caddyfile (one HSTS policy; tests/test_integration_round2.py checks).
HSTS = 'max-age=31536000'


WEBHOOK_PATH = '/api/whatsapp/webhook'
WEBHOOK_MAX_BYTES = 1024 * 1024     # Meta's webhook events are small JSON documents


TOO_LARGE = {'code': 'too_large', 'message': 'הקובץ או הבקשה גדולים מדי', 'retriable': False}


class BodyTooLarge(HTTPException):
    """Raised from `receive`; an HTTPException so the request parser passes it on as a 413."""

    def __init__(self):
        super().__init__(413, TOO_LARGE)


class BodyLimit:
    """Refuse request bodies over the limit, whether or not they declare a Content-Length.

    A declared length over the limit is refused at once. A chunked body is counted as it streams
    in and stopped the moment it passes the limit, so nothing large is ever spooled to disk.
    """

    def __init__(self, app, limit: int):
        self.app = app
        self.limit = limit

    def _limit_for(self, scope) -> int:
        return WEBHOOK_MAX_BYTES if scope.get('path') == WEBHOOK_PATH else self.limit

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        limit = self._limit_for(scope)
        declared = dict(scope.get('headers') or []).get(b'content-length', b'')
        if declared.isdigit() and int(declared) > limit:
            return await self._refuse(send)
        seen = 0
        started = False

        async def counted_receive():
            nonlocal seen
            message = await receive()
            if message['type'] == 'http.request':
                seen += len(message.get('body', b''))
                if seen > limit:
                    raise BodyTooLarge()
            return message

        async def tracked_send(message):
            nonlocal started
            if message['type'] == 'http.response.start':
                started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, tracked_send)
        except BodyTooLarge:
            if not started:
                await self._refuse(send)

    @staticmethod
    async def _refuse(send):
        body = json.dumps({'detail': TOO_LARGE}, ensure_ascii=False).encode()
        await send({'type': 'http.response.start', 'status': 413,
                    'headers': [(b'content-type', b'application/json'),
                                (b'content-length', str(len(body)).encode())]})
        await send({'type': 'http.response.body', 'body': body})


SERVER_ERROR_MESSAGE = ('משהו השתבש אצלנו ולכן הפעולה לא הושלמה. נסו שוב בעוד רגע. אם זה חוזר, '
                        'מסרו לאחראי על המערכת את מספר הפנייה')
error_log = logging.getLogger('app.errors')


class ServerErrors:
    """No request ends in a bare 500 (fix round 5). An unexpected exception becomes
    `500 {"detail": {"code": "server_error", "message", "request_id"}}`; the log holds only the
    exception type and that short request id, never a traceback with values."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        started = False

        async def tracked_send(message):
            nonlocal started
            if message['type'] == 'http.response.start':
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except Exception as exc:
            request_id = secrets.token_hex(4)
            error_log.error('Request %s failed (%s)', request_id, type(exc).__name__)
            if started:
                return
            body = json.dumps({'detail': {'code': 'server_error', 'message': SERVER_ERROR_MESSAGE,
                                          'request_id': request_id}}, ensure_ascii=False).encode()
            await send({'type': 'http.response.start', 'status': 500,
                        'headers': [(b'content-type', b'application/json'),
                                    (b'content-length', str(len(body)).encode())]})
            await send({'type': 'http.response.body', 'body': body})


def _install_security_headers(app, cfg):
    @app.middleware('http')
    async def security_headers(request,call_next):
        if request.method not in ['GET','HEAD','OPTIONS'] and request.headers.get('sec-fetch-site')=='cross-site':
            return Response('Cross-site request blocked',status_code=403)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['Cache-Control']='no-store'
        response.headers['Content-Security-Policy']=CSP
        if not cfg.is_test:
            response.headers['Strict-Transport-Security']=HSTS
        return response


def create_app(settings=None):
    cfg = (settings or Settings()).prepare()
    quiet_http_logging()
    runtime = build_runtime(cfg)
    if cfg.seed:
        with runtime.factory() as db:
            seed(db)
    # The first admin from TIK_BOOTSTRAP_ADMIN_* (only when no staff user exists yet).
    with runtime.factory() as db:
        security.bootstrap_admin(db, cfg)

    @asynccontextmanager
    async def lifespan(app):
        thread = stop = None
        if cfg.workers:
            thread, stop = start_thread(runtime)
        yield
        if stop:
            stop.set()
            thread.join(timeout=3)

    # Staging hides the interactive API docs and schema.
    docs = {} if cfg.is_test else {'docs_url': None, 'redoc_url': None, 'openapi_url': None}
    app = FastAPI(title='Tik API', version=APP_VERSION, lifespan=lifespan, **docs)
    app.state.settings = cfg
    app.state.runtime = runtime
    app.state.factory = runtime.factory
    app.state.extractor = runtime.extractor
    # Added first, so it sits inside the header middleware and wraps the endpoint's own `receive`:
    # the limit is the largest upload (an .eml) plus room for the multipart envelope.
    app.add_middleware(BodyLimit, limit=max(cfg.max_bytes, cfg.email_max_bytes) + 2_000_000)
    _install_security_headers(app, cfg)
    app.add_middleware(ServerErrors)      # outermost of ours: catches everything below it
    register_routes(app, cfg)
    static = ROOT / 'dist'
    if static.exists():
        app.mount('/', StaticFiles(directory=static, html=True), name='frontend')
    return app


app = create_app()
