"""Background work: document jobs, then email polling, then WhatsApp media downloads.

The same loop runs in a thread inside the web process (`TIK_WORKERS=1`) or on its own:

    python -m app.worker

Failures are logged by step name and exception type only — never document contents,
codes or secrets — and the loop carries on.
"""
from dataclasses import dataclass, field
import logging
import os
import signal
import socket
import threading
import time

from .config import ROOT, Settings, debug_tracebacks
from .connectors import email as email_connector
from .connectors import whatsapp as whatsapp_connector
from .db import ConnectorState, current_revision, database, head_revision
from .extraction import extractor_for, external_from_settings
from .pipeline import process_job

logger = logging.getLogger('app.worker')  # stable name also under python -m
HEARTBEAT_KEY = 'worker'
HEARTBEAT_SECONDS = 15
JOB_BATCH = 20
IDLE_SECONDS = 0.4


@dataclass
class Runtime:
    """What the loop needs. Tests may swap `analyzer` / `external` on a live runtime."""
    settings: Settings
    engine: object
    factory: object
    extractor: object
    analyzer: object = None
    external: object = None
    next_email_poll: float = 0.0
    last_beat: float = 0.0
    processed: int = 0
    started_at: float = field(default_factory=time.time)


def build_runtime(settings=None, migrate=True) -> Runtime:
    """`migrate=False` for the separate worker process: only the web container migrates."""
    cfg = (settings if settings is not None else Settings()).prepare()  # idempotent
    engine, factory = database(cfg, migrate=migrate)
    return Runtime(settings=cfg, engine=engine, factory=factory,
                   extractor=extractor_for(cfg, ROOT), external=external_from_settings(cfg))


def _step(name, fn):
    """Run one step; log and swallow its failure so the other steps still run."""
    try:
        return bool(fn())
    except NotImplementedError:
        logger.debug('Worker step %s is not implemented yet', name)
    except Exception as exc:
        logger.error('Worker step %s failed (%s)', name, type(exc).__name__)
        logger.debug('Worker step %s failure detail', name, exc_info=debug_tracebacks())
    return False


def _process_jobs(runtime) -> int:
    done = 0
    while done < JOB_BATCH:
        handled = process_job(runtime.factory, runtime.settings, runtime.extractor,
                              runtime.analyzer, runtime.external)
        if not handled:
            break
        done += 1
    runtime.processed += done
    return done


def _poll_email(runtime) -> bool:
    now = time.time()
    if now < runtime.next_email_poll:
        return False
    runtime.next_email_poll = now + max(5, runtime.settings.imap_poll_seconds)
    return email_connector.poll(runtime.factory, runtime.settings)


def heartbeat(runtime, force=False):
    """Record that the worker is alive in `connector_state['worker']`."""
    now = time.time()
    if not force and now - runtime.last_beat < HEARTBEAT_SECONDS:
        return
    value = {'last_beat_at': now, 'pid': os.getpid(), 'host': socket.gethostname(),
             'started_at': runtime.started_at, 'processed': runtime.processed}
    with runtime.factory() as db:
        row = db.get(ConnectorState, HEARTBEAT_KEY)
        if row is None:
            db.add(ConnectorState(key=HEARTBEAT_KEY, value=value, updated_at=now))
        else:
            row.value = value
            row.updated_at = now
        db.commit()
    runtime.last_beat = now


def run_once(runtime) -> bool:
    """One pass over every source of work. Returns True when anything was done."""
    worked = _step('jobs', lambda: _process_jobs(runtime))
    worked = _step('email', lambda: _poll_email(runtime)) or worked
    worked = _step('whatsapp', lambda: whatsapp_connector.fetch_pending(runtime.factory, runtime.settings)) or worked
    _step('heartbeat', lambda: heartbeat(runtime))
    return worked


def run_forever(stop_event, runtime=None):
    runtime = runtime or build_runtime()
    _step('heartbeat', lambda: heartbeat(runtime, force=True))
    while not stop_event.is_set():
        if run_once(runtime):
            continue
        stop_event.wait(IDLE_SECONDS)


def start_thread(runtime) -> tuple[threading.Thread, threading.Event]:
    stop = threading.Event()
    thread = threading.Thread(target=run_forever, args=(stop, runtime), name='tik-worker', daemon=True)
    thread.start()
    return thread, stop


SCHEMA_WAIT_SECONDS = 5


def quiet_http_logging():
    """httpx logs every request URL at INFO; WhatsApp media URLs must not reach the logs."""
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)


def wait_for_schema(runtime, stop_event) -> bool:
    """Block until the web container has migrated the database to head (or we are told to stop)."""
    head = head_revision()
    warned = False
    while not stop_event.is_set():
        try:
            with runtime.engine.connect() as connection:
                if current_revision(connection) == head:
                    return True
        except Exception as exc:
            logger.debug('Schema check failed (%s)', type(exc).__name__)
        if not warned:
            logger.info('Waiting for the database schema to reach revision %s (run `python -m app.manage migrate`)', head)
            warned = True
        stop_event.wait(SCHEMA_WAIT_SECONDS)
    return False


def main():
    logging.basicConfig(level=os.getenv('TIK_LOG_LEVEL', 'INFO').upper(),
                        format='%(asctime)s %(levelname)s %(name)s %(message)s')
    quiet_http_logging()
    runtime = build_runtime(migrate=False)
    stop = threading.Event()
    for name in ('SIGINT', 'SIGTERM'):
        signal.signal(getattr(signal, name), lambda *_: stop.set())
    if not wait_for_schema(runtime, stop):
        return
    logger.info('Worker started (environment %s)', runtime.settings.environment)
    run_forever(stop, runtime)
    logger.info('Worker stopped')


if __name__ == '__main__':
    main()
