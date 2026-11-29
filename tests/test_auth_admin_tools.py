"""manage.py commands, the bootstrap admin, portal code email delivery and what staging exposes."""
import io
import logging
import re

import pytest
from sqlalchemy import select

from app import manage, otp_delivery, security
from app.config import Settings
from app.db import Contact, StaffUser, database
from app.main import create_app

from test_auth_support import OTHER_PASSWORD, PASSWORD, detail_code, login, make_client, staging_settings


# ---- command line

@pytest.fixture
def cli_settings(tmp_path):
    return Settings(data_dir=tmp_path, workers=0, seed=False)


def users_in(settings):
    _, factory = database(settings)
    with factory() as db:
        return {u.username: u for u in db.scalars(select(StaffUser)).all()}


def feed_stdin(monkeypatch, text):
    monkeypatch.setattr('sys.stdin', io.StringIO(text))


def test_create_admin_reads_the_password_from_stdin(cli_settings, monkeypatch, capsys):
    feed_stdin(monkeypatch, PASSWORD + '\n')
    assert manage.main(['create-admin', '--username', 'Office.Admin', '--display-name', 'מנהלת'], cli_settings) == 0
    user = users_in(cli_settings)['office.admin']
    assert user.role == 'admin' and user.display_name == 'מנהלת' and user.must_change_password is False
    assert security.verify_password(PASSWORD, user.password_hash)
    output = capsys.readouterr()
    assert PASSWORD not in output.out + output.err
    feed_stdin(monkeypatch, PASSWORD + '\n')
    assert manage.main(['create-admin', '--username', 'office.admin'], cli_settings) == 1


def test_create_admin_prompts_without_echo_on_a_terminal(cli_settings, monkeypatch):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    answers = iter([PASSWORD, PASSWORD])
    prompts = []

    def fake_getpass(prompt):
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr('sys.stdin', Terminal())
    monkeypatch.setattr(manage.getpass, 'getpass', fake_getpass)
    assert manage.main(['create-admin', '--username', 'office.admin'], cli_settings) == 0
    assert len(prompts) == 2
    answers = iter([PASSWORD, OTHER_PASSWORD])
    assert manage.main(['create-admin', '--username', 'office.two'], cli_settings) == 2
    assert 'office.two' not in users_in(cli_settings)


def test_create_admin_refuses_weak_passwords_and_bad_names(cli_settings, monkeypatch):
    feed_stdin(monkeypatch, 'password1234\n')
    assert manage.main(['create-admin', '--username', 'office.admin'], cli_settings) == 2
    feed_stdin(monkeypatch, PASSWORD + '\n')
    assert manage.main(['create-admin', '--username', 'no spaces'], cli_settings) == 2
    assert users_in(cli_settings) == {}


def test_password_is_never_a_command_line_argument(cli_settings):
    with pytest.raises(SystemExit):
        manage.main(['create-admin', '--username', 'office.admin', '--password', PASSWORD], cli_settings)


def test_reset_password_and_list_users(cli_settings, monkeypatch, capsys):
    feed_stdin(monkeypatch, PASSWORD + '\n')
    manage.main(['create-admin', '--username', 'office.admin'], cli_settings)
    _, factory = database(cli_settings, migrate=False)
    with factory() as db:
        user = security.find_user(db, 'office.admin')
        user.totp_enabled = True
        user.totp_secret = 'f1:placeholder'
        user_id = user.id
        db.commit()
        security.issue_session(db, cli_settings, 'staff', user_id)
    feed_stdin(monkeypatch, OTHER_PASSWORD + '\n')
    assert manage.main(['reset-password', '--username', 'office.admin', '--reset-mfa'], cli_settings) == 0
    user = users_in(cli_settings)['office.admin']
    assert security.verify_password(OTHER_PASSWORD, user.password_hash)
    assert user.must_change_password is True and user.totp_enabled is False and user.totp_secret is None
    with factory() as db:
        from app.db import AuthSession
        assert db.scalars(select(AuthSession).where(AuthSession.actor_id == user_id)).all() == []
    assert manage.main(['reset-password', '--username', 'nobody.here'], cli_settings) == 1
    capsys.readouterr()
    assert manage.main(['list-users'], cli_settings) == 0
    out = capsys.readouterr().out
    assert 'office.admin' in out and 'admin' in out and 'scrypt' not in out


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit):
        manage.main(['--help'])
    out = capsys.readouterr().out
    for name in ['migrate', 'seed-demo', 'create-admin', 'reset-password', 'list-users']:
        assert name in out


