"""The deployment files agree with the code after the merge (integration checks)."""
from pathlib import Path
import re

from app.config import ROOT

EXAMPLE = ROOT / '.env.staging.example'
# Read by compose.staging.yaml or deploy/Caddyfile, not by the application.
DEPLOYMENT_ONLY = {'POSTGRES_DB', 'POSTGRES_USER', 'POSTGRES_PASSWORD', 'TIK_ACME_EMAIL', 'TIK_DOMAIN',
                   'TIK_EDGE_SUBNET', 'TIK_IMAGE', 'TIK_PROXY_MAX_BODY'}


def names_in_example() -> set[str]:
    names = set()
    for line in EXAMPLE.read_text(encoding='utf-8').splitlines():
        match = re.match(r'^#?\s?([A-Z][A-Z0-9_]+)=', line)
        if match:
            names.add(match.group(1))
    return names


def names_read_by_the_app() -> set[str]:
    """Every environment variable the Python application reads."""
    names = set(re.findall(r"_env[a-z_]*\('([A-Z0-9_]+)'", (ROOT / 'app/config.py').read_text()))
    for path in (ROOT / 'app').rglob('*.py'):
        names |= set(re.findall(r"os\.(?:getenv|environ\.get)\('((?:TIK|WHATSAPP|ANTHROPIC)_[A-Z0-9_]*)'",
                                path.read_text(encoding='utf-8')))
    return names


def test_env_example_lists_exactly_the_settings_the_app_reads():
    example = names_in_example()
    app = names_read_by_the_app()
    assert app - example == set(), 'settings read by the app but missing from .env.staging.example'
    assert example - app - DEPLOYMENT_ONLY == set(), 'names in .env.staging.example that nothing reads'


def test_deployment_only_names_are_really_used_by_the_deployment_files():
    text = (ROOT / 'compose.staging.yaml').read_text() + (ROOT / 'deploy/Caddyfile').read_text()
    assert {name for name in DEPLOYMENT_ONLY if name not in text} == set()


def test_image_copies_what_the_runtime_needs():
    dockerfile = (ROOT / 'Dockerfile').read_text()
    for line in ['COPY app ./app', 'COPY migrations ./migrations', 'COPY scripts/backup.py ./scripts/backup.py']:
        assert line in dockerfile
    for package in ['tesseract-ocr-heb', 'tesseract-ocr-eng', 'tesseract-ocr-osd', 'postgresql-client-17']:
        assert package in dockerfile
    assert (ROOT / 'migrations/alembic.ini').exists() and (ROOT / 'migrations/env.py').exists()


def test_entrypoint_commands_exist():
    entrypoint = (ROOT / 'deploy/entrypoint.sh').read_text()
    assert 'python -m app.manage migrate' in entrypoint and 'python -m app.worker' in entrypoint
    assert 'uvicorn app.main:app' in entrypoint and '/app/scripts/backup.py' in entrypoint
    from app import manage
    assert {'migrate', 'create-admin', 'reset-password', 'list-users', 'seed-demo'} <= set(manage.COMMANDS)


def test_published_port_is_not_only_on_an_internal_network():
    compose = (ROOT / 'compose.yaml').read_text()
    assert '127.0.0.1:8000:8000' in compose
    assert 'networks: [private_test, loopback]' in compose and 'loopback: {}' in compose


# ---------------------------------------------------------------- settings requested by packages

def test_blank_values_count_as_unset(monkeypatch, tmp_path):
    from app.config import Settings
    monkeypatch.setenv('WHATSAPP_GRAPH_BASE', '')
    monkeypatch.setenv('TIK_IMAP_FOLDER', '  ')
    monkeypatch.setenv('WHATSAPP_MEDIA_HOSTS', '')
    monkeypatch.setenv('TIK_WHATSAPP_RESTRICTED_KINDS', '')
    cfg = Settings(data_dir=tmp_path)
    assert cfg.whatsapp_graph_base == 'https://graph.facebook.com'
    assert cfg.imap_folder == 'INBOX'
    assert cfg.whatsapp_media_hosts == ('lookaside.fbsbx.com',)
    assert cfg.whatsapp_restricted_kinds == frozenset({'106', '867', 'id'})


def test_media_hosts_default_and_override(monkeypatch, tmp_path):
    from app.config import Settings
    monkeypatch.delenv('WHATSAPP_MEDIA_HOSTS', raising=False)
    assert Settings(data_dir=tmp_path).whatsapp_media_hosts == ('lookaside.fbsbx.com',)
    monkeypatch.setenv('WHATSAPP_MEDIA_HOSTS', 'Media.Example.Invalid, other.example.invalid')
    assert Settings(data_dir=tmp_path).whatsapp_media_hosts == ('media.example.invalid', 'other.example.invalid')


def test_httpx_request_lines_are_not_logged(tmp_path):
    import logging
    from app.config import Settings
    from app.main import create_app
    logging.getLogger('httpx').setLevel(logging.NOTSET)
    create_app(Settings(data_dir=tmp_path, workers=0))
    assert logging.getLogger('httpx').getEffectiveLevel() >= logging.WARNING


def test_bootstrap_admin_is_created_at_startup(tmp_path):
    from app.db import StaffUser
    from app.main import create_app
    from test_auth_support import PASSWORD, staging_settings
    app = create_app(staging_settings(tmp_path, bootstrap_admin_username='first.admin',
                                      bootstrap_admin_password=PASSWORD))
    with app.state.factory() as db:
        users = db.query(StaffUser).all()
    assert [(u.username, u.role, u.must_change_password) for u in users] == [('first.admin', 'admin', True)]
