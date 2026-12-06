"""Smoke test for a running STAGING deployment, from the outside, over HTTP(S). Standard library only.

It checks what a person would check by hand after starting the stack:

1. GET /api/ready answers 200 (waits for it, up to --wait seconds);
2. /api/config says staging, no test sign-in;
3. the test-only and documentation addresses answer 404 (POST /api/test/staff-login,
   /api/test/process-jobs, GET /api/test/fixtures, /docs, /redoc, /openapi.json);
4. a wrong password is refused and the right one signs in (the session cookie is HttpOnly, Secure);
5. optionally (--upload FILE:EXPECT, repeatable) it adds synthetic documents through
   "add documents" and waits until the worker has read each one. EXPECT is one of
     read    the worker finished with the document (any outcome)
     filed   it was filed to a case automatically (status "review", assigned_by "auto")
     ocr     it was read with OCR inside the server (analysis.ocr_used)
     held=CODE  it was NOT filed and its explanation_code is CODE (for example
             held=judge_check_digit when TIK_JUDGE_ENFORCE=yes holds a seeded demo sample)
   Only use files from fixtures/he/ (synthetic). "filed" needs the synthetic demo clients.

Usage:
    python3 scripts/smoke_staging.py --base-url https://tik-staging.example.invalid --username dana
    (the password is read from the terminal without echo, or from standard input when piped)

Exit status 0 when every check passed. Nothing secret is printed.
"""
import argparse
import getpass
import http.client
import json
import mimetypes
import re
import ssl
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

NOT_PUBLIC = [('POST', '/api/test/staff-login'), ('POST', '/api/test/process-jobs'),
              ('GET', '/api/test/fixtures'), ('GET', '/docs'), ('GET', '/redoc'), ('GET', '/openapi.json')]
PENDING = {'queued', 'processing'}


class SmokeFailure(Exception):
    pass


class Client:
    """Tiny HTTP client that keeps the session cookie itself (also over http://localhost)."""

    def __init__(self, base_url: str, insecure: bool, cafile: str | None = None, timeout: float = 30):
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise SmokeFailure(f'not a base URL: {base_url}')
        self.scheme = parsed.scheme
        self.host = parsed.hostname
        self.port = parsed.port or (443 if self.scheme == 'https' else 80)
        self.timeout = timeout
        self.context = ssl.create_default_context(cafile=cafile)
        if insecure:
            self.context.check_hostname = False
            self.context.verify_mode = ssl.CERT_NONE
        self.cookie = None
        self.csrf = None

    def _connection(self):
        if self.scheme == 'https':
            return http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=self.context)
        return http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)

    def request(self, method, path, body=None, headers=None):
        headers = dict(headers or {})
        headers['Host'] = self.host if self.port in (80, 443) else f'{self.host}:{self.port}'
        if self.cookie:
            headers['Cookie'] = self.cookie
        if self.csrf and method not in ('GET', 'HEAD'):
            headers['X-CSRF-Token'] = self.csrf
        connection = self._connection()
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            data = response.read()
            return response.status, response.getheaders(), data
        finally:
            connection.close()

    def json(self, method, path, payload=None):
        body = None
        headers = {}
        if payload is not None:
            body = json.dumps(payload).encode()
            headers['Content-Type'] = 'application/json'
        status, response_headers, data = self.request(method, path, body, headers)
        try:
            parsed = json.loads(data) if data else None
        except ValueError:
            parsed = None
        return status, response_headers, parsed

    def upload(self, path, file_path: Path, channel='paper'):
        boundary = uuid.uuid4().hex
        mime = mimetypes.guess_type(file_path.name)[0] or 'application/octet-stream'
        parts = []
        for name, value in [('upload_id', 'smoke-' + uuid.uuid4().hex[:12]), ('channel', channel)]:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{file_path.name}"\r\n'
                      f'Content-Type: {mime}\r\n\r\n').encode() + file_path.read_bytes() + b'\r\n')
        parts.append(f'--{boundary}--\r\n'.encode())
        status, _, data = self.request('POST', path, b''.join(parts),
                                       {'Content-Type': f'multipart/form-data; boundary={boundary}'})
        return status, json.loads(data) if data else None


def step(text):
    print(f'-- {text}', flush=True)


def ok(text):
    print(f'   ok: {text}', flush=True)


def wait_ready(client, seconds):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            status, _, body = client.json('GET', '/api/ready')
            if status == 200:
                return body
            last = f'HTTP {status}: {json.dumps(body, ensure_ascii=False)[:300]}'
        except (OSError, http.client.HTTPException) as error:
            last = f'{type(error).__name__}: {error}'
        time.sleep(3)
    raise SmokeFailure(f'/api/ready did not answer 200 within {seconds}s (last: {last})')


def check_config(client):
    status, _, config = client.json('GET', '/api/config')
    if status != 200 or config.get('environment') != 'staging' or config.get('test_login'):
        raise SmokeFailure(f'unexpected /api/config: HTTP {status} {config}')
    ok(f"environment={config['environment']}, test_login={config['test_login']}, "
       f"portal_enabled={config.get('portal_enabled')}")


def check_not_public(client):
    for method, path in NOT_PUBLIC:
        status, _, _ = client.request(method, path)
        if status != 404:
            raise SmokeFailure(f'{method} {path} answered {status}, expected 404')
    ok('test and documentation addresses answer 404: ' + ', '.join(p for _, p in NOT_PUBLIC))


