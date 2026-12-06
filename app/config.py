"""All runtime settings, declared once (docs/plan/V0_2_SPEC.md §2).

Every field is read from the environment when `Settings()` is built. Tests pass keyword
arguments instead. Environment-dependent defaults (seed, portal, isolation) stay `None`
until `prepare()` resolves them, so an explicit value always wins.
"""
from dataclasses import dataclass, field
from pathlib import Path
import os
import secrets

ROOT = Path(__file__).resolve().parent.parent
APP_VERSION = '0.2.0'
ENVIRONMENTS = ('test', 'staging', 'production')
CHANNELS = ('portal', 'paper', 'email', 'whatsapp')
MIB = 1024 * 1024
DEFAULT_MEDIA_HOSTS = 'lookaside.fbsbx.com'


def _env(name, default=''):
    """An empty or blank value counts as unset, so `NAME=` in an env file means the default."""
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value


def _env_int(name, default):
    raw = os.getenv(name, '').strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise RuntimeError(f'{name} must be a whole number')


def _env_flag(name):
    """`None` when unset, otherwise True for 1/yes/true/on."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    return raw.strip().lower() in ('1', 'yes', 'true', 'on')


def _env_set(name, default=''):
    raw = _env(name, default)
    return frozenset(x.strip().lower() for x in raw.split(',') if x.strip())


def _env_list(name, default=''):
    raw = _env(name, default)
    return tuple(x.strip().lower() for x in raw.split(',') if x.strip())


def debug_tracebacks() -> bool:
    """Tracebacks at DEBUG only in the test environment: outside it, a database error's own text
    (PostgreSQL quotes the failing row) must never reach a log (fix round 5)."""
    return _env('TIK_ENV', 'test').strip().lower() == 'test'


@dataclass
class Settings:
    environment: str = field(default_factory=lambda: _env('TIK_ENV', 'test').strip().lower() or 'test')
    data_dir: Path = field(default_factory=lambda: Path(_env('TIK_DATA_DIR', str(ROOT / '.data'))))
    database_url: str = field(default_factory=lambda: _env('DATABASE_URL'))
    allow_sqlite: bool = field(default_factory=lambda: bool(_env_flag('TIK_ALLOW_SQLITE')))
    secret: str = field(default_factory=lambda: _env('TIK_SECRET_KEY'), repr=False)
    public_url: str = field(default_factory=lambda: _env('TIK_PUBLIC_URL').rstrip('/'))
    workers: int = field(default_factory=lambda: _env_int('TIK_WORKERS', 1))
    seed: bool | None = field(default_factory=lambda: _env_flag('TIK_SEED'))
    session_seconds: int = field(default_factory=lambda: _env_int('TIK_SESSION_SECONDS', 3600))
    max_bytes: int = field(default_factory=lambda: _env_int('TIK_MAX_UPLOAD_MB', 20) * MIB)
    max_pages: int = 50
    # /api/ready fails when the data directory has less free space than this (V17).
    min_free_mb: int = field(default_factory=lambda: _env_int('TIK_MIN_FREE_MB', 1024))
    portal_enabled: bool | None = field(default_factory=lambda: _env_flag('TIK_PORTAL_ENABLED'))
    require_mfa: bool = field(default_factory=lambda: bool(_env_flag('TIK_REQUIRE_MFA')))
    bootstrap_admin_username: str = field(default_factory=lambda: _env('TIK_BOOTSTRAP_ADMIN_USERNAME'))
    bootstrap_admin_password: str = field(default_factory=lambda: _env('TIK_BOOTSTRAP_ADMIN_PASSWORD'), repr=False)

    # Local analysis and the external extractor gate (§5, §6.2).
    analysis_isolation: str | None = field(default_factory=lambda: _env('TIK_ANALYSIS_ISOLATION').lower() or None)
    ocr: str = field(default_factory=lambda: _env('TIK_OCR', 'auto').lower())
    ocr_langs: str = field(default_factory=lambda: _env('TIK_OCR_LANGS', 'heb+eng'))
    external_extractor: str = field(default_factory=lambda: _env('TIK_EXTERNAL_EXTRACTOR', 'none').lower() or 'none')
    anthropic_api_key: str = field(default_factory=lambda: _env('ANTHROPIC_API_KEY'), repr=False)
    claude_model: str = field(default_factory=lambda: _env('TIK_CLAUDE_MODEL'))
    provider_privacy_approved: str = field(default_factory=lambda: _env('TIK_PROVIDER_PRIVACY_APPROVED').lower())
    external_channels: frozenset = field(default_factory=lambda: _env_set('TIK_EXTERNAL_CHANNELS'))
    # A document the local reader could not classify stays local unless this is `yes` (§6.2 rule 5).
    external_allow_unclassified: bool = field(
        default_factory=lambda: _env('TIK_EXTERNAL_ALLOW_UNCLASSIFIED', 'no').strip().lower() == 'yes')
    whatsapp_restricted_kinds: frozenset = field(
        default_factory=lambda: _env_set('TIK_WHATSAPP_RESTRICTED_KINDS', '106,867,id'))
    # `fallback`: the external reader is asked only when the local reading is not enough;
    # `verify`: every document the gate allows is sent, as a second opinion for the judge.
    # Default `verify` (verification 6, W1): `fallback` must be earned from the run records first.
    external_mode: str = field(default_factory=lambda: _env('TIK_EXTERNAL_MODE', 'verify').strip().lower() or 'verify')
    # `yes`: a failed deterministic check of the judge holds a filing the local rule would make.
    judge_enforce: bool = field(default_factory=lambda: _env('TIK_JUDGE_ENFORCE', 'no').strip().lower() == 'yes')
    # How long one request to the external reader may take, and the most PDF pages it is sent.
    claude_timeout_seconds: int = field(default_factory=lambda: _env_int('TIK_CLAUDE_TIMEOUT_SECONDS', 120))
    claude_max_pages: int = field(default_factory=lambda: _env_int('TIK_CLAUDE_MAX_PAGES', 20))

    # Email over IMAP (§8.1).
    imap_host: str = field(default_factory=lambda: _env('TIK_IMAP_HOST'))
    imap_port: int = field(default_factory=lambda: _env_int('TIK_IMAP_PORT', 993))
    imap_user: str = field(default_factory=lambda: _env('TIK_IMAP_USER'))
    imap_password: str = field(default_factory=lambda: _env('TIK_IMAP_PASSWORD'), repr=False)
    imap_folder: str = field(default_factory=lambda: _env('TIK_IMAP_FOLDER', 'INBOX'))
    imap_poll_seconds: int = field(default_factory=lambda: _env_int('TIK_IMAP_POLL_SECONDS', 60))
    imap_mark_seen: bool = field(default_factory=lambda: _env_flag('TIK_IMAP_MARK_SEEN') is not False)
    email_max_bytes: int = field(default_factory=lambda: _env_int('TIK_EMAIL_MAX_MB', 25) * MIB)

    # WhatsApp Business Cloud API (§8.2).
    webhook_secret: str = field(default_factory=lambda: _env('WHATSAPP_APP_SECRET'), repr=False)
    whatsapp_verify_token: str = field(default_factory=lambda: _env('WHATSAPP_VERIFY_TOKEN'), repr=False)
    whatsapp_access_token: str = field(default_factory=lambda: _env('WHATSAPP_ACCESS_TOKEN'), repr=False)
    whatsapp_phone_number_id: str = field(default_factory=lambda: _env('WHATSAPP_PHONE_NUMBER_ID'))
    whatsapp_graph_version: str = field(default_factory=lambda: _env('WHATSAPP_GRAPH_VERSION'))
    whatsapp_graph_base: str = field(
        default_factory=lambda: _env('WHATSAPP_GRAPH_BASE', 'https://graph.facebook.com').rstrip('/'))
    # Meta serves Cloud API media from lookaside.fbsbx.com (docs/WHATSAPP_INTAKE.md).
    whatsapp_media_hosts: tuple = field(
        default_factory=lambda: _env_list('WHATSAPP_MEDIA_HOSTS', DEFAULT_MEDIA_HOSTS))

    # Portal OTP by email (§9).
    smtp_host: str = field(default_factory=lambda: _env('TIK_SMTP_HOST'))
    smtp_port: int = field(default_factory=lambda: _env_int('TIK_SMTP_PORT', 587))
    smtp_user: str = field(default_factory=lambda: _env('TIK_SMTP_USER'))
    smtp_password: str = field(default_factory=lambda: _env('TIK_SMTP_PASSWORD'), repr=False)
    smtp_from: str = field(default_factory=lambda: _env('TIK_SMTP_FROM'))

    # Optional malware scanner (§10).
    clamav_host: str = field(default_factory=lambda: _env('TIK_CLAMAV_HOST'))
    clamav_port: int = field(default_factory=lambda: _env_int('TIK_CLAMAV_PORT', 3310))

    @property
    def is_test(self) -> bool:
        return self.environment == 'test'

    @property
    def secure_cookies(self) -> bool:
        return not self.is_test

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    def prepare(self):
        """Validate, resolve environment-dependent defaults and create the data directory."""
        self.environment = (self.environment or 'test').strip().lower()
        if self.environment == 'production':
            # This release cannot be switched into production with an environment flag.
            raise RuntimeError('Production is gated: it is unlocked only after client acceptance '
                               '(docs/AGENT_HANDOFF.md §8). Use TIK_ENV=test or TIK_ENV=staging.')
        if self.environment not in ENVIRONMENTS:
            raise RuntimeError(f'TIK_ENV must be one of test, staging (got {self.environment!r})')
        self.data_dir = Path(self.data_dir)
        self.workers = int(self.workers)
        if self.environment == 'staging':
            self._check_staging()
        elif self.public_url.startswith('https://'):
            # A public https address means a real deployment: never run the test back doors there.
            raise RuntimeError('TIK_PUBLIC_URL is a public https address but TIK_ENV is test; '
                               'set TIK_ENV=staging for a deployment')
        self._check_choices()
        self._resolve_defaults()
        self._make_dirs()
        if self.is_test:
            self._prepare_test_secrets()
        return self

    def _check_staging(self):
        missing = []
        if not self.secret:
            missing.append('TIK_SECRET_KEY')
        if not self.database_url:
            missing.append('DATABASE_URL')
        if not self.public_url:
            missing.append('TIK_PUBLIC_URL')
        if missing:
            raise RuntimeError('Staging requires these settings: ' + ', '.join(missing))
        if len(self.secret) < 32:
            raise RuntimeError('TIK_SECRET_KEY must be at least 32 characters in staging')
        if self.database_url.startswith('sqlite') and not self.allow_sqlite:
            raise RuntimeError('DATABASE_URL points to SQLite; staging needs PostgreSQL '
                               '(set TIK_ALLOW_SQLITE=1 only for a local rehearsal)')
        local = self.public_url.startswith(('http://localhost', 'http://127.0.0.1'))
        if not self.public_url.startswith('https://') and not local:
            raise RuntimeError('TIK_PUBLIC_URL must start with https:// (or http://localhost for a rehearsal)')
        if self.portal_enabled and not self.smtp_configured:
            raise RuntimeError('TIK_PORTAL_ENABLED=1 needs an OTP delivery channel: set TIK_SMTP_HOST and TIK_SMTP_FROM')

    def _check_choices(self):
        raw_unclassified = _env('TIK_EXTERNAL_ALLOW_UNCLASSIFIED', 'no').strip().lower()
        if raw_unclassified not in ('yes', 'no'):
            raise RuntimeError('TIK_EXTERNAL_ALLOW_UNCLASSIFIED must be yes or no')
        if self.external_extractor not in ('none', 'claude'):
            raise RuntimeError('TIK_EXTERNAL_EXTRACTOR must be none or claude')
        if _env('TIK_JUDGE_ENFORCE', 'no').strip().lower() not in ('yes', 'no'):
            raise RuntimeError('TIK_JUDGE_ENFORCE must be yes or no')
        if self.external_mode not in ('fallback', 'verify'):
            raise RuntimeError('TIK_EXTERNAL_MODE must be fallback or verify')
        if self.ocr not in ('auto', 'off'):
            raise RuntimeError('TIK_OCR must be auto or off')
        if self.analysis_isolation not in (None, 'inline', 'process'):
            raise RuntimeError('TIK_ANALYSIS_ISOLATION must be inline or process')
        unknown = set(self.external_channels) - set(CHANNELS)
        if unknown:
            raise RuntimeError('TIK_EXTERNAL_CHANNELS accepts only portal, paper, email, whatsapp')
        if not 10 <= int(self.claude_timeout_seconds) <= 600:
            raise RuntimeError('TIK_CLAUDE_TIMEOUT_SECONDS must be between 10 and 600')
        if not 1 <= int(self.claude_max_pages) <= 100:
            # 100 pages is the documented per-request limit below a 1M-token context window.
            raise RuntimeError('TIK_CLAUDE_MAX_PAGES must be between 1 and 100')
        if self.workers < 0:
            raise RuntimeError('TIK_WORKERS must be 0 or more')

    def _resolve_defaults(self):
        self.external_channels = frozenset(self.external_channels)
        self.whatsapp_restricted_kinds = frozenset(self.whatsapp_restricted_kinds)
        if self.seed is None:
            self.seed = self.is_test
        if self.portal_enabled is None:
            self.portal_enabled = self.is_test or self.smtp_configured
        if self.analysis_isolation is None:
            self.analysis_isolation = 'inline' if self.is_test else 'process'

    def _make_dirs(self):
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.data_dir / 'objects').mkdir(exist_ok=True, mode=0o700)
        if not self.database_url:
            self.database_url = 'sqlite:///' + str((self.data_dir / 'test.sqlite').resolve())

    def _prepare_test_secrets(self):
        """Test environment: a local session key file, and the webhook falls back to it (as in v0.1.0)."""
        if not self.secret:
            key_file = self.data_dir / 'session-key'
            if not key_file.exists():
                fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'w') as f:
                    f.write(secrets.token_hex(32))
            self.secret = key_file.read_text()
        if not self.webhook_secret:
            self.webhook_secret = self.secret
