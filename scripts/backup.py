"""Backup and restore for a PostgreSQL deployment of Tik: the database plus every stored original.

A backup is one tar file containing

    manifest.json        what is inside, with SHA-256 hashes
    database.dump        pg_dump custom format (restore with pg_restore)
    objects/<sha256>     every original file referenced by the documents table

The database dump and the list of objects come from the same PostgreSQL snapshot, so the backup is a
consistent cut even while the application is running: originals are content-addressed and written
before their document row is committed, so every row in the snapshot has its file on disk.

Rows of `sessions`, `challenges` (portal login codes) and `auth_events` (login throttling) are left
out of the dump. A restored system therefore starts with nobody signed in.

Restore refuses to overwrite anything: the target data directory must not exist or be empty, and
the target database must exist and be empty. Every hash is checked before anything is written, and the
restored documents table is checked against the manifest afterwards.

Usage (inside the app container, where DATABASE_URL and TIK_DATA_DIR are already set):

    python scripts/backup.py backup  /backups/tik-2026-01-31.tar
    python scripts/backup.py restore /backups/tik-2026-01-31.tar \\
        --database-url postgresql+psycopg://USER@HOST/EMPTY_DB --data-dir /restore/data

The database password is taken from DATABASE_URL and handed to pg_dump / pg_restore through the
PGPASSWORD environment variable, never on the command line. Backups contain client documents and
personal data: store them encrypted and with the same care as the server itself.

For the local SQLite test layout use scripts/backup_test.py instead.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

import psycopg
from sqlalchemy.engine import make_url

SCHEMA = 'tik.backup.v1'
EXCLUDED_TABLE_DATA = ['sessions', 'challenges', 'auth_events']
SHA256 = re.compile(r'[a-f0-9]{64}')
COPY_BYTES = 1024 * 1024


class BackupError(Exception):
    pass


# ---------------------------------------------------------------------------------------------
# Connection details
# ---------------------------------------------------------------------------------------------

def libpq_target(database_url: str):
    """Split a SQLAlchemy URL into (libpq URL without password, password)."""
    url = make_url(database_url)
    if not url.drivername.startswith('postgresql'):
        raise BackupError('This tool supports PostgreSQL only. For the SQLite test layout use scripts/backup_test.py.')
    password = url.password
    plain = url.set(drivername='postgresql', password=None)
    return plain.render_as_string(hide_password=False), password


def tool_path(name: str, pg_bin: str | None) -> str:
    folder = pg_bin or os.getenv('TIK_PG_BIN')
    if folder:
        candidate = Path(folder) / name
        if not candidate.exists():
            raise BackupError(f'{name} not found in {folder}')
        return str(candidate)
    found = shutil.which(name)
    if not found:
        raise BackupError(f'{name} is not installed (install the PostgreSQL client matching the server version)')
    return found


def tool_environment(password: str | None) -> dict:
    environment = dict(os.environ)
    if password:
        environment['PGPASSWORD'] = password
    return environment


def run_tool(command: list[str], password: str | None):
    result = subprocess.run(command, env=tool_environment(password), capture_output=True, text=True)
    if result.returncode != 0:
        # pg_dump / pg_restore errors name tables and options, not passwords.
        raise BackupError(f'{Path(command[0]).name} failed: {result.stderr.strip()[-2000:]}')
    return result


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(COPY_BYTES), b''):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------------------------

def backup(database_url: str, data_dir: Path, output: Path, pg_bin: str | None = None,
           stream=None, work_dir: Path | None = None) -> dict:
    """Write a verified archive to `output`, or, with `stream` (a binary file object such as
    stdout), stream it there without ever holding a second copy of the originals on disk. Only the
    database dump is staged, in `work_dir` (default: the data directory's parent)."""
    if stream is None and output.exists():
        raise BackupError(f'Refusing to overwrite an existing backup: {output}')
    objects_dir = data_dir / 'objects'
    if not objects_dir.is_dir():
        raise BackupError(f'No objects directory under {data_dir}')
    target, password = libpq_target(database_url)
    pg_dump = tool_path('pg_dump', pg_bin)

    staging = work_dir or (data_dir.parent if stream is not None else output.parent)
    staging.mkdir(parents=True, exist_ok=True)
    # Work next to the output, not in /tmp: in the container /tmp is a small in-memory tmpfs.
    with tempfile.TemporaryDirectory(prefix='.tik-backup-', dir=staging) as work:
        dump_path = Path(work) / 'database.dump'
        # Hold one repeatable-read transaction open: its exported snapshot is what pg_dump dumps and
        # what the object list is read from.
        with psycopg.connect(target, password=password) as connection:
            connection.execute('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
            snapshot = connection.execute('SELECT pg_export_snapshot()').fetchone()[0]
            hashes = sorted({row[0] for row in connection.execute('SELECT sha256 FROM documents')})
            server_version = connection.execute('SHOW server_version').fetchone()[0]
            revision = read_revision(connection)
            command = [pg_dump, '--format=custom', '--no-owner', '--no-privileges',
                       f'--snapshot={snapshot}', f'--file={dump_path}', f'--dbname={target}']
            for table in EXCLUDED_TABLE_DATA:
                command.append(f'--exclude-table-data={table}')
            run_tool(command, password)
            connection.rollback()

        objects = []
        for sha in hashes:
            if not SHA256.fullmatch(sha):
                raise BackupError(f'Unexpected object name in documents table: {sha!r}')
            path = objects_dir / sha
            if not path.exists():
                raise BackupError(f'Original file missing for a stored document: {sha}')
            if sha256_file(path) != sha:
                raise BackupError(f'Original file failed its integrity check: {sha}')
            objects.append({'sha256': sha, 'bytes': path.stat().st_size})

        manifest = {
            'schema': SCHEMA,
            'created_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'database': {
                'file': 'database.dump',
                'format': 'pg_dump-custom',
                'sha256': sha256_file(dump_path),
                'server_version': server_version,
                'alembic_revision': revision,
                'excluded_table_data': EXCLUDED_TABLE_DATA,
            },
            'objects': objects,
        }
        if stream is not None:
            with tarfile.open(fileobj=stream, mode='w|') as archive:
                write_members(archive, manifest, dump_path, objects_dir, objects)
            stream.flush()
            return manifest
        output.parent.mkdir(parents=True, exist_ok=True)
        partial = output.with_name(output.name + '.partial')
        with tarfile.open(partial, 'x') as archive:
            write_members(archive, manifest, dump_path, objects_dir, objects)
        os.chmod(partial, 0o600)
        # Only a complete archive gets the final name.
        try:
            os.link(partial, output)
            partial.unlink()
        except FileExistsError:
            partial.unlink()
            raise BackupError(f'Refusing to overwrite an existing backup: {output}')
        except OSError:
            # Some volume types do not support hard links; fall back to a rename.
            if output.exists():
                raise BackupError(f'Refusing to overwrite an existing backup: {output}')
            os.rename(partial, output)
    return manifest


def write_members(archive, manifest, dump_path, objects_dir, objects):
    add_bytes(archive, 'manifest.json', json.dumps(manifest, indent=2).encode())
    archive.add(dump_path, 'database.dump')
    for item in objects:
        archive.add(objects_dir / item['sha256'], 'objects/' + item['sha256'])


def read_revision(connection):
    exists = connection.execute("SELECT to_regclass('alembic_version') IS NOT NULL").fetchone()[0]
    if not exists:
        return None
    row = connection.execute('SELECT version_num FROM alembic_version').fetchone()
    return row[0] if row else None


def add_bytes(archive, name, data):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = int(time.time())
    info.mode = 0o600
    archive.addfile(info, io.BytesIO(data))


# ---------------------------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------------------------

def read_manifest(archive) -> dict:
    member = archive.getmember('manifest.json')
    manifest = json.loads(archive.extractfile(member).read())
    if manifest.get('schema') != SCHEMA:
        raise BackupError('Unknown backup format')
    hashes = [item['sha256'] for item in manifest['objects']]
    if not all(SHA256.fullmatch(sha) for sha in hashes) or len(set(hashes)) != len(hashes):
        raise BackupError('Invalid object list in manifest')
    expected = {'manifest.json', 'database.dump'} | {'objects/' + sha for sha in hashes}
    names = [member.name for member in archive.getmembers()]
    if set(names) != expected or len(names) != len(expected):
        raise BackupError('Archive contains unexpected or duplicate entries')
    if not all(member.isfile() for member in archive.getmembers()):
        raise BackupError('Archive contains something other than regular files')
    return manifest


def extract_verified(archive, name: str, destination: Path, expected_sha: str):
    digest = hashlib.sha256()
    source = archive.extractfile(archive.getmember(name))
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as handle:
        for block in iter(lambda: source.read(COPY_BYTES), b''):
            digest.update(block)
            handle.write(block)
        handle.flush()
        os.fsync(handle.fileno())
    if digest.hexdigest() != expected_sha:
        raise BackupError(f'Integrity check failed for {name}')


def database_is_empty(target: str, password: str | None) -> bool:
    with psycopg.connect(target, password=password) as connection:
        count = connection.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
        ).fetchone()[0]
    return count == 0


