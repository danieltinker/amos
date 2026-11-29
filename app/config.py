from dataclasses import dataclass, field
from pathlib import Path
import os
import secrets

ROOT = Path(__file__).resolve().parent.parent

@dataclass
class Settings:
    environment: str = field(default_factory=lambda: os.getenv('TIK_ENV', 'test'))
    data_dir: Path = field(default_factory=lambda: Path(os.getenv('TIK_DATA_DIR', ROOT / '.data')))
    database_url: str = field(default_factory=lambda: os.getenv('DATABASE_URL', ''))
    workers: bool = True
    seed: bool = True
    max_bytes: int = 20 * 1024 * 1024
    max_pages: int = 50
    session_seconds: int = 3600
    webhook_secret: str = field(default_factory=lambda: os.getenv('WHATSAPP_APP_SECRET', ''))

    def prepare(self):
        # This release cannot be switched into production with an environment flag.
        if self.environment != 'test':
            raise RuntimeError('This release supports isolated testing only. Production integration is gated.')
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.data_dir / 'objects').mkdir(exist_ok=True, mode=0o700)
        if not self.database_url:
            self.database_url = 'sqlite:///' + str((self.data_dir / 'test.sqlite').resolve())
        key_file = self.data_dir / 'session-key'
        if not key_file.exists():
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(secrets.token_hex(32))
        self.secret = key_file.read_text()
        if not self.webhook_secret:
            self.webhook_secret = self.secret
        return self
