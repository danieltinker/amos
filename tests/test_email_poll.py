"""IMAP polling (spec §8.1) against a fake `imaplib.IMAP4_SSL`; no network is used."""
from email import policy
from email.message import EmailMessage
import imaplib
import logging
import re
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import worker
from app.config import ROOT, Settings
from app.connectors import email as mail
from app.db import ConnectorState, Document, Intake
from app.main import create_app

PASSWORD = 'sEcReT-app-password-123'
FIXTURES = ROOT / 'fixtures'
PDFS = ['106.pdf', 'provident.pdf', 'receipt.pdf', 'tax-invoice.pdf', '106-employer-b.pdf', 'partial.pdf',
        '106-old-year.pdf', '106-other-person.pdf', '106-corrected.pdf']


def message(pdf='106.pdf', sender='someone@example.invalid', message_id=None):
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = sender
    msg['Subject'] = f'documents {pdf}'
    msg['Message-ID'] = f'<{message_id or uuid.uuid4().hex}@example.invalid>'
    msg.set_content('attached')
    if pdf:
        msg.add_attachment((FIXTURES / pdf).read_bytes(), maintype='application', subtype='pdf', filename=pdf)
    return msg.as_bytes()


class Mailbox:
    """The server side: messages by UID, flags, and a log of every command."""

    def __init__(self, uidvalidity=7):
        self.uidvalidity = uidvalidity
        self.messages = {}
        self.flags = {}
        self.next_uid = 1
        self.commands = []
        self.connections = 0
        self.password = PASSWORD
        self.fail_connect = None
        self.fail_fetch_uid = None
        self.folders = {'INBOX'}

    def add(self, raw):
        uid = self.next_uid
        self.next_uid += 1
        self.messages[uid] = raw
        self.flags[uid] = set()
        return uid

    def renumber(self, uidvalidity):
        """What a server does when it rebuilds a folder: new UIDVALIDITY, new UIDs."""
        old = [self.messages[uid] for uid in sorted(self.messages)]
        self.uidvalidity = uidvalidity
        self.messages = {}
        self.flags = {}
        self.next_uid = 1
        for raw in old:
            self.add(raw)


class FakeIMAP:
    """Just enough of `imaplib.IMAP4_SSL` for the connector."""
    box: Mailbox = None

    def __init__(self, host, port=993, *, ssl_context=None, timeout=None):
        box = self.box
        box.connections += 1
        box.commands.append(('connect', host, port, timeout, ssl_context is not None))
        if box.fail_connect:
            raise box.fail_connect
        self.selected = None
        self.readonly = None

    def login(self, user, password):
        self.box.commands.append(('login', user))
        if password != self.box.password:
            raise imaplib.IMAP4.error(f'[AUTHENTICATIONFAILED] Invalid credentials for {user} / {password}')
        return 'OK', [b'Logged in']

    def select(self, mailbox='INBOX', readonly=False):
        self.box.commands.append(('select', mailbox, readonly))
        name = mailbox.strip('"')
        if name not in self.box.folders:
            return 'NO', [b'no such folder']
        self.selected = name
        self.readonly = readonly
        return 'OK', [str(len(self.box.messages)).encode()]

    def response(self, code):
        assert code == 'UIDVALIDITY'
        return code, [str(self.box.uidvalidity).encode()]

    def uid(self, command, *args):
        self.box.commands.append(('uid', command) + args)
        handler = getattr(self, '_' + command.lower())
        return handler(*args)

    def _search(self, charset, criteria):
        start = int(re.match(r'UID (\d+):\*', criteria).group(1))
        uids = sorted(self.box.messages)
        found = [uid for uid in uids if uid >= start]
        if not found and uids:
            found = [uids[-1]]   # as real servers do for `n:*`
        return 'OK', [' '.join(map(str, found)).encode()]

    def _fetch(self, uid, what):
        uid = int(uid)
        raw = self.box.messages[uid]
        if what == '(RFC822.SIZE)':
            return 'OK', [f'1 (UID {uid} RFC822.SIZE {len(raw)})'.encode()]
        if self.box.fail_fetch_uid == uid:
            raise imaplib.IMAP4.abort('socket error: EOF')
        if what == '(BODY.PEEK[])':
            return 'OK', [(f'1 (UID {uid} BODY[] {{{len(raw)}}}'.encode(), raw), b')']
        if what.startswith('(BODY.PEEK[HEADER.FIELDS'):
            header = raw.split(b'\r\n\r\n', 1)[0] + b'\r\n\r\n'
            return 'OK', [(f'1 (UID {uid} BODY[HEADER.FIELDS] {{{len(header)}}}'.encode(), header), b')']
        raise AssertionError(what)

    def _store(self, uid, op, flags):
        assert not self.readonly, 'STORE on a read-only selection'
        assert op == '+FLAGS' and flags == '(\\Seen)', (op, flags)
        self.box.flags[int(uid)].add('\\Seen')
        return 'OK', []

    def logout(self):
        self.box.commands.append(('logout',))
        return 'BYE', []


