"""Settings and environment rules (spec §2)."""
import pytest

from app.config import Settings

STAGING = {'TIK_ENV': 'staging', 'TIK_SECRET_KEY': 's' * 40, 'TIK_PUBLIC_URL': 'https://tik.example.invalid',
           'TIK_ALLOW_SQLITE': '1'}


def _env(monkeypatch, tmp_path, values):
    for key in ['TIK_ENV', 'TIK_SECRET_KEY', 'DATABASE_URL', 'TIK_PUBLIC_URL', 'TIK_ALLOW_SQLITE', 'TIK_SEED',
                'TIK_PORTAL_ENABLED', 'TIK_SMTP_HOST', 'TIK_SMTP_FROM', 'WHATSAPP_APP_SECRET',
                'TIK_EXTERNAL_CHANNELS', 'TIK_WORKERS']:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('TIK_DATA_DIR', str(tmp_path))
    values = dict(values)
    if values.get('DATABASE_URL') == 'sqlite':
        values['DATABASE_URL'] = 'sqlite:///' + str(tmp_path / 'staging.sqlite')
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_test_environment_defaults(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, {})
    cfg = Settings().prepare()
    assert cfg.environment == 'test' and cfg.seed is True and cfg.portal_enabled is True
    assert cfg.analysis_isolation == 'inline' and cfg.workers == 1
    assert cfg.database_url.startswith('sqlite:///') and len(cfg.secret) == 64
    assert cfg.webhook_secret == cfg.secret
    assert cfg.max_bytes == 20 * 1024 * 1024 and cfg.email_max_bytes == 25 * 1024 * 1024
    assert cfg.external_extractor == 'none' and cfg.external_channels == frozenset()
    assert cfg.whatsapp_restricted_kinds == {'106', '867', 'id'}
    assert cfg.imap_port == 993 and cfg.imap_folder == 'INBOX' and cfg.imap_mark_seen is True
    assert cfg.whatsapp_graph_base == 'https://graph.facebook.com' and cfg.clamav_port == 3310
    assert not cfg.secure_cookies


def test_staging_names_every_missing_setting(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, {'TIK_ENV': 'staging'})
    with pytest.raises(RuntimeError) as failure:
        Settings().prepare()
    message = str(failure.value)
    assert 'TIK_SECRET_KEY' in message and 'DATABASE_URL' in message and 'TIK_PUBLIC_URL' in message


@pytest.mark.parametrize('override,needle', [
    ({'TIK_SECRET_KEY': 'short'}, 'TIK_SECRET_KEY'),
    ({'TIK_ALLOW_SQLITE': '0'}, 'SQLite'),
    ({'TIK_PUBLIC_URL': 'http://tik.example.invalid'}, 'TIK_PUBLIC_URL'),
    ({'TIK_PORTAL_ENABLED': '1'}, 'TIK_SMTP_HOST'),
    ({'TIK_EXTERNAL_CHANNELS': 'fax'}, 'TIK_EXTERNAL_CHANNELS'),
])
def test_staging_rejects_unsafe_settings(monkeypatch, tmp_path, override, needle):
    _env(monkeypatch, tmp_path, STAGING | {'DATABASE_URL': 'sqlite'} | override)
    with pytest.raises(RuntimeError) as failure:
        Settings().prepare()
    assert needle in str(failure.value)


def test_staging_defaults(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, STAGING | {'DATABASE_URL': 'sqlite', 'TIK_EXTERNAL_CHANNELS': 'paper, Email'})
    cfg = Settings().prepare()
    assert cfg.seed is False and cfg.portal_enabled is False and cfg.analysis_isolation == 'process'
    assert cfg.webhook_secret == '' and cfg.secure_cookies
    assert cfg.external_channels == {'paper', 'email'}
    assert not (tmp_path / 'session-key').exists()


def test_staging_portal_follows_smtp(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, STAGING | {'DATABASE_URL': 'sqlite', 'TIK_SMTP_HOST': 'smtp.example.invalid',
                                           'TIK_SMTP_FROM': 'office@example.invalid'})
    assert Settings().prepare().portal_enabled is True


def test_local_rehearsal_url_is_allowed(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, STAGING | {'DATABASE_URL': 'sqlite', 'TIK_PUBLIC_URL': 'http://localhost:8102'})
    assert Settings().prepare().public_url == 'http://localhost:8102'


def test_production_is_refused_with_the_gate_named(tmp_path):
    with pytest.raises(RuntimeError) as failure:
        Settings(data_dir=tmp_path, environment='production').prepare()
    assert 'client acceptance' in str(failure.value)


def test_secrets_are_not_in_repr(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, STAGING | {'DATABASE_URL': 'sqlite'})
    assert 's' * 40 not in repr(Settings().prepare())
