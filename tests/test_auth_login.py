"""Staff password sign-in: responses, lockout, per-address throttling, MFA at login, audit, rotation."""
import time

from sqlalchemy import select

from app import security
from app.db import Audit, AuthEvent, AuthSession, StaffUser

from test_auth_support import (PASSWORD, add_user, current_code, detail_code, get_user, login, make_client,
                               staging_app)  # noqa: F401  (fixture)


def test_login_success_shape_and_cookie(staging_app):
    user_id = add_user(staging_app, role='admin', display_name='מנהלת לדוגמה')
    client = make_client(staging_app)
    r = login(client, 'Staff.One ', PASSWORD)
    assert r.status_code == 200
    body = r.json()
    assert body['role'] == 'staff' and body['actor_id'] == user_id
    assert body['display_name'] == 'מנהלת לדוגמה' and body['is_admin'] is True and body['csrf']
    cookie = r.headers['set-cookie'].lower()
    assert 'httponly' in cookie and 'samesite=strict' in cookie and 'secure' in cookie
    me = client.get('/api/me').json()
    assert me['actor_id'] == user_id and me['is_admin'] is True
    assert me['must_change_password'] is False and me['mfa_enabled'] is False
    assert get_user(staging_app, user_id).last_login_at


def test_errors_are_generic(staging_app):
    add_user(staging_app)
    client = make_client(staging_app)
    wrong = login(client, 'staff.one', 'not-the-password-1')
    unknown = login(client, 'nobody.here', 'not-the-password-1')
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert detail_code(wrong) == 'invalid'


def test_inactive_user_gets_the_same_answer(staging_app):
    add_user(staging_app, active=False)
    r = login(make_client(staging_app))
    assert r.status_code == 401 and detail_code(r) == 'invalid'


def test_unknown_user_costs_one_password_hash(staging_app, monkeypatch):
    add_user(staging_app)
    security._dummy()
    calls = []
    real = security.verify_password

    def counting(password, stored):
        calls.append(stored)
        return real(password, stored)

    monkeypatch.setattr(security, 'verify_password', counting)
    login(make_client(staging_app), 'nobody.here', 'not-the-password-1')
    assert calls == [None]
    calls.clear()
    login(make_client(staging_app), 'staff.one', 'not-the-password-1')
    assert len(calls) == 1 and calls[0].startswith('scrypt$')


def test_five_failures_lock_for_fifteen_minutes_then_expire(staging_app):
    # Fix round 2 (V17): the lock is for this account from this address; it expires after 15 minutes.
    user_id = add_user(staging_app)
    client = make_client(staging_app)
    for _ in range(5):
        assert login(client, password='not-the-password-1').status_code == 401
    locked = login(client)
    assert locked.status_code == 423 and detail_code(locked) == 'locked'
    assert get_user(staging_app, user_id).locked_until == 0          # the account itself is not locked
    with staging_app.state.factory() as db:
        events = db.scalars(select(AuthEvent).where(AuthEvent.kind == 'login_failure_pair')).all()
        assert len(events) == 5
        for event in events:
            event.created_at = time.time() - 15 * 60 - 1
        db.commit()
    assert login(client).status_code == 200
    assert get_user(staging_app, user_id).failed_attempts == 0


def test_a_locked_out_address_cannot_lock_the_user_out_elsewhere(staging_app, monkeypatch):
    from app.api import auth as auth_api
    add_user(staging_app)
    address = {'value': '203.0.113.66'}
    monkeypatch.setattr(auth_api, 'client_address', lambda request: address['value'])
    attacker = make_client(staging_app)
    for _ in range(8):
        login(attacker, password='not-the-password-1')
    assert login(attacker).status_code == 423
    address['value'] = '198.51.100.7'
    assert login(make_client(staging_app)).status_code == 200


def test_many_failures_from_many_addresses_lock_the_account(staging_app, monkeypatch):
    from app.api import auth as auth_api
    user_id = add_user(staging_app)
    counter = {'n': 0}

    def rotating(request):
        counter['n'] += 1
        return f'203.0.113.{counter["n"] // 4}'

    monkeypatch.setattr(auth_api, 'client_address', rotating)
    monkeypatch.setattr(security, 'ADDRESS_LIMIT', 10_000)
    for _ in range(security.ACCOUNT_LOCK_THRESHOLD):
        login(make_client(staging_app), password='not-the-password-1')
    assert get_user(staging_app, user_id).locked_until > time.time()
    assert login(make_client(staging_app)).status_code == 423


def test_unknown_user_names_lock_the_same_way(staging_app):
    client = make_client(staging_app)
    for _ in range(5):
        assert login(client, 'nobody.here', 'not-the-password-1').status_code == 401
    assert login(client, 'nobody.here', 'not-the-password-1').status_code == 423


def test_success_resets_the_failure_count(staging_app):
    user_id = add_user(staging_app)
    client = make_client(staging_app)
    for _ in range(4):
        login(client, password='not-the-password-1')
    assert login(client).status_code == 200
    assert get_user(staging_app, user_id).failed_attempts == 0


def test_per_address_limit(staging_app, monkeypatch):
    monkeypatch.setattr(security, 'ADDRESS_LIMIT', 3)
    add_user(staging_app)
    client = make_client(staging_app)
    for n in range(3):
        assert login(client, f'guess.{n}', 'not-the-password-1').status_code == 401
    r = login(client)  # even the right password is refused from this address for now
    assert r.status_code == 429 and detail_code(r) == 'throttled'


