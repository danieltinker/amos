"""Shared helpers for tests/test_e2e_*.py: the real analysis engine over fixtures/he/.

No fakes for analysis: every document here is read by `app.analysis` (PDF text layer, Hebrew
order, OCR when tesseract is installed). Network is never used: connectors talk to in-memory
fakes, and any external extractor is a recorder.
"""
import json
import shutil
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import ROOT, Settings
from app.db import Case, Client, Document, Requirement
from app.main import create_app

HE = ROOT / 'fixtures' / 'he'
EXPECTED = json.loads((HE / 'expected.json').read_text(encoding='utf-8'))
MIMES = {'.pdf': 'application/pdf', '.jpg': 'image/jpeg', '.png': 'image/png'}
MAYA, NOAM, DANA = '000000001', '000000002', '000000003'
UNKNOWN_ID = '000000018'          # valid check digit, matches no client
MAYA_EMPLOYER = 'אור ים דוגמה בע"מ'
OCR_FILES = sorted(name for name, facts in EXPECTED.items() if facts.get('ocr'))

needs_tesseract = pytest.mark.skipif(shutil.which('tesseract') is None,
                                     reason='tesseract is not installed: OCR cannot run here')


def he_bytes(name: str) -> bytes:
    return (HE / name).read_bytes()


def mime_of(name: str) -> str:
    return MIMES[(HE / name).suffix.lower()]


def make_app(tmp_path, **overrides):
    """A test-environment app (seeded demo clients, test staff login), worker thread off."""
    values = dict(data_dir=tmp_path, workers=0)
    values.update(overrides)
    return create_app(Settings(**values))


def staff_client(app, employee=1):
    client = TestClient(app)
    client.__enter__()
    r = client.post('/api/test/staff-login', params={'employee': employee})
    assert r.status_code == 200
    client.headers['X-CSRF-Token'] = r.json()['csrf']
    return client


def upload(client, name, channel='paper', sender='', **form):
    data = {'upload_id': form.pop('upload_id', uuid.uuid4().hex), 'channel': channel, 'sender': sender}
    data.update({k: str(v) for k, v in form.items()})
    r = client.post('/api/intake/uploads', data=data, files={'file': (name, he_bytes(name), mime_of(name))})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def process(client) -> int:
    r = client.post('/api/test/process-jobs')
    assert r.status_code == 200
    return r.json()['processed']


def detail(client, document_id) -> dict:
    r = client.get(f'/api/documents/{document_id}')
    assert r.status_code == 200, r.text
    return r.json()


def add_requirement(client, case_id, kind, owner, issuer=''):
    r = client.post(f'/api/cases/{case_id}/requirements', json={'kind': kind, 'owner_identifier': owner,
                                                                 'issuer': issuer})
    assert r.status_code == 200, r.text
    return next(x for x in r.json()['requirements'] if x['kind'] == kind and x['issuer'] == issuer)


def assign(client, doc: dict, **overrides):
    """The one-click action of a suggestion: assign with the suggested values."""
    s = doc['suggestion'] or {}
    body = {'version': doc['version'], 'client_id': (s.get('client') or {}).get('id'), 'year': s.get('year'),
            'kind': s.get('kind'), 'owner_identifier': s.get('owner_identifier'),
            'requirement_id': s.get('requirement_id'), 'create_case': s.get('action') == 'open_case',
            'create_requirement': True}
    body.update(overrides)
    return client.post(f"/api/documents/{doc['id']}/assign", json=body)


def assert_filed_for_review(doc, client_id, kind, year):
    """Filed to the right case as `received`, awaiting review — never approved."""
    assert doc['status'] == 'review', (doc['status'], doc['explanation'], doc['suggestion'])
    assert doc['client']['id'] == client_id
    assert doc['kind'] == kind and doc['year'] == year
    assert doc['case_id'] == f'{client_id}-{year}' or doc['case_id']


def requirement_status(app, requirement_id):
    with app.state.factory() as db:
        return db.get(Requirement, requirement_id).status


def misfiled(app) -> list[str]:
    """Documents filed (automatically or not) to a requirement whose owner and client the
    document's own text does not name. Must always be empty for automatic filing."""
    problems = []
    with app.state.factory() as db:
        for doc in db.scalars(select(Document).where(Document.requirement_id.is_not(None))):
            if doc.assigned_by != 'auto':
                continue
            requirement = db.get(Requirement, doc.requirement_id)
            client = db.get(Client, db.get(Case, requirement.case_id).client_id)
            named = {hit['value'] for hit in (doc.analysis or {}).get('identifiers', [])}
            if doc.proposal.get('provider') == 'fixture':
                named.add(doc.proposal.get('owner_identifier'))
            if requirement.owner_identifier not in named and client.identifier not in named:
                problems.append(f'{doc.filename} -> {client.name}')
    return problems