# ---- bootstrap admin

BOOTSTRAP = dict(bootstrap_admin_username='first.admin', bootstrap_admin_password='temporary-start-phrase-1')


def test_bootstrap_admin_at_first_login(tmp_path):
    app = create_app(staging_settings(tmp_path, **BOOTSTRAP))
    with make_client(app):
        client = make_client(app)
        r = login(client, 'first.admin', 'temporary-start-phrase-1')
        assert r.status_code == 200 and r.json()['is_admin'] is True and r.json()['must_change_password'] is True
        assert detail_code(client.get('/api/cases')) == 'password_change_required'


def test_bootstrap_runs_with_migrate_and_only_once(tmp_path, capsys):
    settings = staging_settings(tmp_path, **BOOTSTRAP)
    assert manage.main(['migrate'], settings) == 0
    assert 'first.admin' in capsys.readouterr().out
    assert list(users_in(settings)) == ['first.admin']
    again = staging_settings(tmp_path, bootstrap_admin_username='second.admin',
                             bootstrap_admin_password='another-start-phrase-2')
    assert manage.main(['migrate'], again) == 0
    assert list(users_in(settings)) == ['first.admin']


def test_bootstrap_needs_both_settings_and_a_good_password(tmp_path, caplog):
    only_name = staging_settings(tmp_path, bootstrap_admin_username='first.admin')
    manage.main(['migrate'], only_name)
    assert users_in(only_name) == {}
    weak = staging_settings(tmp_path, bootstrap_admin_username='first.admin', bootstrap_admin_password='short')
    with caplog.at_level(logging.WARNING):
        manage.main(['migrate'], weak)
    assert users_in(weak) == {}
    assert 'Bootstrap admin was not created' in caplog.text and "'short'" not in caplog.text


# ---- portal code delivery

class FakeSMTP:
    def __init__(self, fail=None):
        self.sent = []
        self.logins = []
        self.closed = False
        self.fail = fail

    def login(self, user, password):
        self.logins.append(user)

    def send_message(self, message):
        if self.fail:
            raise self.fail
        self.sent.append(message)

    def quit(self):
        self.closed = True


def smtp_settings(tmp_path, **extra):
    values = dict(smtp_host='smtp.example.invalid', smtp_port=587, smtp_user='mailer', smtp_password='x' * 20,
                  smtp_from='office@example.invalid')
    values.update(extra)
    return staging_settings(tmp_path, **values)


def contact(email='client@example.invalid'):
    return Contact(phone='972500000001', name='איש קשר לדוגמה', email=email)


def test_deliver_code_by_email(tmp_path):
    settings = smtp_settings(tmp_path)
    server = FakeSMTP()
    assert otp_delivery.available(settings)
    assert otp_delivery.deliver_code(settings, contact(), '482913', connect=lambda s, c: server) is True
    message = server.sent[0]
    assert message['To'] == 'client@example.invalid' and message['From'] == 'office@example.invalid'
    assert message['Subject'] == 'קוד כניסה לתיק'
    assert '482913' in message.get_content() and 'הקוד תקף ל-5 דקות' in message.get_content()
    assert server.logins == ['mailer'] and server.closed


def test_deliver_code_needs_smtp_and_an_email(tmp_path):
    server = FakeSMTP()
    connect = lambda s, c: server  # noqa: E731
    assert otp_delivery.deliver_code(staging_settings(tmp_path), contact(), '482913', connect=connect) is False
    assert otp_delivery.deliver_code(smtp_settings(tmp_path), contact(email=None), '482913', connect=connect) is False
    assert server.sent == []


