"""Shared helpers for the WhatsApp tests. Synthetic values only; no network.

`FakeMeta` stands in for both Graph and the media host through `httpx.MockTransport`. It
records every request so tests can prove which URLs were (and were not) fetched.
"""
import base64
import hashlib
import hmac
import json
import os
from io import BytesIO

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import ROOT, Settings
from app.main import create_app

ACCESS_TOKEN = 'EAA-synthetic-access-token-0123456789'
APP_SECRET = 'synthetic-app-secret-abcdef'
VERIFY_TOKEN = 'synthetic-verify-token'
PHONE_NUMBER_ID = '100000000000001'
GRAPH_VERSION = 'v99.0'
GRAPH = 'https://graph.facebook.com/' + GRAPH_VERSION + '/'
MEDIA_HOST = 'lookaside.fbsbx.com'
AUTHORISED_PHONE = '972500000001'   # the seeded synthetic contact of demo-maya
UNKNOWN_PHONE = '972500009999'
CASE = 'demo-maya-2025'
SECRETS = (ACCESS_TOKEN, APP_SECRET, VERIFY_TOKEN)


def whatsapp_settings(tmp_path, **overrides):
    values = dict(data_dir=tmp_path, workers=False, webhook_secret=APP_SECRET,
                  whatsapp_verify_token=VERIFY_TOKEN, whatsapp_access_token=ACCESS_TOKEN,
                  whatsapp_phone_number_id=PHONE_NUMBER_ID, whatsapp_graph_version=GRAPH_VERSION)
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def wa(tmp_path):
    app = create_app(whatsapp_settings(tmp_path))
    with TestClient(app) as client:
        yield app, client


def fixture_bytes(name):
    return (ROOT / 'fixtures' / name).read_bytes()


def png_bytes(color=(200, 30, 30)):
    out = BytesIO()
    Image.new('RGB', (64, 48), color).save(out, format='PNG')
    return out.getvalue()


def b64_sha(data):
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


def sign(body: bytes, secret=APP_SECRET) -> str:
    return 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post_event(client, event, secret=APP_SECRET):
    raw = json.dumps(event).encode()
    return client.post('/api/whatsapp/webhook', content=raw,
                       headers={'X-Hub-Signature-256': sign(raw, secret), 'Content-Type': 'application/json'})


def message(kind='document', message_id='wamid.synthetic-1', sender=AUTHORISED_PHONE, **body):
    item = {'from': sender, 'id': message_id, 'timestamp': '1764400000', 'type': kind}
    if kind in ('document', 'image') or body:
        item[kind] = body
    return item


def media_message(media_id, kind='document', message_id=None, sender=AUTHORISED_PHONE, mime='application/pdf',
                  filename='106.pdf', caption='', sha256='', url=''):
    body = {'id': media_id, 'mime_type': mime}
    if kind == 'document' and filename:
        body['filename'] = filename
    if caption:
        body['caption'] = caption
    if sha256:
        body['sha256'] = sha256
    if url:
        body['url'] = url
    return message(kind, message_id or 'wamid.' + media_id, sender, **body)


def event(*messages, phone_number_id=PHONE_NUMBER_ID, statuses=None, contacts=None, field='messages'):
    value = {'messaging_product': 'whatsapp',
             'metadata': {'display_phone_number': '15550000000', 'phone_number_id': phone_number_id}}
    if contacts is not None:
        value['contacts'] = contacts
    if messages:
        value['messages'] = list(messages)
    if statuses is not None:
        value['statuses'] = statuses
    return {'object': 'whatsapp_business_account',
            'entry': [{'id': '200000000000002', 'changes': [{'value': value, 'field': field}]}]}


def staff(client, n=1):
    r = client.post('/api/test/staff-login', params={'employee': n})
    assert r.status_code == 200
    client.headers['X-CSRF-Token'] = r.json()['csrf']


def process_jobs(client):
    staff(client)
    r = client.post('/api/test/process-jobs')
    assert r.status_code == 200
    return r.json()['processed']


class FakeMeta:
    """Graph lookups and media downloads, configurable per media id."""

    def __init__(self):
        self.files = {}          # media id -> (bytes, mime)
        self.requests = []       # every httpx.Request seen
        self.graph_status = {}   # media id -> list of status codes to answer first
        self.download_status = {}
        self.graph_body = {}     # media id -> dict overriding the lookup answer
        self.download_override = {}   # media id -> callable(request) -> httpx.Response

    def add(self, media_id, data, mime):
        self.files[media_id] = (data, mime)

    def media_url(self, media_id):
        return f'https://{MEDIA_HOST}/whatsapp_business/attachments/?mid={media_id}&ext=1&hash=synthetic'

    def transport(self):
        return httpx.MockTransport(self.handle)

    def client(self):
        return httpx.Client(transport=self.transport())

    def urls(self):
        return [str(r.url) for r in self.requests]

    def hosts(self):
        return [r.url.host for r in self.requests]

    def handle(self, request):
        self.requests.append(request)
        if request.url.host == 'graph.facebook.com':
            return self._graph(request)
        if request.url.host == MEDIA_HOST:
            return self._download(request)
        return httpx.Response(200, content=b'%PDF-1.7 must never be fetched')

    def _authorised(self, request):
        return request.headers.get('authorization') == 'Bearer ' + ACCESS_TOKEN

    def _graph(self, request):
        media_id = request.url.path.rsplit('/', 1)[-1]
        queued = self.graph_status.get(media_id)
        if queued:
            return httpx.Response(queued.pop(0), json={'error': {'message': 'synthetic'}})
        if not self._authorised(request):
            return httpx.Response(401, json={'error': {'code': 190}})
        if media_id not in self.files:
            return httpx.Response(404, json={'error': {'code': 100}})
        data, mime = self.files[media_id]
        body = {'messaging_product': 'whatsapp', 'url': self.media_url(media_id), 'mime_type': mime,
                'sha256': b64_sha(data), 'file_size': str(len(data)), 'id': media_id}
        body.update(self.graph_body.get(media_id, {}))
        return httpx.Response(200, json=body)

    def _download(self, request):
        media_id = request.url.params.get('mid', '')
        if media_id in self.download_override:
            return self.download_override[media_id](request)
        queued = self.download_status.get(media_id)
        if queued:
            return httpx.Response(queued.pop(0))
        if not self._authorised(request):
            return httpx.Response(401)
        data, mime = self.files[media_id]
        return httpx.Response(200, content=data, headers={'Content-Type': mime})


def database_url_or_none():
    return os.getenv('DATABASE_URL') or None