@pytest.fixture
def box(monkeypatch):
    mailbox = Mailbox()
    fake = type('BoundFakeIMAP', (FakeIMAP,), {'box': mailbox})
    monkeypatch.setattr(imaplib, 'IMAP4_SSL', fake)
    return mailbox


@pytest.fixture
def env(tmp_path, box):
    settings = Settings(data_dir=tmp_path, workers=False, imap_host='imap.example.invalid',
                        imap_user='intake@example.invalid', imap_password=PASSWORD, imap_poll_seconds=60)
    app = create_app(settings)
    with TestClient(app) as client:
        client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login', params={'employee': 1}).json()['csrf']
        yield app, client


def poll(app):
    return mail.poll(app.state.factory, app.state.settings)


def state(app):
    with app.state.factory() as db:
        row = db.get(ConnectorState, mail.state_key(app.state.settings))
        return dict(row.value) if row else {}


def documents(app):
    with app.state.factory() as db:
        return db.scalar(select(func.count()).select_from(Document))


def intake_rows(app):
    with app.state.factory() as db:
        return [(row.key, row.status, row.error) for row in db.scalars(select(Intake))]


def allow_retry(app):
    """Skip the back-off wait, as if enough time had passed."""
    with app.state.factory() as db:
        row = db.get(ConnectorState, mail.state_key(app.state.settings))
        row.value = dict(row.value) | {'next_attempt_at': 0}
        db.commit()


def commands(box, name):
    return [c for c in box.commands if c[0] == name or (c[0] == 'uid' and c[1] == name)]


# ---------------------------------------------------------------- the normal path

def test_not_configured_does_nothing(tmp_path, box):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app):
        assert poll(app) is False
    assert box.connections == 0


def test_poll_stores_new_mail_and_marks_it_seen(env, box):
    app, client = env
    first = box.add(message('106.pdf'))
    second = box.add(message('provident.pdf'))
    assert poll(app) is True
    assert documents(app) == 2
    value = state(app)
    assert value['uidvalidity'] == 7 and value['last_uid'] == second
    assert value['last_error'] is None and value['last_success_at']
    assert box.flags[first] == {'\\Seen'} and box.flags[second] == {'\\Seen'}
    connect = commands(box, 'connect')[0]
    assert connect[1:4] == ('imap.example.invalid', 993, mail.CONNECT_TIMEOUT) and connect[4] is True
    assert ('select', '"INBOX"', False) in box.commands
    with app.state.factory() as db:
        d = db.scalars(select(Document)).first()
        assert (d.channel, d.source, d.entry) == ('email', 'email', 'connector')
    assert poll(app) is False   # nothing new
    assert documents(app) == 2


def test_only_peek_and_size_are_fetched_and_nothing_is_deleted_or_moved(env, box):
    app, _ = env
    box.add(message())
    poll(app)
    fetched = [c[3] for c in commands(box, 'FETCH')]
    assert fetched == ['(RFC822.SIZE)', '(BODY.PEEK[])']
    used = {c[1] for c in box.commands if c[0] == 'uid'}
    assert used <= {'SEARCH', 'FETCH', 'STORE'}
    assert not any(c[0] in ('expunge', 'copy', 'move', 'delete') for c in box.commands)
    assert all('\\Deleted' not in str(c) for c in box.commands)


