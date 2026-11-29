"""scripts/backup.py against the real PostgreSQL started by tests/conftest.py (TIK_TEST_POSTGRES=1)."""
import io
import os
import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT, Settings
from app.main import create_app
from scripts import backup as pgbackup
pytestmark = pytest.mark.skipif(os.getenv('TIK_TEST_POSTGRES') != '1', reason='needs TIK_TEST_POSTGRES=1 (a real PostgreSQL)')


def pg_bin():
    """pg_dump/pg_restore: TIK_PG_BIN or PATH when testing against an external server, else pgserver's."""
    if os.getenv('TIK_PG_BIN') or os.getenv('TIK_TEST_POSTGRES_URL'):
        return os.getenv('TIK_PG_BIN') or None
    import pgserver
    return str(Path(pgserver.__file__).parent / 'pginstall' / 'bin')


@pytest.fixture
def empty_database(extra_postgres_database):
    return extra_postgres_database()


def count_rows(database_url, table):
    import psycopg
    target, password = pgbackup.libpq_target(database_url)
    with psycopg.connect(target, password=password) as connection:
        return connection.execute(f'SELECT count(*) FROM {table}').fetchone()[0]


def populated(tmp_path):
    data = tmp_path / 'original'
    app = create_app(Settings(data_dir=data, workers=False))
    with TestClient(app) as client:
        csrf = client.post('/api/test/staff-login').json()['csrf']
        client.headers['X-CSRF-Token'] = csrf
        response = client.post('/api/cases/demo-maya-2025/uploads', data={'upload_id': 'backup-pg'},
                               files={'file': ('106.pdf', (ROOT / 'fixtures/106.pdf').read_bytes())})
        assert response.status_code == 200
        document = response.json()['receipt_id']
    return data, document


def test_postgres_backup_and_restore_round_trip(tmp_path, empty_database, monkeypatch):
    data, document = populated(tmp_path)
    archive = tmp_path / 'backup.tar'
    assert count_rows(os.environ['DATABASE_URL'], 'sessions') > 0
    manifest = pgbackup.backup(os.environ['DATABASE_URL'], data, archive, pg_bin())
    assert len(manifest['objects']) == 1
    assert oct(archive.stat().st_mode & 0o777) == '0o600'

    target = tmp_path / 'restored'
    pgbackup.restore(archive, empty_database, target, pg_bin())
    assert count_rows(empty_database, 'sessions') == 0
    assert count_rows(empty_database, 'documents') == 1
    assert sorted(p.name for p in (target / 'objects').iterdir()) == [manifest['objects'][0]['sha256']]

    monkeypatch.setenv('DATABASE_URL', empty_database)
    restored = create_app(Settings(data_dir=target, workers=False))
    with TestClient(restored) as client:
        assert client.get('/api/cases').status_code == 401  # sessions were not carried over
        csrf = client.post('/api/test/staff-login').json()['csrf']
        client.headers['X-CSRF-Token'] = csrf
        content = client.get('/api/documents/' + document + '/content').content
        assert content == (ROOT / 'fixtures/106.pdf').read_bytes()


def test_backup_refuses_to_overwrite(tmp_path):
    data, _ = populated(tmp_path)
    archive = tmp_path / 'exists.tar'
    archive.write_bytes(b'keep me')
    with pytest.raises(pgbackup.BackupError):
        pgbackup.backup(os.environ['DATABASE_URL'], data, archive, pg_bin())
    assert archive.read_bytes() == b'keep me'


def test_restore_refuses_existing_directory_and_non_empty_database(tmp_path, empty_database):
    data, _ = populated(tmp_path)
    archive = tmp_path / 'backup.tar'
    pgbackup.backup(os.environ['DATABASE_URL'], data, archive, pg_bin())
    with pytest.raises(pgbackup.BackupError, match='new or empty'):
        pgbackup.restore(archive, empty_database, data, pg_bin())
    with pytest.raises(pgbackup.BackupError, match='not empty'):
        pgbackup.restore(archive, os.environ['DATABASE_URL'], tmp_path / 'new', pg_bin())
    assert not (tmp_path / 'new').exists()


def test_restore_into_an_existing_empty_directory(tmp_path, empty_database):
    # A rebuilt server: the /data volume exists but is empty.
    data, _ = populated(tmp_path)
    archive = tmp_path / 'backup.tar'
    manifest = pgbackup.backup(os.environ['DATABASE_URL'], data, archive, pg_bin())
    volume = tmp_path / 'volume'
    volume.mkdir()
    pgbackup.restore(archive, empty_database, volume, pg_bin())
    assert sorted(p.name for p in volume.iterdir()) == ['objects']
    assert [p.name for p in (volume / 'objects').iterdir()] == [manifest['objects'][0]['sha256']]


def test_restore_rejects_a_tampered_original(tmp_path, empty_database):
    data, _ = populated(tmp_path)
    archive = tmp_path / 'backup.tar'
    manifest = pgbackup.backup(os.environ['DATABASE_URL'], data, archive, pg_bin())
    sha = manifest['objects'][0]['sha256']
    tampered = tmp_path / 'tampered.tar'
    with tarfile.open(archive) as source, tarfile.open(tampered, 'x') as target:
        for member in source.getmembers():
            content = source.extractfile(member).read()
            if member.name == 'objects/' + sha:
                content = content[:-1] + bytes([content[-1] ^ 1])
            member.size = len(content)
            target.addfile(member, io.BytesIO(content))
    with pytest.raises(pgbackup.BackupError, match='Integrity'):
        pgbackup.restore(tampered, empty_database, tmp_path / 'restored', pg_bin())
    assert not (tmp_path / 'restored').exists()
    assert pgbackup.database_is_empty(*pgbackup.libpq_target(empty_database))  # nothing was restored


def test_sqlite_url_is_refused():
    with pytest.raises(pgbackup.BackupError, match='backup_test.py'):
        pgbackup.libpq_target('sqlite:///tmp/x.sqlite')
