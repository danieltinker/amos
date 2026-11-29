"""FastAPI application factory. `app.main:app` is what uvicorn serves."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles

from . import security
from .api import register_routes
from .config import APP_VERSION, ROOT, Settings
from .seed import seed
from .worker import build_runtime, quiet_http_logging, start_thread

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'")
HSTS = 'max-age=31536000; includeSubDomains'


def _install_security_headers(app, cfg):
    @app.middleware('http')
    async def security_headers(request,call_next):
        if request.headers.get('content-length','').isdigit() and int(request.headers['content-length'])>max(cfg.max_bytes,cfg.email_max_bytes)+2_000_000:
            return Response('File too large',status_code=413)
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
    _install_security_headers(app, cfg)
    register_routes(app, cfg)
    static = ROOT / 'dist'
    if static.exists():
        app.mount('/', StaticFiles(directory=static, html=True), name='frontend')
    return app


app = create_app()
