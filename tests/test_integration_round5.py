"""Fix round 5 (verification3 F1, F2, F4): a second line from the same issuer, no bare 500s and no
values in error logs, fixture readings as identity evidence, Hebrew agreement."""
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT
from e2e_support import MAYA, assign, detail, he_bytes, make_app, process, staff_client, upload


@pytest.fixture
def office(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    yield app, client
    client.__exit__(None, None, None)


def approve(client, doc_id, requirement_id, **extra):
    doc = detail(client, doc_id)
    return client.post(f'/api/documents/{doc_id}/review', json={
        'version': doc['version'], 'requirement_id': requirement_id, 'decision': 'approve',
        'confirm_complete': True} | extra)


# ---------------------------------------------------------------- F1: a second line from the same issuer

def second_867(client):
    """Maya's 867 filed into a new line, then a second statement from the same bank."""
    first = upload(client, '867-maya-2025.pdf')
    process(client)
    r = assign(client, detail(client, first), new_line=True, requirement_id=None)
    assert r.status_code == 200, r.text
    second = client.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper'},
                         files={'file': ('867-b.pdf', he_bytes('867-maya-2025-scan.png'), 'image/png')})
    second_id = second.json()['receipt_id']
    process(client)
    return r.json()['requirement'], second_id


def test_a_second_line_from_the_same_issuer_is_allowed_and_numbered(office):
    _, client = office
    first_line, second_id = second_867(client)
    assert first_line['occurrence'] == 1
    doc = detail(client, second_id)
    body = {'version': doc['version'], 'client_id': 'demo-maya', 'year': 2025, 'kind': '867',
            'issuer': first_line['issuer'], 'new_line': True}
    r = client.post(f'/api/documents/{second_id}/assign', json=body)
    assert r.status_code == 200, r.text
    line = r.json()['requirement']
    assert line['occurrence'] == 2 and line['issuer'] == first_line['issuer']
    assert line['label'] == 'אישור בנק 867 (2)'
    case = client.get('/api/cases/demo-maya-2025').json()
    lines = sorted((x['occurrence'], x['issuer']) for x in case['requirements'] if x['kind'] == '867')
    assert lines == [(1, first_line['issuer']), (2, first_line['issuer'])]


def test_copying_a_case_keeps_both_lines(office):
    _, client = office
    first_line, second_id = second_867(client)
    doc = detail(client, second_id)
    client.post(f'/api/documents/{second_id}/assign', json={
        'version': doc['version'], 'client_id': 'demo-maya', 'year': 2025, 'kind': '867',
        'issuer': first_line['issuer'], 'new_line': True})
    r = client.post('/api/clients/demo-maya/cases', json={'year': 2026, 'copy_from_year': 2025})
    assert r.status_code == 200, r.text
    lines = sorted((x['occurrence'], x['label']) for x in r.json()['requirements'] if x['kind'] == '867')
    assert lines == [(1, 'אישור בנק 867'), (2, 'אישור בנק 867 (2)')]


def test_every_requirement_view_carries_occurrence(office):
    _, client = office
    case = client.get('/api/cases/demo-maya-2025').json()
    assert all(r['occurrence'] == 1 for r in case['requirements'])
    staff_view = client.get('/api/clients/demo-maya').json()['cases'][0]['requirements'][0]
    assert staff_view['occurrence'] == 1


# ---------------------------------------------------------------- F1: no bare 500, no values in logs

def test_unexpected_errors_are_contained(tmp_path, monkeypatch, caplog):
    from sqlalchemy.exc import IntegrityError
    from app.api import intake
    app = make_app(tmp_path)
    client = staff_client(app)

    def explode(*args, **kwargs):
        raise IntegrityError('INSERT INTO requirements VALUES (%(owner)s)', {'owner': MAYA}, Exception('dup'))

    monkeypatch.setattr(intake, '_counts', explode)
    with caplog.at_level(logging.DEBUG):
        r = client.get('/api/inbox')
    assert r.status_code == 500
    body = r.json()
    assert body['detail']['code'] == 'server_error' and body['detail']['request_id']
    assert 'משהו השתבש' in body['detail']['message']
    assert MAYA not in r.text and 'Traceback' not in r.text
    assert MAYA not in caplog.text and 'INSERT' not in caplog.text
    assert 'IntegrityError' in caplog.text and body['detail']['request_id'] in caplog.text


def test_the_engine_hides_parameters(tmp_path):
    app = make_app(tmp_path)
    assert app.state.runtime.engine.hide_parameters is True


def test_database_errors_never_print_values(tmp_path):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    app = make_app(tmp_path)
    with app.state.factory() as db:
        with pytest.raises(IntegrityError) as raised:
            db.execute(text('INSERT INTO clients (id, name, identifier) VALUES (:a, :b, :c)'),
                       {'a': 'demo-maya', 'b': 'x', 'c': MAYA})
    message = str(raised.value)
    assert 'SQL parameters hidden' in message
    if app.state.runtime.engine.dialect.name == 'sqlite':
        assert MAYA not in message
    # PostgreSQL itself may quote the failing row in its DETAIL text; that is why the application
    # never logs exception messages (types and request ids only, see the test above).


# ---------------------------------------------------------------- F2: fixture readings are evidence

def test_a_fixture_reading_counts_as_identity_evidence(office):
    _, client = office
    r = client.post('/api/test/whatsapp', params={'fixture': 'provident', 'sender': '972500000002'})
    assert r.status_code == 200, r.text
    process(client)
    doc_id = client.get('/api/inbox').json()['items'][0]['id']
    doc = detail(client, doc_id)
    assert doc['identity_note'] is None
    body = {'version': doc['version'], 'client_id': 'demo-noam', 'year': 2025, 'kind': 'provident',
            'new_line': True}
    refused = client.post(f'/api/documents/{doc_id}/assign', json=body)
    assert refused.status_code == 409 and refused.json()['detail']['code'] == 'identity_mismatch'
    assert refused.json()['detail']['identifiers'] == [MAYA]


# ---------------------------------------------------------------- F4: Hebrew agreement

def test_gif_refusal_uses_feminine_agreement(office):
    from io import BytesIO
    from PIL import Image
    _, client = office
    out = BytesIO()
    Image.new('RGB', (20, 20)).save(out, 'GIF')
    r = client.post('/api/intake/uploads', data={'upload_id': 'g', 'channel': 'paper'},
                    files={'file': ('a.jpg', out.getvalue(), 'image/jpeg')})
    message = r.json()['detail']['message']
    assert message.startswith('זוהי תמונת GIF') and 'אותה' in message and 'אותו' not in message


def test_min_free_comment_says_uploads_are_refused():
    text = (ROOT / '.env.staging.example').read_text(encoding='utf-8')
    block = text[text.index('# TIK_MIN_FREE_MB=1024') - 400:text.index('# TIK_MIN_FREE_MB=1024')]
    assert 'refused' in block and '/api/ready' in block


def test_no_tracebacks_in_logs_outside_the_test_environment(monkeypatch):
    from app.config import debug_tracebacks
    monkeypatch.setenv('TIK_ENV', 'staging')
    assert debug_tracebacks() is False
    monkeypatch.setenv('TIK_ENV', 'test')
    assert debug_tracebacks() is True