def test_mark_seen_off_selects_read_only_and_never_stores_flags(env, box):
    app, _ = env
    app.state.settings.imap_mark_seen = False
    uid = box.add(message())
    assert poll(app) is True
    assert ('select', '"INBOX"', True) in box.commands
    assert commands(box, 'STORE') == [] and box.flags[uid] == set()


def test_at_most_twenty_messages_per_poll_in_uid_order(env, box):
    app, _ = env
    for _ in range(25):
        box.add(message(pdf=None))   # text only: quick, still one intake row each
    poll(app)
    assert state(app)['last_uid'] == 20
    poll(app)
    assert state(app)['last_uid'] == 25
    keys = [key for key, status, _ in intake_rows(app) if status == 'non_document']
    assert len(keys) == 25


def test_a_message_already_taken_in_by_hand_is_not_stored_twice(env, box):
    app, client = env
    raw = message('106.pdf')
    r = client.post('/api/intake/email-file', data={'upload_id': 'u1'}, files={'file': ('m.eml', raw, 'message/rfc822')})
    assert r.status_code == 200
    box.add(raw)
    assert poll(app) is False   # the attachment is a duplicate document
    assert documents(app) == 1


def test_hebrew_folder_names_are_encoded(env, box):
    app, _ = env
    app.state.settings.imap_folder = 'מסמכים'
    box.folders.add('&Bd4F4QXeBdsF2QXd-')
    box.add(message())
    assert poll(app) is True
    assert ('select', '"&Bd4F4QXeBdsF2QXd-"', False) in box.commands


def test_folder_encoding():
    assert mail._encode_folder('INBOX') == '"INBOX"'
    assert mail._encode_folder('Tax & Docs') == '"Tax &- Docs"'
    assert mail._encode_folder('a"b') == '"a\\"b"'
    # Modified UTF-7 always closes a run with '-'; Python's UTF-7 codec may leave it out.
    assert mail._encode_folder('תיקים 2025') == '"&BeoF2QXnBdkF3Q- 2025"'
    for name in ('מסמכים', 'Entwürfe'):
        utf7 = name.encode('utf-7').decode('ascii').replace('+', '&')
        assert mail._encode_folder(name) == f'"{utf7}"'


# ---------------------------------------------------------------- UIDVALIDITY and interruptions

def test_uidvalidity_change_restarts_without_duplicates(env, box):
    app, _ = env
    box.add(message('106.pdf'))
    box.add(message('provident.pdf'))
    poll(app)
    box.renumber(99)
    box.add(message('receipt.pdf'))
    assert poll(app) is True
    value = state(app)
    assert value['uidvalidity'] == 99 and value['last_uid'] == 3
    assert documents(app) == 3
    messages = [k for k, s, _ in intake_rows(app) if '#' not in k]
    assert len(messages) == 3


def test_connection_lost_mid_poll_resumes_at_the_right_message(env, box):
    app, _ = env
    box.add(message('106.pdf'))
    second = box.add(message('provident.pdf'))
    box.add(message('receipt.pdf'))
    box.fail_fetch_uid = second
    assert poll(app) is False
    value = state(app)
    assert value['last_uid'] == 1 and value['last_error']
    assert box.flags[second] == set()
    box.fail_fetch_uid = None
    allow_retry(app)
    assert poll(app) is True
    assert state(app)['last_uid'] == 3
    assert documents(app) == 3


def test_crash_after_storing_but_before_saving_progress(env, box, monkeypatch):
    """The message is stored, then the process dies: the next poll must not store it again."""
    app, _ = env
    uid = box.add(message('106.pdf'))
    real_mark = mail._mark_seen

    class Crash(BaseException):
        pass

    def dies(conn, uid):
        raise Crash()

    monkeypatch.setattr(mail, '_mark_seen', dies)
    with pytest.raises(Crash):
        poll(app)
    assert documents(app) == 1
    assert state(app).get('last_uid', 0) == 0
    monkeypatch.setattr(mail, '_mark_seen', real_mark)
    poll(app)
    assert documents(app) == 1
    assert state(app)['last_uid'] == uid and box.flags[uid] == {'\\Seen'}