def restore(archive_path: Path, database_url: str, data_dir: Path, pg_bin: str | None = None) -> dict:
    # The data directory may be new, or an existing EMPTY directory (for example the fresh /data
    # volume of a rebuilt server). Anything inside it means it is in use: refuse.
    existing = data_dir.exists()
    if existing and (not data_dir.is_dir() or any(data_dir.iterdir())):
        raise BackupError(f'Restore data directory must be new or empty: {data_dir}')
    target, password = libpq_target(database_url)
    if not database_is_empty(target, password):
        raise BackupError('Restore target database is not empty; create a new empty database first')
    pg_restore = tool_path('pg_restore', pg_bin)

    # Stage on the same filesystem as the destination so the final step is an atomic rename.
    staging_root = data_dir if existing else data_dir.parent
    staging_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, 'r:') as archive, \
            tempfile.TemporaryDirectory(prefix='.tik-restore-', dir=staging_root) as work:
        manifest = read_manifest(archive)
        staged = Path(work) / 'data'
        objects_dir = staged / 'objects'
        objects_dir.mkdir(parents=True, mode=0o700)
        os.chmod(staged, 0o700)
        dump_path = Path(work) / 'database.dump'
        # Check every hash before the database is touched.
        extract_verified(archive, 'database.dump', dump_path, manifest['database']['sha256'])
        for item in manifest['objects']:
            sha = item['sha256']
            extract_verified(archive, 'objects/' + sha, objects_dir / sha, sha)

        run_tool([pg_restore, '--no-owner', '--no-privileges', '--exit-on-error', '--single-transaction',
                  f'--dbname={target}', str(dump_path)], password)

        with psycopg.connect(target, password=password) as connection:
            restored = sorted({row[0] for row in connection.execute('SELECT sha256 FROM documents')})
            leftovers = sum(connection.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
                            for table in EXCLUDED_TABLE_DATA if table_exists(connection, table))
        if restored != [item['sha256'] for item in manifest['objects']]:
            raise BackupError('Restored documents do not match the backed-up originals')
        if leftovers:
            raise BackupError('Restored database unexpectedly contains sessions or login codes')
        if existing:
            os.replace(objects_dir, data_dir / 'objects')
        else:
            os.replace(staged, data_dir)
    return manifest