def sign_in(client, username, password):
    status, _, body = client.json('POST', '/api/auth/staff-login', {'username': username, 'password': password + '-wrong'})
    if status != 401:
        raise SmokeFailure(f'a wrong password answered {status}, expected 401')
    status, headers, body = client.json('POST', '/api/auth/staff-login', {'username': username, 'password': password})
    if status != 200:
        detail = (body or {}).get('detail')
        raise SmokeFailure(f'sign-in failed: HTTP {status} {detail}')
    cookies = [value for name, value in headers if name.lower() == 'set-cookie' and value.startswith('tik_session=')]
    if not cookies:
        raise SmokeFailure('sign-in set no tik_session cookie')
    flags = cookies[0].lower()
    if 'httponly' not in flags or 'secure' not in flags:
        raise SmokeFailure('the session cookie is not HttpOnly and Secure')
    client.cookie = cookies[0].split(';', 1)[0]
    client.csrf = body['csrf']
    status, _, me = client.json('GET', '/api/me')
    if status != 200:
        raise SmokeFailure(f'/api/me after sign-in answered {status}')
    ok(f"signed in as {me.get('display_name') or username} (admin={me.get('is_admin')}); cookie HttpOnly+Secure")
    if me.get('must_change_password'):
        print('   note: this account must change its password first; uploads may be refused until then')


def upload_and_wait(client, file_path: Path, expect: str, seconds: int):
    status, receipt = client.upload('/api/intake/uploads', file_path)
    if status != 200 or not receipt or not receipt.get('receipt_id'):
        raise SmokeFailure(f'upload of {file_path.name} answered {status}: {receipt}')
    document_id = receipt['receipt_id']
    deadline = time.monotonic() + seconds
    document = None
    while time.monotonic() < deadline:
        status, _, document = client.json('GET', f'/api/documents/{document_id}')
        if status != 200:
            raise SmokeFailure(f'GET /api/documents/{document_id} answered {status}')
        if document['status'] not in PENDING:
            break
        time.sleep(2)
    else:
        raise SmokeFailure(f'{file_path.name} was not read within {seconds}s (status {document and document["status"]}); is the worker running?')
    analysis = document.get('analysis') or {}
    summary = (f"{file_path.name}: status={document['status']} assigned_by={document.get('assigned_by')!r} "
               f"kind={analysis.get('kind')} year={analysis.get('year')} ocr={analysis.get('ocr_used')}")
    if expect == 'filed' and not (document['status'] == 'review' and document.get('assigned_by') == 'auto'):
        raise SmokeFailure('expected automatic filing; got ' + summary)
    if expect == 'ocr' and not analysis.get('ocr_used'):
        raise SmokeFailure('expected OCR inside the server; got ' + summary)
    if expect.startswith('held='):
        wanted = expect.split('=', 1)[1]
        summary += f" explanation_code={document.get('explanation_code')!r}"
        if document.get('assigned_by') == 'auto' or document.get('explanation_code') != wanted:
            raise SmokeFailure(f'expected a hold with {wanted}; got ' + summary)
    ok(summary)


def read_password(from_stdin: bool) -> str:
    if from_stdin or not sys.stdin.isatty():
        return sys.stdin.readline().rstrip('\r\n')
    return getpass.getpass('Password (not shown): ')


def parse_upload(value: str):
    path, _, expect = value.rpartition(':')
    if not path or not (expect in ('read', 'filed', 'ocr') or re.fullmatch(r'held=[a-z_]+', expect)):
        raise argparse.ArgumentTypeError('use FILE:read, FILE:filed, FILE:ocr or FILE:held=CODE')
    file_path = Path(path)
    if not file_path.is_file():
        raise argparse.ArgumentTypeError(f'no such file: {path}')
    return file_path, expect


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Smoke test a running Tik staging deployment.')
    parser.add_argument('--base-url', required=True, help='for example https://tik-staging.example.invalid')
    parser.add_argument('--username', help='a staff user; without it, sign-in and uploads are skipped')
    parser.add_argument('--password-stdin', action='store_true', help='read the password from standard input')
    parser.add_argument('--insecure', action='store_true',
                        help='do not verify the TLS certificate (only for a local test certificate)')
    parser.add_argument('--cafile', help='trust this CA certificate (for example Caddy\'s local CA in CI)')
    parser.add_argument('--wait', type=int, default=180, help='seconds to wait for /api/ready (default 180)')
    parser.add_argument('--upload', action='append', default=[], type=parse_upload, metavar='FILE:EXPECT')
    parser.add_argument('--read-timeout', type=int, default=180, help='seconds to wait per document')
    args = parser.parse_args(argv)
    client = Client(args.base_url.rstrip('/'), args.insecure, args.cafile)
    try:
        step(f'waiting for {args.base_url}/api/ready')
        ready = wait_ready(client, args.wait)
        ok('ready: ' + json.dumps(ready, ensure_ascii=False)[:300])
        step('configuration')
        check_config(client)
        step('addresses that must not be public')
        check_not_public(client)
        if args.username:
            step('staff sign-in')
            sign_in(client, args.username, read_password(args.password_stdin))
            for file_path, expect in args.upload:
                step(f'add document {file_path.name} (expect: {expect})')
                upload_and_wait(client, file_path, expect, args.read_timeout)
        elif args.upload:
            raise SmokeFailure('--upload needs --username')
    except SmokeFailure as failure:
        print(f'SMOKE TEST FAILED: {failure}', file=sys.stderr)
        return 1
    print('SMOKE TEST PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