def test_seen_is_set_only_after_durable_storage(env, box, monkeypatch):
    app, _ = env
    uid = box.add(message('106.pdf'))
    order = []
    real_ingest = mail.ingest_email
    real_mark = mail._mark_seen

    def recording_ingest(db, settings, raw, **kwargs):
        result = real_ingest(db, settings, raw, **kwargs)
        with app.state.factory() as other:   # a different session sees committed rows only
            order.append(('stored', other.scalar(select(func.count()).select_from(Document))))
        return result

    monkeypatch.setattr(mail, 'ingest_email', recording_ingest)
    monkeypatch.setattr(mail, '_mark_seen', lambda conn, u: order.append(('seen', u)) or real_mark(conn, u))
    poll(app)
    assert order == [('stored', 1), ('seen', uid)]


def test_a_message_that_keeps_failing_becomes_a_problem_and_the_mailbox_moves_on(env, box, monkeypatch):
    app, client = env
    bad = box.add(message('106.pdf', message_id='poison'))
    box.add(message('provident.pdf'))

    def broken(db, settings, raw, **kwargs):
        if b'poison' in raw:
            raise RuntimeError('unexpected')
        return real(db, settings, raw, **kwargs)

    real = mail.ingest_email
    monkeypatch.setattr(mail, 'ingest_email', broken)
    for _ in range(mail.MAX_MESSAGE_ATTEMPTS - 1):
        assert poll(app) is False
        assert state(app)['last_uid'] == 0
        allow_retry(app)
    assert poll(app) is True
    assert state(app)['last_uid'] == 2
    assert box.flags[bad] == set()   # left unread for staff
    problem = [p for p in client.get('/api/inbox').json()['problems'] if p['detail'] == mail.MSG_POISON]
    assert len(problem) == 1 and problem[0]['channel'] == 'email'


# ---------------------------------------------------------------- oversize messages

def test_oversize_message_is_a_visible_problem_and_is_skipped(env, box):
    app, client = env
    app.state.settings.email_max_bytes = 3000
    big = box.add(message('106.pdf', sender='Big Sender <big@example.invalid>'))
    box.add(message(pdf=None))
    poll(app)
    assert state(app)['last_uid'] == 2
    fetched = [c[3] for c in commands(box, 'FETCH') if c[2] == str(big)]
    assert '(BODY.PEEK[])' not in fetched
    assert any(f.startswith('(BODY.PEEK[HEADER.FIELDS') for f in fetched)
    assert box.flags[big] == set()
    problems = client.get('/api/inbox').json()['problems']
    oversize = [p for p in problems if p['status'] == 'failed']
    assert len(oversize) == 1
    assert 'MB' in oversize[0]['detail'] and 'documents 106.pdf' in oversize[0]['detail']
    assert oversize[0]['sender_label'] == 'big@example.invalid'


# ---------------------------------------------------------------- failures, back-off, secrets

def test_login_failure_is_recorded_in_plain_words_without_credentials(env, box, caplog):
    app, client = env
    box.password = 'something-else'
    with caplog.at_level(logging.DEBUG):
        assert poll(app) is False
    value = state(app)
    assert value['last_error'] == 'שרת הדואר דחה את ההתחברות: בדקו את שם המשתמש ואת סיסמת האפליקציה'
    assert value['failures'] == 1
    card = [c for c in client.get('/api/connections').json() if c['id'] == 'email'][0]
    assert card['state'] == 'error' and card['technical']['last_error'] == value['last_error']
    assert card['last_error'] and 'סיסמ' not in card['last_error']
    everything = repr(value) + caplog.text + repr(card) + client.get('/api/connections').text
    assert PASSWORD not in everything
    assert 'AUTHENTICATIONFAILED' not in everything


def test_back_off_grows_and_waits(env, box, monkeypatch):
    app, _ = env
    box.fail_connect = ConnectionRefusedError('refused')
    clock = [1_000_000.0]
    monkeypatch.setattr(mail.time, 'time', lambda: clock[0])
    poll(app)
    assert box.connections == 1
    assert state(app)['next_attempt_at'] == clock[0] + 60
    clock[0] += 30
    assert poll(app) is False and box.connections == 1   # still waiting
    clock[0] += 31
    poll(app)
    assert box.connections == 2
    assert state(app)['next_attempt_at'] == clock[0] + 120
    for _ in range(10):
        clock[0] = state(app)['next_attempt_at'] + 1
        poll(app)
    assert state(app)['next_attempt_at'] - clock[0] == mail.BACKOFF_MAX_SECONDS
    box.fail_connect = None
    clock[0] = state(app)['next_attempt_at'] + 1
    poll(app)
    value = state(app)
    assert value['failures'] == 0 and value['last_error'] is None and value['next_attempt_at'] == 0