def test_delivery_failure_is_logged_without_the_code(tmp_path, caplog):
    import smtplib
    server = FakeSMTP(fail=smtplib.SMTPRecipientsRefused({}))
    with caplog.at_level(logging.INFO):
        ok = otp_delivery.deliver_code(smtp_settings(tmp_path), contact(), '482913', connect=lambda s, c: server)
    assert ok is False and server.closed
    assert '482913' not in caplog.text and 'client@example.invalid' not in caplog.text


def test_tls_is_used(tmp_path, monkeypatch):
    events = []

    class Plain(FakeSMTP):
        def __init__(self, host, port, timeout):
            super().__init__()
            events.append(('plain', port))

        def starttls(self, context):
            events.append(('starttls', context is not None))

    class Implicit(FakeSMTP):
        def __init__(self, host, port, timeout, context):
            super().__init__()
            events.append(('ssl', port, context is not None))

    monkeypatch.setattr(otp_delivery.smtplib, 'SMTP', Plain)
    monkeypatch.setattr(otp_delivery.smtplib, 'SMTP_SSL', Implicit)
    assert otp_delivery.deliver_code(smtp_settings(tmp_path), contact(), '482913')
    assert otp_delivery.deliver_code(smtp_settings(tmp_path, smtp_port=465), contact(), '482913')
    assert events == [('plain', 587), ('starttls', True), ('ssl', 465, True)]


def test_staging_portal_never_returns_the_code(tmp_path, monkeypatch, caplog):
    server = FakeSMTP()
    monkeypatch.setattr(otp_delivery, '_connect', lambda settings, context: server)
    app = create_app(smtp_settings(tmp_path))
    with make_client(app) as client:
        with app.state.factory() as db:
            db.add(contact())
            db.commit()
        assert app.state.settings.portal_enabled is True
        with caplog.at_level(logging.DEBUG):
            r = client.post('/api/auth/request-code', json={'phone': '0500000001'})
        assert r.status_code == 200
        assert 'test_outbox_code' not in r.json() and 'test_only' not in r.json()
        code = re.search(r'\b(\d{6})\b', server.sent[0].get_content()).group(1)
        assert code not in r.text and code not in caplog.text
        verified = client.post('/api/auth/verify', json={'challenge_id': r.json()['challenge_id'], 'code': code})
        assert verified.status_code == 200 and verified.json() == {'role': 'client', 'csrf': verified.json()['csrf']}


def test_staging_exposes_no_test_login(tmp_path):
    app = create_app(staging_settings(tmp_path))
    with make_client(app) as client:
        assert client.post('/api/test/staff-login').status_code == 404
        assert client.post('/api/test/staff-login', params={'employee': 1}).status_code == 404
        assert client.get('/api/config').json()['test_login'] is False
        assert client.post('/api/auth/request-code', json={'phone': '0500000001'}).status_code == 404


def test_test_environment_outbox_is_unchanged(tmp_path):
    from fastapi.testclient import TestClient
    app = create_app(Settings(data_dir=tmp_path, workers=0))
    with TestClient(app) as client:
        r = client.post('/api/auth/request-code', json={'phone': '0500000001'}).json()
        assert re.fullmatch(r'\d{6}', r['test_outbox_code']) and r['test_only'] is True


def test_baseline_tests_are_untouched():
    """The 49 v0.1.0 tests must stay as they were (spec §1)."""
    import shutil
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    if not shutil.which('git') or not (root / '.git').exists():
        pytest.skip('needs a git checkout')
    known = subprocess.run(['git', 'cat-file', '-e', '3fb82a2^{commit}'], cwd=root, capture_output=True)
    if known.returncode:
        pytest.skip('baseline commit not present in this clone')
    diff = subprocess.run(['git', 'diff', '--quiet', '3fb82a2', '--', 'tests/test_system.py', 'tests/test_backup.py'],
                          cwd=root, capture_output=True)
    assert diff.returncode == 0
