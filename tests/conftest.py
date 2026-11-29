"""Shared test setup.

By default this file does nothing and every test uses its own SQLite file, as in v0.1.0.

With TIK_TEST_POSTGRES=1 the whole suite runs against a real PostgreSQL server:

- one server is started for the session from the `pgserver` wheel (it bundles the PostgreSQL
  binaries, so no system installation or Docker is needed; see requirements-dev.txt), or, when
  TIK_TEST_POSTGRES_URL is set (CI with a PostgreSQL service container), that existing server is
  used instead, for example postgresql://postgres:postgres@localhost:5432/postgres;
- every test gets a brand-new, empty database through the DATABASE_URL environment variable,
  which `Settings.database_url` reads as its default;
- the database is dropped after the test, so tests cannot leak state into each other.

Tests that only make sense on SQLite can use the `sqlite_only` marker or check `USING_POSTGRES`.
"""
import os
from pathlib import Path
import shutil
import tempfile
import uuid

import pytest

USING_POSTGRES = os.getenv('TIK_TEST_POSTGRES') == '1'


def pytest_configure(config):
    config.addinivalue_line('markers', 'sqlite_only(reason): test depends on the SQLite file layout')


def pytest_collection_modifyitems(config, items):
    if not USING_POSTGRES:
        return
    for item in items:
        marker = item.get_closest_marker('sqlite_only')
        # test_backup.py exercises scripts/backup_test.py, which copies the SQLite file directly.
        # It is left unmodified, so it is skipped here by file name.
        sqlite_file = item.path.name == 'test_backup.py'
        if marker is not None or sqlite_file:
            reason = 'SQLite-specific: copies the SQLite database file (PostgreSQL backups are covered by test_backup_postgres.py)'
            if marker is not None and marker.args:
                reason = marker.args[0]
            item.add_marker(pytest.mark.skip(reason=reason))


@pytest.fixture(scope='session')
def postgres_server():
    """One PostgreSQL server for the whole session, or None when running on SQLite."""
    if not USING_POSTGRES:
        yield None
        return
    external = os.getenv('TIK_TEST_POSTGRES_URL')
    if external:
        yield ExternalServer(external)
        return
    try:
        import pgserver
    except ImportError:
        pytest.exit('TIK_TEST_POSTGRES=1 needs the pgserver package: pip install -r requirements-dev.txt', returncode=4)
    # Not under pytest's tmp_path: pytest deletes old /tmp/pytest-of-<user>/pytest-N folders when
    # another pytest run starts (for example a second checkout on the same machine), which would
    # pull the data directory out from under a running server.
    data_dir = Path(tempfile.mkdtemp(prefix='tik-test-postgres-'))
    server = pgserver.get_server(data_dir, cleanup_mode='delete')
    try:
        yield server
    finally:
        server.cleanup()
        shutil.rmtree(data_dir, ignore_errors=True)


class ExternalServer:
    """An already running PostgreSQL, given by a superuser URL. Same interface as pgserver's."""

    def __init__(self, url):
        self.url = url

    def get_uri(self, database=None):
        return self.url


def _admin_url(server):
    from sqlalchemy.engine import make_url
    return make_url(server.get_uri()).set(drivername='postgresql+psycopg')


def _run_admin(server, statement):
    import psycopg
    url = make_libpq_url(server)
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(statement)


def make_libpq_url(server, database='postgres'):
    """A plain libpq URL (for psycopg and pg_dump) pointing at one database of the test server."""
    from sqlalchemy.engine import make_url
    return make_url(server.get_uri()).set(database=database).render_as_string(hide_password=False)


@pytest.fixture
def postgres_database(postgres_server):
    """Name of this test's fresh database, or None on SQLite."""
    if postgres_server is None:
        yield None
        return
    name = 'tik_' + uuid.uuid4().hex[:16]
    _run_admin(postgres_server, f'CREATE DATABASE "{name}"')
    try:
        yield name
    finally:
        # Application engines from the test may still hold pooled connections; FORCE closes them.
        _run_admin(postgres_server, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def extra_postgres_database(postgres_server):
    """Factory for additional empty databases (for example a restore target), dropped afterwards."""
    created = []

    def create():
        if postgres_server is None:
            pytest.skip('needs TIK_TEST_POSTGRES=1')
        name = 'tik_extra_' + uuid.uuid4().hex[:12]
        _run_admin(postgres_server, f'CREATE DATABASE "{name}"')
        created.append(name)
        return _admin_url(postgres_server).set(database=name).render_as_string(hide_password=False)

    yield create
    for name in created:
        _run_admin(postgres_server, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture(autouse=True)
def _database_url_per_test(request, monkeypatch):
    """Point Settings at this test's PostgreSQL database. A no-op on SQLite."""
    if not USING_POSTGRES:
        yield
        return
    if request.node.get_closest_marker('skip') is not None:
        yield
        return
    server = request.getfixturevalue('postgres_server')
    name = request.getfixturevalue('postgres_database')
    url = _admin_url(server).set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv('DATABASE_URL', url)
    yield