@pytest.mark.parametrize('exc, words', [
    (TimeoutError(), 'לא ענה בזמן'),
    (__import__('socket').gaierror(), 'TIK_IMAP_HOST'),
    (__import__('ssl').SSLError(), 'TLS'),
    (ConnectionRefusedError(), 'סירב'),
    (OSError(), 'נותק'),
])
def test_connection_errors_are_explained(env, box, exc, words):
    app, _ = env
    box.fail_connect = exc
    poll(app)
    assert words in state(app)['last_error']


def test_missing_folder_is_explained(env, box):
    app, _ = env
    app.state.settings.imap_folder = 'Nope'
    poll(app)
    assert state(app)['last_error'] == 'התיקייה "Nope" לא נמצאה בתיבת הדואר'


def test_unknown_errors_name_only_the_type(env, box, monkeypatch):
    app, _ = env

    def explode(*args, **kwargs):
        raise ValueError(f'leaked {PASSWORD}')

    monkeypatch.setattr(mail, '_new_uids', explode)
    poll(app)
    assert state(app)['last_error'] == 'שגיאה בקריאת תיבת הדואר (ValueError); ננסה שוב'


def test_settings_repr_and_status_never_show_the_password(env):
    app, client = env
    assert PASSWORD not in repr(app.state.settings)
    with app.state.factory() as db:
        assert PASSWORD not in repr(mail.status(db, app.state.settings))


# ---------------------------------------------------------------- status and counts

def test_status_states(env, box, tmp_path):
    app, _ = env
    with app.state.factory() as db:
        waiting = mail.status(db, app.state.settings)
    assert waiting['state'] == 'connected' and 'ממתין' in waiting['detail']
    box.add(message('106.pdf'))
    poll(app)
    with app.state.factory() as db:
        ok = mail.status(db, app.state.settings)
    assert ok['state'] == 'connected' and ok['last_success_at'] and ok['last_error'] is None
    assert ok['counts'] == {'today': 1, 'week': 1, 'pending': 1, 'failed': 0}


def test_status_counts_problems_and_pending(env, box):
    app, client = env
    box.add(message('106.pdf'))
    box.add(message(pdf=None))
    poll(app)
    card = [c for c in client.get('/api/connections').json() if c['id'] == 'email'][0]
    # Connection cards carry only the four standard keys (today, week, pending, failed); the
    # connector's own numbers win over the generic ones.
    assert card['counts'] == {'today': 1, 'week': 1, 'pending': 1, 'failed': 1}


def test_manual_only_status_still_counts(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        client.headers['X-CSRF-Token'] = client.post('/api/test/staff-login', params={'employee': 1}).json()['csrf']
        client.post('/api/intake/email-file', data={'upload_id': 'u'},
                    files={'file': ('m.eml', message('106.pdf'), 'message/rfc822')})
        card = [c for c in client.get('/api/connections').json() if c['id'] == 'email'][0]
    assert card['state'] == 'manual_only'
    assert card['counts']['today'] == 1 and card['counts']['week'] == 1


# ---------------------------------------------------------------- the worker loop

def test_worker_polls_no_more_often_than_configured(env, box, monkeypatch):
    app, _ = env
    runtime = app.state.runtime
    runtime.next_email_poll = 0
    clock = [5_000_000.0]
    monkeypatch.setattr(worker.time, 'time', lambda: clock[0])
    for _ in range(5):
        worker.run_once(runtime)
    assert box.connections == 1
    clock[0] += 59
    worker.run_once(runtime)
    assert box.connections == 1
    clock[0] += 2
    worker.run_once(runtime)
    assert box.connections == 2


def test_worker_stores_mail_from_the_mailbox(env, box):
    app, _ = env
    app.state.runtime.next_email_poll = 0
    box.add(message('106.pdf'))
    assert worker.run_once(app.state.runtime) is True
    assert documents(app) == 1
