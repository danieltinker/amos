"""Liveness, readiness, public configuration and the document catalog (spec §4, §7)."""
import os
import shutil
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from .. import malware
from ..config import APP_VERSION
from ..connectors import whatsapp as whatsapp_connector
from ..contracts import CATALOG, KINDS
from ..db import ConnectorState, Job, current_revision, head_revision
from ..worker import HEARTBEAT_KEY, health_max_age
from .deps import factory_of, runtime_of, settings_of

router = APIRouter()


@router.get('/api/health')
def health(request: Request):
    cfg = settings_of(request)
    environment = 'isolated_test' if cfg.is_test else cfg.environment
    return {'status': 'ok', 'environment': environment, 'live_connections': False, 'version': APP_VERSION}


@router.get('/api/config')
def public_config(request: Request):
    cfg = settings_of(request)
    return {'environment': cfg.environment, 'product': 'תיק', 'version': APP_VERSION,
            'test_login': cfg.is_test, 'portal_enabled': bool(cfg.portal_enabled),
            'mfa_required': bool(cfg.require_mfa)}


@router.get('/api/capabilities')
def capabilities(request: Request):
    cfg = settings_of(request)
    return {'environment': cfg.environment, 'storage': 'persistent local private objects',
            'database': runtime_of(request).engine.dialect.name,
            'sms': 'test_outbox' if cfg.is_test else 'none',
            'whatsapp': _whatsapp_capability(cfg),
            'extraction': 'exact synthetic fixtures; other files require manual review' if cfg.is_test
                          else 'local analysis; other files require manual review',
            'liram': 'contract simulator only', 'production_enabled': False, 'heic': False,
            'malware_scanner': 'clamav' if malware.configured(cfg) else 'not configured'}


def _whatsapp_capability(cfg):
    if whatsapp_connector.configured(cfg):
        return 'cloud api: signed webhook and media download'
    return 'manual upload only' + (' + test simulator' if cfg.is_test else '')


@router.get('/api/catalog')
def catalog():
    return KINDS


@router.get('/api/catalog/details')
def catalog_details():
    return CATALOG


def _check_database(db):
    db.execute(text('SELECT 1'))
    current = current_revision(db.connection())
    head = head_revision()
    return {'ok': current == head, 'revision': current, 'head': head}


def _check_storage(cfg):
    probe = cfg.data_dir / 'objects' / f'.ready-{os.getpid()}'
    probe.write_bytes(b'ok')
    probe.unlink()
    return {'ok': True}


def _check_disk(cfg):
    """Free space where originals and the database files are written (V17)."""
    usage = shutil.disk_usage(cfg.data_dir)
    free_mb = usage.free // (1024 * 1024)
    return {'ok': free_mb >= cfg.min_free_mb, 'free_mb': free_mb, 'min_mb': cfg.min_free_mb}


def _check_worker(db, cfg):
    """Same limit as the worker container's own health check (app.worker.health_max_age), so one
    long document (OCR budget plus the external reader's timeout) is not mistaken for a dead worker."""
    limit = health_max_age(cfg)
    row = db.get(ConnectorState, HEARTBEAT_KEY)
    if not row:
        return {'ok': False, 'age_seconds': None, 'max_age_seconds': limit}
    age = time.time() - float(row.value.get('last_beat_at', 0))
    return {'ok': age <= limit, 'age_seconds': round(age, 1), 'max_age_seconds': limit}


def _guarded(check, *args):
    try:
        return check(*args)
    except Exception as exc:
        return {'ok': False, 'error': type(exc).__name__}


@router.get('/api/ready')
def ready(request: Request):
    cfg = settings_of(request)
    with factory_of(request)() as db:
        checks = {'database': _guarded(_check_database, db),
                  'storage': _guarded(_check_storage, cfg),
                  'disk': _guarded(_check_disk, cfg),
                  'worker': _guarded(_check_worker, db, cfg)}
        try:
            depth = db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(['pending', 'processing'])))
        except Exception:
            depth = None
    ok = all(item.get('ok') for item in checks.values())
    body = {'ready': ok, 'checks': checks, 'queue_depth': depth}
    return JSONResponse(body, status_code=200 if ok else 503)
