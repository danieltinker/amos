"""Findings of the integration security read-through, each with the test of its fix."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.pipeline import safe_filename
from e2e_support import make_app, staff_client


def chunked_multipart(chunks, filename='a.pdf'):
    yield (b'--b\r\nContent-Disposition: form-data; name="file"; filename="' + filename.encode()
           + b'"\r\n\r\n')
    for _ in range(chunks):
        yield b'x' * 65536
    yield b'\r\n--b--\r\n'


def test_a_chunked_upload_without_a_length_is_stopped_at_the_limit(tmp_path):
    app = make_app(tmp_path, max_bytes=1024 * 1024, email_max_bytes=1024 * 1024)
    client = staff_client(app)
    for path in ['/api/intake/uploads', '/api/intake/email-file', '/api/cases/demo-maya-2025/uploads',
                 '/api/imports/preview']:
        r = client.post(path, content=chunked_multipart(80), headers={'content-type': 'multipart/form-data; boundary=b'})
        assert r.status_code == 413, path


def test_the_webhook_accepts_only_small_bodies(tmp_path):
    client = TestClient(make_app(tmp_path))
    big = b'{"object": "' + b'x' * (1024 * 1024) + b'"}'
    assert client.post('/api/whatsapp/webhook', content=big).status_code == 413
    assert client.post('/api/whatsapp/webhook', content=iter([big])).status_code == 413


@pytest.mark.parametrize('raw, expected', [
    ('../../etc/passwd', 'passwd'),
    ('C:\\Users\\x\\106.pdf', '106.pdf'),
    ('invoice\u202efdp.exe', 'invoicefdp.exe'),
    ('a\x00b\r\n.pdf', 'ab.pdf'),
    ('...hidden.pdf', 'hidden.pdf'),
    ('', 'document'),
    ('\u200f', 'document'),
    ('טופס 106.pdf', 'טופס 106.pdf'),
])
def test_file_names_are_made_safe_on_every_channel(raw, expected):
    assert safe_filename(raw) == expected


def test_portal_code_requests_are_limited_per_address(tmp_path):
    client = TestClient(make_app(tmp_path))
    answers = [client.post('/api/auth/request-code', json={'phone': f'05000{n:05d}'}).status_code
               for n in range(31)]
    assert answers[:30] == [200] * 30 and answers[30] == 429


def test_portal_code_guesses_are_limited_per_address(tmp_path):
    client = TestClient(make_app(tmp_path))
    statuses = []
    for n in range(31):
        challenge = client.post('/api/auth/request-code', json={'phone': f'05001{n:05d}'})
        if challenge.status_code != 200:
            break
        statuses.append(client.post('/api/auth/verify', json={'challenge_id': challenge.json()['challenge_id'],
                                                              'code': '000000'}).status_code)
    assert statuses[:30] == [401] * 30


def test_the_test_environment_refuses_a_public_https_address(tmp_path):
    with pytest.raises(RuntimeError, match='TIK_ENV=staging'):
        create_app(Settings(data_dir=tmp_path, public_url='https://tik.example.invalid'))


def test_client_sessions_never_see_staff_only_fields(tmp_path):
    app = make_app(tmp_path)
    staff = staff_client(app)
    portal = TestClient(app)
    code = portal.post('/api/auth/request-code', json={'phone': '050-0000001'}).json()
    portal.headers['X-CSRF-Token'] = portal.post('/api/auth/verify', json={
        'challenge_id': code['challenge_id'], 'code': code['test_outbox_code']}).json()['csrf']
    from e2e_support import he_bytes
    upload = portal.post('/api/cases/demo-maya-2025/uploads', data={'upload_id': uuid.uuid4().hex},
                         files={'file': ('x.pdf', he_bytes('867-joint-maya-noam-2025.pdf'), 'application/pdf')})
    assert upload.status_code == 200
    staff.post('/api/test/process-jobs')
    forbidden = {'suggestion', 'analysis', 'meta', 'sender', 'proposal', 'assigned_by', 'owner_identifier'}
    bodies = [upload.json(), portal.get('/api/cases').json(), portal.get('/api/cases/demo-maya-2025').json()]

    def keys(value):
        if isinstance(value, dict):
            for key, item in value.items():
                yield key
                yield from keys(item)
        elif isinstance(value, list):
            for item in value:
                yield from keys(item)

    for body in bodies:
        assert forbidden.isdisjoint(set(keys(body)))
        assert '000000002' not in str(body) and 'נועם' not in str(body)    # the other client in the file
    assert {c['client_id'] for c in portal.get('/api/cases').json()} == {'demo-maya'}
    assert portal.get('/api/cases/demo-noam-2025').status_code == 403
    for path in ['/api/inbox', '/api/documents', '/api/clients', '/api/connections', '/api/history', '/api/audit',
                 f"/api/documents/{upload.json()['receipt_id']}"]:
        assert portal.get(path).status_code == 403, path


def test_every_mutating_route_needs_the_csrf_token(tmp_path):
    """Except the public sign-in endpoints (no session yet) and the signed webhook."""
    app = make_app(tmp_path)
    client = staff_client(app)
    del client.headers['X-CSRF-Token']
    exempt = {'/api/auth/request-code', '/api/auth/verify', '/api/auth/staff-login', '/api/whatsapp/webhook',
              '/api/test/staff-login', '/api/{path:path}'}
    checked = 0
    for route_path, operations in app.openapi()['paths'].items():
        if route_path in exempt:
            continue
        path = route_path.replace('{', '').replace('}', '')
        for method in set(operations) - {'get', 'head', 'options'}:
            r = client.request(method.upper(), path, json={})
            # 422: the empty body was refused by validation before the handler ran (nothing done);
            # the static check below proves those handlers check the session and its token too.
            assert r.status_code in (403, 422), (method, route_path, r.status_code)
            if r.status_code == 403:
                assert r.json()['detail'] == 'בקשה לא מאומתת'
            checked += 1
    assert checked >= 30


def test_every_mutating_handler_goes_through_the_session_check():
    import inspect
    from app.api import ROUTERS
    exempt = {'/api/auth/request-code', '/api/auth/verify', '/api/auth/staff-login', '/api/whatsapp/webhook'}
    for router in ROUTERS:
        for route in router.routes:
            if not (route.methods - {'GET', 'HEAD', 'OPTIONS'}) or route.path in exempt:
                continue
            assert 'auth(request' in inspect.getsource(route.endpoint).replace(' ', ''), route.path