def test_address_comes_from_the_request(staging_app, monkeypatch):
    monkeypatch.setattr(security, 'ADDRESS_LIMIT', 2)
    add_user(staging_app)
    seen = []
    from app.api import auth as auth_api
    real = auth_api.client_address

    def recording(request):
        address = real(request)
        seen.append(address)
        return address

    monkeypatch.setattr(auth_api, 'client_address', recording)
    login(make_client(staging_app), 'guess.a', 'not-the-password-1')
    assert seen == ['testclient']
    with staging_app.state.factory() as db:
        keys = db.scalars(select(AuthEvent.key_digest).where(AuthEvent.kind == 'login_failure')).all()
    assert keys == [security.keyed_digest(staging_app.state.settings, 'login-address', 'testclient')]
    assert 'testclient' not in keys[0]


def test_old_events_are_pruned(staging_app):
    with staging_app.state.factory() as db:
        db.add(AuthEvent(key_digest='old', kind='login_failure', created_at=time.time() - 2 * 86400))
        db.commit()
    login(make_client(staging_app), 'nobody.here', 'not-the-password-1')
    with staging_app.state.factory() as db:
        assert db.scalar(select(AuthEvent).where(AuthEvent.key_digest == 'old')) is None


def test_login_is_audited_without_secrets(staging_app):
    user_id = add_user(staging_app)
    client = make_client(staging_app)
    login(client, password='wrong-secret-value-1')
    login(client, 'nobody.here', 'other-secret-value-2')
    login(client)
    with staging_app.state.factory() as db:
        rows = db.scalars(select(Audit).where(Audit.action.like('staff.login%')).order_by(Audit.created_at)).all()
        stored = repr([(r.actor, r.action, r.object_id, r.details) for r in rows])
    actions = [(r.action, r.details.get('reason')) for r in rows]
    assert actions == [('staff.login_failed', 'wrong_password'), ('staff.login_failed', 'unknown_user'),
                       ('staff.login', None)]
    assert rows[0].object_id == user_id and rows[2].actor == user_id
    for secret in ['wrong-secret-value-1', 'other-secret-value-2', PASSWORD, 'nobody.here']:
        assert secret not in stored


def test_new_session_on_every_login(staging_app):
    add_user(staging_app)
    client = make_client(staging_app)
    first = login(client)
    first_cookie = client.cookies.get('tik_session')
    second = login(client)
    assert first.json()['csrf'] != second.json()['csrf']
    assert client.cookies.get('tik_session') != first_cookie
    with staging_app.state.factory() as db:
        digests = db.scalars(select(AuthSession.digest)).all()
    assert digests == [security.digest(client.cookies.get('tik_session'))]


def test_login_with_authenticator(staging_app):
    user_id = add_user(staging_app)
    client = make_client(staging_app)
    login(client)
    client.post('/api/auth/staff/mfa/setup')
    assert client.post('/api/auth/staff/mfa/enable', json={'code': current_code(staging_app, user_id)}).status_code == 200
    fresh = make_client(staging_app)
    needs = login(fresh)
    assert needs.status_code == 401 and detail_code(needs) == 'mfa_required'
    window = {current_code(staging_app, user_id, offset_steps=k) for k in (-1, 0, 1)}
    wrong = login(fresh, code=next(c for c in ['000000', '111111', '222222', '333333'] if c not in window))
    assert wrong.status_code == 401 and detail_code(wrong) == 'invalid'
    # Compute the code once: recomputing it for the replay could land in the next 30-second
    # step and produce a different, legitimately unused code (the old cause of a flaky run).
    next_code = current_code(staging_app, user_id, offset_steps=1)
    good = login(fresh, code=next_code)
    assert good.status_code == 200 and good.json()['mfa_enabled'] is True
    replay = login(make_client(staging_app), code=next_code)
    assert replay.status_code == 401 and detail_code(replay) == 'invalid'


def test_an_older_code_is_refused_after_a_newer_one(staging_app):
    """RFC 6238 §5.2: once step S+1 was used, the still-in-window code of step S is refused."""
    user_id = add_user(staging_app)
    with staging_app.state.factory() as db:
        user = db.get(StaffUser, user_id)
        user.totp_secret = security.encrypt_secret(staging_app.state.settings, security.new_totp_secret())
        user.totp_enabled = True
        db.commit()
    now = (security.totp_step() + 0.5) * security.TOTP_STEP   # the middle of a step: no boundary
    newer = current_code(staging_app, user_id, now=now, offset_steps=1)
    older = current_code(staging_app, user_id, now=now)
    with staging_app.state.factory() as db:
        user = db.get(StaffUser, user_id)
        assert security.use_totp_code(db, staging_app.state.settings, user, newer, now) is True
        db.commit()
        assert security.use_totp_code(db, staging_app.state.settings, user, older, now) is False
        assert security.use_totp_code(db, staging_app.state.settings, user, newer, now) is False


def test_mfa_required_is_shown_only_after_the_right_password(staging_app):
    user_id = add_user(staging_app)
    with staging_app.state.factory() as db:
        user = db.get(StaffUser, user_id)
        user.totp_secret = security.encrypt_secret(staging_app.state.settings, security.new_totp_secret())
        user.totp_enabled = True
        db.commit()
    r = login(make_client(staging_app), password='not-the-password-1')
    assert detail_code(r) == 'invalid'
    assert get_user(staging_app, user_id).failed_attempts == 1


def test_wrong_codes_count_toward_the_lockout(staging_app):
    user_id = add_user(staging_app)
    with staging_app.state.factory() as db:
        user = db.get(StaffUser, user_id)
        user.totp_secret = security.encrypt_secret(staging_app.state.settings, security.new_totp_secret())
        user.totp_enabled = True
        db.commit()
    client = make_client(staging_app)
    for _ in range(5):
        login(client, code='12345x')
    assert login(client, code=current_code(staging_app, user_id)).status_code == 423
