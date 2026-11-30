"""`python -m app.worker check`: the worker container's health check."""
import os
import socket
import subprocess
import sys
import time

from app import worker
from app.config import ROOT, Settings
from app.db import ConnectorState, database


def settings(tmp_path):
    return Settings(data_dir=tmp_path, workers=False)


def beat(cfg, **value):
    _, factory = database(cfg, migrate=False)
    with factory() as db:
        row = db.get(ConnectorState, worker.HEARTBEAT_KEY)
        if row is None:
            db.add(ConnectorState(key=worker.HEARTBEAT_KEY, value=value, updated_at=time.time()))
        else:
            row.value = value
        db.commit()


def test_unhealthy_before_the_schema_exists(tmp_path):
    ok, message = worker.health_check(settings(tmp_path))
    assert not ok and 'schema' in message


def test_unhealthy_without_a_heartbeat_then_healthy_after_one(tmp_path):
    cfg = settings(tmp_path)
    runtime = worker.build_runtime(cfg)          # migrates, as the web container does
    ok, message = worker.health_check(cfg)
    assert not ok and 'no heartbeat' in message
    worker.heartbeat(runtime, force=True)
    ok, message = worker.health_check(cfg)
    assert ok, message


def test_a_stale_heartbeat_is_unhealthy(tmp_path):
    cfg = settings(tmp_path)
    worker.build_runtime(cfg)
    beat(cfg, last_beat_at=time.time() - 600, host=socket.gethostname())
    ok, message = worker.health_check(cfg)
    assert not ok and 'stuck or stopped' in message


def test_another_hosts_heartbeat_does_not_count(tmp_path):
    cfg = settings(tmp_path)
    worker.build_runtime(cfg)
    beat(cfg, last_beat_at=time.time(), host='some-other-container')
    ok, message = worker.health_check(cfg)
    assert not ok and 'another host' in message


def test_slow_batches_keep_beating(tmp_path, monkeypatch):
    """Each processed job may refresh the heartbeat, so a long OCR batch is not 'stuck'."""
    cfg = settings(tmp_path)
    runtime = worker.build_runtime(cfg)
    jobs = iter([True, True, False])
    monkeypatch.setattr(worker, 'process_job', lambda *args: next(jobs))
    beats = []
    monkeypatch.setattr(worker, 'heartbeat', lambda rt, force=False: beats.append(force))
    assert worker._process_jobs(runtime) == 2
    assert len(beats) == 2 and runtime.processed == 2


def test_command_line_exit_status(tmp_path):
    cfg = settings(tmp_path)
    runtime = worker.build_runtime(cfg)
    env = {'TIK_ENV': 'test', 'TIK_DATA_DIR': str(tmp_path), 'PATH': '/usr/bin:/bin'}
    if os.getenv('DATABASE_URL'):
        env['DATABASE_URL'] = os.environ['DATABASE_URL']
    run = lambda: subprocess.run([sys.executable, '-m', 'app.worker', 'check'], cwd=ROOT, env=env,
                                 capture_output=True, text=True, timeout=60)
    first = run()
    assert first.returncode == 1 and first.stdout.startswith('unhealthy: no heartbeat')
    worker.heartbeat(runtime, force=True)
    second = run()
    assert second.returncode == 0 and second.stdout.startswith('healthy: ')


def test_readiness_uses_the_same_limit_as_the_worker_check(tmp_path):
    """Busy with one long document: still ready. Worker really gone: not ready."""
    from fastapi.testclient import TestClient
    from app.main import create_app
    cfg = settings(tmp_path)
    app = create_app(cfg)
    limit = worker.health_max_age(app.state.settings)
    assert limit > 120  # longer than OCR plus the default Claude timeout
    host = socket.gethostname()
    with TestClient(app) as client:
        beat(app.state.settings, last_beat_at=time.time() - (limit - 30), host=host)
        busy = client.get('/api/ready').json()['checks']['worker']
        assert busy['ok'] and busy['max_age_seconds'] == limit
        ok, _ = worker.health_check(app.state.settings)
        assert ok
        beat(app.state.settings, last_beat_at=time.time() - (limit + 30), host=host)
        response = client.get('/api/ready')
        assert response.status_code == 503 and not response.json()['checks']['worker']['ok']
        ok, _ = worker.health_check(app.state.settings)
        assert not ok
