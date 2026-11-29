"""Password hashing and policy, RFC 6238 codes, and the encrypted authenticator secret."""
import base64
import hashlib

import pytest

from app import security
from app.config import Settings

from test_auth_support import PASSWORD


# ---- passwords

def test_hash_carries_parameters_and_a_per_user_salt():
    first = security.hash_password(PASSWORD)
    second = security.hash_password(PASSWORD)
    assert first != second
    scheme, n, r, p, salt, derived = first.split('$')
    assert (scheme, int(n), int(r), int(p)) == ('scrypt', security.SCRYPT_N, security.SCRYPT_R, security.SCRYPT_P)
    assert len(base64.b64decode(salt)) == 16 and len(base64.b64decode(derived)) == 32
    assert PASSWORD not in first


def test_verify_password():
    stored = security.hash_password(PASSWORD)
    assert security.verify_password(PASSWORD, stored)
    assert not security.verify_password(PASSWORD + 'x', stored)
    assert not security.verify_password(PASSWORD, None)
    assert not security.verify_password(PASSWORD, 'garbage')


def test_old_parameters_still_verify_and_ask_for_a_rehash():
    salt = b'0123456789abcdef'
    derived = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    stored = f'scrypt${2 ** 14}$8$1${base64.b64encode(salt).decode()}${base64.b64encode(derived).decode()}'
    assert security.verify_password(PASSWORD, stored)
    assert security.needs_rehash(stored)
    assert not security.needs_rehash(security.hash_password(PASSWORD))


def test_every_verify_path_computes_exactly_one_hash(monkeypatch):
    """Unknown users, broken hashes and real users cost the same scrypt work."""
    stored = security.hash_password(PASSWORD)
    security._dummy()
    calls = []
    real = hashlib.scrypt

    def counting(*args, **kwargs):
        calls.append(kwargs.get('n'))
        return real(*args, **kwargs)

    monkeypatch.setattr(security.hashlib, 'scrypt', counting)
    for candidate in [stored, None, 'garbage']:
        calls.clear()
        security.verify_password('anything-long-enough', candidate)
        assert calls == [security.SCRYPT_N]


def test_comparison_is_constant_time(monkeypatch):
    used = []
    real = security.hmac.compare_digest

    def recording(a, b):
        used.append(True)
        return real(a, b)

    monkeypatch.setattr(security.hmac, 'compare_digest', recording)
    security.verify_password(PASSWORD, security.hash_password(PASSWORD))
    assert used


@pytest.mark.parametrize('password', [
    'short-pass1',            # 11 characters
    '123456789012', 'password1234', 'Password!!2024', 'qwertyuiop', 'abcdefghijklmnop',
    'aaaaaaaaaaaaaaaa', 'ababababababab', 'tik-tik-tik-2025', 'סיסמה123456789',
    'x' * 257,
])
def test_policy_refuses(password):
    assert security.password_problem(password, 'staff.one')


def test_policy_refuses_the_user_name():
    assert security.password_problem('my-staff.one-key-9', 'staff.one')
    assert security.password_problem('MY-STAFF.ONE-KEY-9', 'Staff.One')


@pytest.mark.parametrize('password', [PASSWORD, 'גשם בבוקר ירוק 7', 'Tuesday-river-maple-3'])
def test_policy_accepts(password):
    assert security.password_problem(password, 'staff.one') is None


# ---- authenticator codes

RFC_SECRET = b'12345678901234567890'
RFC_VECTORS = [  # RFC 6238 Appendix B, SHA-1
    (59, '94287082'), (1111111109, '07081804'), (1111111111, '14050471'),
    (1234567890, '89005924'), (2000000000, '69279037'), (20000000000, '65353130'),
]


@pytest.mark.parametrize('when, expected', RFC_VECTORS)
def test_rfc6238_sha1_vectors(when, expected):
    step = security.totp_step(when)
    assert security.hotp(RFC_SECRET, step, digits=8) == expected
    assert security.hotp(RFC_SECRET, step) == expected[-6:]


def test_rfc4226_hotp_vectors():
    expected = ['755224', '287082', '359152', '969429', '338314', '254676', '287922', '162583', '399871', '520489']
    assert [security.hotp(RFC_SECRET, counter) for counter in range(10)] == expected


def test_window_is_one_step_either_side():
    secret = base64.b32encode(RFC_SECRET).decode()
    now = 1111111111
    step = security.totp_step(now)
    for offset in (-1, 0, 1):
        code = security.hotp(RFC_SECRET, step + offset)
        assert security.matching_totp_step(secret, code, now) == step + offset
    for offset in (-2, 2):
        assert security.matching_totp_step(secret, security.hotp(RFC_SECRET, step + offset), now) is None
    assert security.matching_totp_step(secret, 'abcdef', now) is None
    assert security.matching_totp_step(secret, '12345', now) is None


def test_new_secret_and_uri():
    secret = security.new_totp_secret()
    assert len(base64.b32decode(secret + '=' * (-len(secret) % 8))) == 20
    uri = security.otpauth_uri(secret, 'staff.one')
    assert uri.startswith('otpauth://totp/Tik%3Astaff.one?')
    assert f'secret={secret}' in uri and 'issuer=Tik' in uri and 'period=30' in uri and 'digits=6' in uri


def test_secret_is_encrypted_with_a_key_from_the_server_secret():
    settings = Settings(secret='a' * 40)
    secret = security.new_totp_secret()
    stored = security.encrypt_secret(settings, secret)
    assert stored.startswith('f1:') and secret not in stored
    assert security.decrypt_secret(settings, stored) == secret
    with pytest.raises(Exception):
        security.decrypt_secret(Settings(secret='b' * 40), stored)