def table_exists(connection, table):
    return connection.execute('SELECT to_regclass(%s) IS NOT NULL', [table]).fetchone()[0]


# ---------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description='Back up or restore a PostgreSQL Tik deployment (database + originals).')
    parser.add_argument('action', choices=['backup', 'restore'])
    parser.add_argument('archive', type=Path,
                        help='backup file to write (backup) or read (restore); for backup, "-" streams the '
                             'archive to standard output (nothing large is written inside the container)')
    parser.add_argument('--work-dir', type=Path, default=None,
                        help='where the database dump is staged while streaming (default: beside the data directory)')
    parser.add_argument('--database-url', default=os.getenv('DATABASE_URL'),
                        help='defaults to DATABASE_URL; for restore, an EMPTY database')
    parser.add_argument('--data-dir', type=Path, default=os.getenv('TIK_DATA_DIR'),
                        help='defaults to TIK_DATA_DIR; for restore, a new or empty directory')
    parser.add_argument('--pg-bin', default=None, help='folder containing pg_dump/pg_restore (default: PATH)')
    args = parser.parse_args(argv)
    if not args.database_url or not args.data_dir:
        parser.error('--database-url and --data-dir are required (or set DATABASE_URL and TIK_DATA_DIR)')
    try:
        if args.action == 'backup' and str(args.archive) == '-':
            manifest = backup(args.database_url, Path(args.data_dir), args.archive, args.pg_bin,
                              stream=sys.stdout.buffer, work_dir=args.work_dir)
        elif args.action == 'backup':
            manifest = backup(args.database_url, Path(args.data_dir), args.archive, args.pg_bin)
        else:
            manifest = restore(args.archive, args.database_url, Path(args.data_dir), args.pg_bin)
    except BackupError as error:
        print(f'{args.action} FAILED: {error}', file=sys.stderr)
        return 1
    streaming = args.action == 'backup' and str(args.archive) == '-'
    print(f'{args.action} verified: database + {len(manifest["objects"])} original files '
          f'(revision {manifest["database"]["alembic_revision"] or "unknown"})',
          file=sys.stderr if streaming else sys.stdout)
    return 0


if __name__ == '__main__':
    sys.exit(main())
