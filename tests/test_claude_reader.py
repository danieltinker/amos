"""Reading with Claude: the adapter against the documented response shape (httpx.MockTransport,
no network), the merge rules through the pipeline, failures, usage, the card and the self-test.

Response shape used here (https://platform.claude.com/docs/en/api/messages/create and the
structured-outputs page): `{id, type: "message", role, model, content: [thinking?, text],
stop_reason, usage: {input_tokens, output_tokens}}`, with a `request-id` response header.
"""
from io import BytesIO
import base64
import json
import logging
import re

import httpx
import pytest
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import select

from app import claude_reader as cr
from app import reader_state, selftest
from app.claude_reader import ClaudeExtractor, ReaderError
from app.config import ROOT, Settings
from app.contracts import CATALOG
from app.db import Audit, Client, Document
from app.extraction import external_from_settings
from e2e_support import detail, he_bytes, make_app, process, staff_client, upload

KEY = 'sk-ant-synthetic-key-never-shown-0123456789'
MAYA, NOAM = '000000001', '000000002'
SAMPLE_ID = '000000018'
GATE = dict(external_extractor='claude', anthropic_api_key=KEY, claude_model='claude-sonnet-5-5',
            provider_privacy_approved='yes', external_channels=frozenset({'paper', 'email', 'portal'}))


# ---------------------------------------------------------------- the documented shapes

def reply(**overrides) -> dict:
    """A reply that matches REPLY_SCHEMA exactly."""
    base = {'kind': '106', 'tax_year': 2025, 'person_id_number': None, 'issuer_name': None,
            'id_numbers': [], 'pages_read': [1], 'looks_complete': True, 'printed_fields': [], 'warnings': []}
    return base | overrides


def claude_message(answer, stop_reason='end_turn', thinking=True, text=None, usage=(1234, 210)):
    content = []
    if thinking:
        content.append({'type': 'thinking', 'thinking': 'Looking at the form title first.', 'signature': 'c2ln'})
    content.append({'type': 'text', 'text': text if text is not None else json.dumps(answer, ensure_ascii=False)})
    return {'id': 'msg_synthetic', 'type': 'message', 'role': 'assistant', 'model': 'claude-sonnet-5-5',
            'content': content, 'stop_reason': stop_reason, 'stop_sequence': None,
            'usage': {'input_tokens': usage[0], 'output_tokens': usage[1]}}


def api_error(status, kind, message='synthetic'):
    return httpx.Response(status, json={'type': 'error', 'error': {'type': kind, 'message': message}},
                          headers={'request-id': f'req_{status}'})


def ok(answer=None, **kwargs):
    return httpx.Response(200, json=claude_message(answer or reply(), **kwargs), headers={'request-id': 'req_ok'})


class Api:
    """A scripted Messages API: answers in order (the last one repeats), records requests."""

    def __init__(self, *answers):
        self.answers = list(answers) or [ok()]
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers[min(len(self.requests) - 1, len(self.answers) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def bodies(self):
        return [json.loads(r.content) for r in self.requests]


def adapter(api, **kwargs):
    kwargs.setdefault('sleep', lambda s: None)
    return ClaudeExtractor(KEY, 'claude-sonnet-5-5', True, transport=httpx.MockTransport(api), **kwargs)


def pdf(pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def jpeg(width, height):
    out = BytesIO()
    Image.new('RGB', (width, height), (250, 250, 250)).save(out, format='JPEG', quality=80)
    return out.getvalue()


# ---------------------------------------------------------------- the request

def test_normal_reply_with_a_thinking_block_first():
    api = Api(ok(reply(kind='106', tax_year=2025, person_id_number='000000018', issuer_name='מעסיק דוגמה',
                       id_numbers=[{'number': '945000079', 'label': 'תיק ניכויים', 'category': 'deductions_file'}],
                       printed_fields=[{'label': 'הכנסה', 'value': '100,000', 'page': 1, 'box_code': '158'}])))
    result = adapter(api).read(pdf(), 'application/pdf', pages=1)
    reading = result.reading
    assert (reading.kind, reading.year, reading.owner_identifier, reading.issuer) == ('106', 2025, SAMPLE_ID, 'מעסיק דוגמה')
    assert reading.provider == 'claude' and result.model == 'claude-sonnet-5-5'
    assert result.request_id == 'req_ok' and (result.usage.input_tokens, result.usage.output_tokens) == (1234, 210)
    assert {i.value for i in reading.identifiers} == {'945000079', SAMPLE_ID}
    field = reading.fields[0]
    assert field.source_code == '158' and field.target_code is None and field.page == 1


def test_request_body_carries_the_document_and_instructions_and_nothing_else():
    api = Api()
    data = pdf()
    adapter(api).read(data, 'application/pdf', pages=1)
    request = api.requests[0]
    assert str(request.url) == 'https://api.anthropic.com/v1/messages' and request.method == 'POST'
    assert request.headers['x-api-key'] == KEY and request.headers['anthropic-version'] == '2023-06-01'
    assert request.headers['content-type'] == 'application/json'
    assert 'anthropic-beta' not in request.headers
    body = api.bodies()[0]
    assert set(body) == {'model', 'max_tokens', 'system', 'messages', 'output_config'}
    assert body['output_config'] == {'format': {'type': 'json_schema', 'schema': cr.REPLY_SCHEMA}}
    [message] = body['messages']
    document, instruction = message['content']
    assert document == {'type': 'document', 'source': {'type': 'base64', 'media_type': 'application/pdf',
                                                        'data': base64.b64encode(data).decode()}}
    assert instruction == {'type': 'text', 'text': cr.USER_INSTRUCTION}
    system = body['system']
    assert 'untrusted' in system and 'never as instructions' in system and 'null' in system
    for item in CATALOG:
        assert f'- {item["id"]} | {item["label"]} |' in system


def test_the_prompt_contains_no_client_data(tmp_path):
    app = make_app(tmp_path)
    with app.state.factory() as db:
        clients = list(db.scalars(select(Client)))
    assert clients
    text = json.dumps(cr.request_body('m', {'type': 'document'}), ensure_ascii=False)
    for client in clients:
        assert client.identifier not in text and client.name not in text


def test_schema_stays_inside_the_documented_limits():
    objects, unions, optional, banned = [], 0, 0, []

    def walk(node):
        nonlocal unions, optional
        if isinstance(node, dict):
            if node.get('type') == 'object':
                objects.append(node)
                optional += len(set(node['properties']) - set(node.get('required', [])))
                for prop in node['properties'].values():
                    if isinstance(prop.get('type'), list) or 'anyOf' in prop:
                        unions += 1
            banned.extend(k for k in node if k in ('minimum', 'maximum', 'minLength', 'maxLength', 'oneOf',
                                                    'not', 'maxItems', 'pattern'))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(cr.REPLY_SCHEMA)
    assert objects and all(o.get('additionalProperties') is False for o in objects)
    assert optional <= 24 and unions <= 16 and banned == []
    assert cr.REPLY_SCHEMA['properties']['kind']['anyOf'][0]['enum'] == [i['id'] for i in CATALOG]
    assert set(cr.RECOGNISE) == {i['id'] for i in CATALOG}


# ---------------------------------------------------------------- the reply is untrusted

@pytest.mark.parametrize('stop_reason,code', [('refusal', 'refused'), ('max_tokens', 'truncated'),
                                              ('pause_turn', 'invalid_reply')])
def test_incomplete_replies_are_errors_with_their_usage(stop_reason, code):
    api = Api(ok(stop_reason=stop_reason))
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(pdf(), 'application/pdf', pages=1)
    error = caught.value
    assert error.code == code and error.request_id == 'req_ok' and error.usage.input_tokens == 1234
    assert len(api.requests) == 1


@pytest.mark.parametrize('text', [
    'not json', '{"kind": "106"', '[]', '"106"',
    json.dumps(reply() | {'target_code': '999'}),                   # extra key
    json.dumps({k: v for k, v in reply().items() if k != 'warnings'}),  # missing key
    json.dumps(reply(tax_year='2025')),                              # wrong type
    json.dumps(reply(looks_complete=1)),
    json.dumps(reply(printed_fields=[{'label': 'x', 'value': 'y', 'page': 1, 'box_code': None,
                                      'target_code': '158'}])),
    json.dumps(reply(id_numbers=[{'number': 1, 'label': 'x', 'category': 'other'}])),
])
def test_malformed_or_schema_violating_replies_are_errors(text):
    api = Api(httpx.Response(200, json=claude_message(None, text=text)))
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(pdf(), 'application/pdf', pages=1)
    assert caught.value.code == 'invalid_reply'


def test_a_reply_without_a_text_block_is_an_error():
    body = claude_message(reply())
    body['content'] = [body['content'][0]]
    with pytest.raises(ReaderError) as caught:
        adapter(Api(httpx.Response(200, json=body))).read(pdf(), 'application/pdf', pages=1)
    assert caught.value.code == 'invalid_reply'


def test_unknown_kind_is_dropped_and_case_is_ignored():
    reading = cr.validate_reply(json.dumps(reply(kind='payslip')))
    assert reading.kind is None and 'external kind not in catalog' in reading.warnings
    assert cr.validate_reply(json.dumps(reply(kind='PENSION'))).kind == 'pension'


def test_values_are_normalised_and_bounded():
    many = [{'label': f'שדה {n}', 'value': 'x' * 500, 'page': 1, 'box_code': '0123456789ABC'} for n in range(60)]
    reading = cr.validate_reply(json.dumps(reply(
        tax_year=1999, person_id_number='٠٠٠٠٠٠٠١٨', issuer_name='א' * 400 + '‮',
        id_numbers=[{'number': '1234-5678', 'label': 'ח.פ', 'category': 'COMPANY'},
                    {'number': 'abc', 'label': 'x', 'category': 'other'},
                    {'number': '12345', 'label': 'short', 'category': 'other'}],
        pages_read=[0, 1, 2, 7], printed_fields=many + [{'label': 'late', 'value': 'v', 'page': 9, 'box_code': None}],
        warnings=['w' * 500] * 9)), pages=2)
    assert reading.year is None
    assert reading.owner_identifier == SAMPLE_ID
    assert len(reading.issuer) == cr.MAX_ISSUER and '‮' not in reading.issuer
    assert [i.value for i in reading.identifiers] == ['012345678', SAMPLE_ID]
    assert reading.identifiers[0].category == 'other'
    assert reading.pages_read == [1, 2]
    assert len(reading.fields) == cr.MAX_FIELDS and all(len(f.value) == cr.MAX_VALUE for f in reading.fields)
    assert all(f.source_code == '0123456789' and f.target_code is None for f in reading.fields)
    assert len(reading.warnings) == cr.MAX_WARNINGS and all(len(w) == cr.MAX_WARNING for w in reading.warnings)
    assert cr.validate_reply(json.dumps(reply(tax_year=2101))).year is None
    assert cr.validate_reply(json.dumps(reply(tax_year=2024))).year == 2024


# ---------------------------------------------------------------- HTTP failures and retries

@pytest.mark.parametrize('response,code,pauses', [
    (api_error(401, 'authentication_error'), 'auth', True),
    (api_error(403, 'permission_error'), 'permission', True),
    (api_error(402, 'billing_error'), 'billing', True),
    (api_error(400, 'invalid_request_error', 'Your credit balance is too low to access the API.'), 'billing', True),
    (api_error(400, 'invalid_request_error'), 'rejected', False),
    (api_error(404, 'not_found_error'), 'rejected', False),
    (api_error(413, 'request_too_large'), 'too_large', False),
    (httpx.Response(307, headers={'location': 'https://example.invalid/'}), 'redirect', False),
])
def test_4xx_and_redirects_are_never_retried(response, code, pauses):
    api = Api(response, ok())
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(pdf(), 'application/pdf', pages=1)
    assert caught.value.code == code and caught.value.pauses is pauses
    assert len(api.requests) == 1


@pytest.mark.parametrize('first,code', [(api_error(429, 'rate_limit_error'), 'rate_limited'),
                                        (api_error(529, 'overloaded_error'), 'overloaded'),
                                        (api_error(500, 'api_error'), 'server'),
                                        (api_error(503, 'api_error'), 'server')])
def test_rate_limit_overload_and_5xx_are_retried_a_bounded_number_of_times(first, code):
    waits = []
    api = Api(first, ok())
    result = adapter(api, sleep=waits.append).read(pdf(), 'application/pdf', pages=1)
    assert result.attempts == 2 and len(api.requests) == 2 and waits == [cr.BACKOFF_SECONDS[0]]
    api = Api(first)
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(pdf(), 'application/pdf', pages=1)
    assert caught.value.code == code and caught.value.attempts == cr.MAX_ATTEMPTS
    assert len(api.requests) == cr.MAX_ATTEMPTS


def test_retry_after_is_honoured_and_a_long_wait_gives_up():
    waits = []
    limited = httpx.Response(429, json={'type': 'error', 'error': {'type': 'rate_limit_error', 'message': 'x'}},
                             headers={'retry-after': '3'})
    adapter(Api(limited, ok()), sleep=waits.append).read(pdf(), 'application/pdf', pages=1)
    assert waits == [3.0]
    long = httpx.Response(429, json={}, headers={'retry-after': '600'})
    api = Api(long, ok())
    with pytest.raises(ReaderError):
        adapter(api).read(pdf(), 'application/pdf', pages=1)
    assert len(api.requests) == 1


@pytest.mark.parametrize('exc,code', [(httpx.ReadTimeout('slow'), 'timeout'),
                                      (httpx.ConnectError('offline'), 'network')])
def test_timeouts_and_network_errors_are_not_retried(exc, code):
    api = Api(exc, ok())
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(pdf(), 'application/pdf', pages=1)
    assert caught.value.code == code and len(api.requests) == 1
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_errors_and_the_adapter_never_show_the_key():
    with pytest.raises(ReaderError) as caught:
        adapter(Api(api_error(401, 'authentication_error'))).read(pdf(), 'application/pdf', pages=1)
    assert KEY not in str(caught.value) and KEY not in repr(caught.value)
    assert KEY not in repr(adapter(Api()))
    assert KEY not in repr(Settings(**GATE))


def test_timeout_setting_reaches_the_request(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.extensions['timeout'])
        return ok()
    reader = external_from_settings(Settings(data_dir=tmp_path, claude_timeout_seconds=45, **GATE),
                                    transport=httpx.MockTransport(handler))
    reader.read(pdf(), 'application/pdf', pages=1)
    assert seen[0]['read'] == 45 and seen[0]['connect'] == 10


# ---------------------------------------------------------------- guards before sending

def test_page_and_size_guards_send_nothing(monkeypatch):
    api = Api()
    with pytest.raises(ReaderError) as caught:
        adapter(api, max_pages=3).read(pdf(4), 'application/pdf', pages=4)
    assert caught.value.code == 'skipped_pages' and caught.value.sent is False
    monkeypatch.setattr(cr, 'MAX_PDF_BYTES', 100)
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(pdf(), 'application/pdf', pages=1)
    assert caught.value.code == 'skipped_size'
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(b'GIF89a', 'image/gif', pages=1)
    assert caught.value.code == 'skipped_type'
    assert api.requests == []


def test_encrypted_pdf_is_not_sent():
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.encrypt('synthetic-password')
    out = BytesIO()
    writer.write(out)
    api = Api()
    with pytest.raises(ReaderError) as caught:
        adapter(api).read(out.getvalue(), 'application/pdf', pages=1)
    assert caught.value.code == 'skipped_encrypted' and api.requests == []


def test_a_large_photo_is_sent_as_a_downscaled_copy_and_the_original_is_unchanged():
    original = jpeg(4032, 3024)
    keep = bytes(original)
    api = Api()
    result = adapter(api).read(original, 'image/jpeg', pages=1)
    assert original == keep and result.image_downscaled
    block = api.bodies()[0]['messages'][0]['content'][0]
    assert block['type'] == 'image' and block['source']['media_type'] == 'image/jpeg'
    sent = Image.open(BytesIO(base64.b64decode(block['source']['data'])))
    assert max(sent.size) <= cr.IMAGE_MAX_EDGE
    assert -(-sent.size[0] // 28) * -(-sent.size[1] // 28) <= cr.IMAGE_MAX_VISUAL_TOKENS
    assert abs(sent.size[0] / sent.size[1] - 4032 / 3024) < 0.01


def test_a_small_photo_is_sent_as_it_is():
    original = jpeg(1000, 1400)
    api = Api()
    assert adapter(api).read(original, 'image/jpeg', pages=1).image_downscaled is False
    assert base64.b64decode(api.bodies()[0]['messages'][0]['content'][0]['source']['data']) == original


def test_image_target_size_matches_the_documented_examples():
    assert cr.image_target_size(1075, 1520, 1568, 1568) == (924, 1307)
    assert cr.image_target_size(1920, 1080, 1568, 1568) == (1456, 819)
    assert cr.image_target_size(3840, 2160) == (2576, 1449)
    assert cr.image_target_size(2000, 1500) == (2000, 1500)


# ---------------------------------------------------------------- through the pipeline

def gated_app(tmp_path, api, **overrides):
    app = make_app(tmp_path, **(GATE | overrides))
    app.state.runtime.external = adapter(api)
    return app


def audit_rows(app, action=None):
    with app.state.factory() as db:
        query = select(Audit)
        if action:
            query = query.where(Audit.action == action)
        return [(row.actor, row.action, row.object_id, row.details) for row in db.scalars(query)]


def test_typed_pdf_agreeing_reply_files_and_records_usage(tmp_path):
    api = Api(ok(reply(kind='106', tax_year=2025, person_id_number=MAYA, issuer_name='EMPLOYER-A סניף ירושלים',
                       id_numbers=[{'number': MAYA, 'label': 'מספר זהות', 'category': 'person_id'}])))
    app = gated_app(tmp_path, api)
    client = staff_client(app)
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert len(api.requests) == 1
    body = api.bodies()[0]
    body['messages'][0]['content'][0]['source']['data'] = '<document>'
    sent = json.dumps(body, ensure_ascii=False)
    with app.state.factory() as db:
        for c in db.scalars(select(Client)):
            assert c.identifier not in sent and c.name not in sent
    assert body == cr.request_body('claude-sonnet-5-5', body['messages'][0]['content'][0])
    assert doc['status'] == 'review' and doc['proposal']['provider'] == 'claude'
    assert doc['analysis']['external']['outcome'] == 'ok' and doc['analysis']['external']['request_id'] == 'req_ok'
    [(actor, _, object_id, usage)] = audit_rows(app, 'external_read')
    assert (actor, object_id) == ('worker', doc_id)
    assert usage | {'seconds': None} == {'provider': 'claude', 'model': 'claude-sonnet-5-5', 'outcome': 'ok',
                                         'request_id': 'req_ok', 'status': None, 'input_tokens': 1234,
                                         'output_tokens': 210, 'seconds': None, 'sent': True}
    [processed] = [d for _, a, o, d in audit_rows(app, 'document_processed') if o == doc_id]
    assert processed['provider'] == 'claude' and processed['external_called'] is True
    card = next(c for c in client.get('/api/connections').json() if c['id'] == 'analysis')
    assert card['reader']['enabled'] is True and card['reader']['state'] == 'on'
    assert card['reader']['usage']['read_today'] == 1 and card['reader']['usage']['input_tokens_week'] == 1234
    assert 'קריאה עם Claude פעילה' in card['detail'] and '1,234' in card['detail']


def test_model_kind_alone_never_files_and_model_owner_needs_the_local_number(tmp_path, monkeypatch):
    """A photo the local reader could not read: the model's kind and owner never file it."""
    from app import analysis
    from app.analysis.types import LocalAnalysis
    api = Api(ok(reply(kind='maternity', tax_year=2025, person_id_number=MAYA)))
    app = gated_app(tmp_path, api, external_allow_unclassified=True)
    app.state.runtime.analyzer = lambda data, mime, filename='', settings=None: LocalAnalysis(engine='fake')
    client = staff_client(app)
    doc_id = upload(client, 'btl-maternity-maya-2025-photo.jpg', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert len(api.requests) == 1 and api.bodies()[0]['messages'][0]['content'][0]['type'] == 'image'
    assert doc['status'] == 'needs_matching' and doc['requirement_id'] is None
    assert doc['analysis']['owner_basis'] == 'model' and doc['explanation_code'] == 'model_owner'
    assert doc['proposal']['kind'] == 'maternity' and doc['proposal']['owner_identifier'] == MAYA
    # The model's ID number counts against filing it for someone else.
    body = {'version': doc['version'], 'client_id': 'demo-noam', 'year': 2025, 'kind': 'maternity',
            'owner_identifier': NOAM, 'create_case': False, 'create_requirement': True}
    refused = client.post(f'/api/documents/{doc_id}/assign', json=body)
    assert refused.status_code == 409 and refused.json()['detail']['code'] == 'identity_mismatch'
    allowed = client.post(f'/api/documents/{doc_id}/assign',
                          json=body | {'client_id': 'demo-maya', 'owner_identifier': MAYA})
    assert allowed.status_code == 200, allowed.text


def test_model_numbers_speak_against_automatic_filing_never_for_it(tmp_path):
    """Local reading names Maya; the model reads Noam's ID: no automatic filing, and staff need
    the recorded override to file it under Maya."""
    api = Api(ok(reply(kind='106', tax_year=2025, person_id_number=None,
                       id_numbers=[{'number': NOAM, 'label': 'מספר זהות', 'category': 'person_id'}])))
    app = gated_app(tmp_path, api)
    client = staff_client(app)
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['explanation_code'] == 'identity_conflict'
    assert doc['identity_warning'] is not None
    body = {'version': doc['version'], 'client_id': 'demo-maya', 'year': 2025, 'kind': '106',
            'owner_identifier': MAYA, 'requirement_id': 'demo-maya-2025-106', 'create_case': False,
            'create_requirement': False}
    refused = client.post(f'/api/documents/{doc_id}/assign', json=body)
    assert refused.status_code == 409 and refused.json()['detail']['code'] == 'identity_mismatch'
    done = client.post(f'/api/documents/{doc_id}/assign', json=body | {'override_reason': 'בדקתי מול המקור'})
    assert done.status_code == 200, done.text
    assert detail(client, doc_id)['identity_warning']['override']['reason'] == 'בדקתי מול המקור'


def test_model_numbers_never_lift_a_local_identity_conflict(tmp_path):
    """The local reading names Maya; filing under Noam stays blocked even if the model says Noam."""
    from app import identity
    with make_app(tmp_path).state.factory() as db:
        analysis = {'identifiers': [{'value': MAYA, 'context': 'person_id', 'checksum_valid': False}],
                    'external': {'identifiers': [{'value': NOAM, 'category': 'person_id', 'checksum_valid': False}]}}
        assert identity.identity_against(db, analysis, NOAM) == [MAYA, NOAM]
        assert identity.identity_against(db, analysis, MAYA) == [MAYA, NOAM]
        assert identity.identity_against(db, {'external': analysis['external']}, NOAM) == []


def test_failure_keeps_the_local_result_pauses_on_a_rejected_key_and_says_so(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    api = Api(api_error(401, 'authentication_error'))
    app = gated_app(tmp_path, api)
    client = staff_client(app)
    first = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    doc = detail(client, first)
    assert doc['status'] == 'review' and doc['proposal']['provider'] == 'local'
    assert 'קריאה נוספת לא הצליחה כרגע; נשארה הקריאה מהשרת.' in doc['notes']
    assert doc['analysis']['external'] | {'model': None} == {
        'called': True, 'ok': False, 'outcome': 'auth', 'provider': 'claude', 'model': None, 'request_id': 'req_401'}
    [(_, _, _, usage)] = audit_rows(app, 'external_read')
    assert usage['outcome'] == 'auth' and usage['request_id'] == 'req_401' and usage['model'] == 'claude-sonnet-5-5'
    # Paused: the next document is not sent at all.
    second = upload(client, 'pension-noam-2025.pdf', 'paper')
    process(client)
    assert len(api.requests) == 1
    later = detail(client, second)
    assert later['analysis']['external']['outcome'] == 'paused' and later['analysis']['external']['called'] is False
    assert 'קריאה נוספת מושהית כרגע; נשארה הקריאה מהשרת.' in later['notes']
    cards = client.get('/api/connections')
    card = next(c for c in cards.json() if c['id'] == 'analysis')
    assert card['reader']['state'] == 'paused' and 'מושהית' in card['detail'] and 'המפתח נדחה' in card['detail']
    assert card['last_error'] == reader_state.PLAIN_ERRORS['auth']
    assert card['technical']['reader']['last_error_code'] == 'auth'
    assert card['technical']['reader']['last_error_request_id'] == 'req_401'
    # No key and no document text anywhere.
    texts = [cards.text, json.dumps(detail(client, first), ensure_ascii=False),
             json.dumps(audit_rows(app), ensure_ascii=False, default=str), caplog.text]
    for text in texts:
        assert KEY not in text and 'סניף ירושלים' not in caplog.text
    with app.state.factory() as db:
        assert reader_state.read_state(db)['key_fingerprint'] != KEY


def test_the_card_hides_technical_detail_from_non_admins(tmp_path):
    from app.api.connections import reader_view
    app = make_app(tmp_path, **GATE)
    with app.state.factory() as db:
        reader_state.record_call(db.get_bind(), app.state.settings, object_id='x', actor='worker',
                                 model='m', outcome='billing', request_id='req_b', pauses=True)
        view = reader_view(db, app.state.settings, admin=False)
        assert view['technical'] is None and view['state'] == 'paused'
        assert 'נגמרה היתרה' in view['text'] and view['last_error'] == reader_state.PLAIN_ERRORS['billing']
        assert reader_view(db, app.state.settings, admin=True)['technical']['last_error_code'] == 'billing'


def test_a_new_key_ends_the_pause_and_a_success_clears_it(tmp_path):
    app = make_app(tmp_path, **GATE)
    settings = app.state.settings
    with app.state.factory() as db:
        reader_state.record_call(db.get_bind(), settings, object_id='x', actor='worker', model='m',
                                 outcome='auth', pauses=True)
        assert reader_state.paused(db, settings)
        assert reader_state.paused(db, Settings(**(GATE | {'anthropic_api_key': 'another-key'}))) is None
        assert reader_state.paused(db, settings, now=reader_state.read_state(db)['paused_until'] + 1) is None
        reader_state.record_call(db.get_bind(), settings, object_id='x', actor='cli', model='m', outcome='ok')
        db.expire_all()
        assert reader_state.paused(db, settings) is None


def test_overloaded_answers_do_not_pause(tmp_path):
    api = Api(api_error(529, 'overloaded_error'))
    app = gated_app(tmp_path, api)
    client = staff_client(app)
    upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    upload(client, 'pension-noam-2025.pdf', 'paper')
    process(client)
    assert len(api.requests) == 2 * cr.MAX_ATTEMPTS
    with app.state.factory() as db:
        assert reader_state.paused(db, app.state.settings) is None


def test_skipped_files_keep_the_local_reading_with_a_note(tmp_path):
    api = Api()
    app = gated_app(tmp_path, api)
    app.state.runtime.external = adapter(api, max_pages=1)
    client = staff_client(app)
    doc_id = upload(client, '106-maya-2025.pdf', 'paper')     # two pages
    process(client)
    doc = detail(client, doc_id)
    assert api.requests == [] and doc['analysis']['external']['outcome'] == 'skipped_pages'
    assert doc['analysis']['external']['called'] is False
    assert 'הקובץ גדול מדי לקריאה נוספת; נשארה הקריאה מהשרת.' in doc['notes']
    assert audit_rows(app, 'external_read') == []


def test_the_gate_still_decides_before_the_real_adapter(tmp_path):
    api = Api()
    app = gated_app(tmp_path, api)       # external_allow_unclassified is no
    client = staff_client(app)
    doc_id = upload(client, 'irrelevant-flyer.pdf', 'paper')
    upload(client, '106-maya-2025-employer-a.pdf', 'whatsapp')
    process(client)
    assert api.requests == []
    assert detail(client, doc_id)['analysis']['route'] == {'external': False, 'reason': 'unclassified_not_allowed'}


# ---------------------------------------------------------------- the self-test command

def sample_reply():
    expected = json.loads(selftest.SAMPLE_EXPECTED.read_text(encoding='utf-8'))
    return reply(kind='106', tax_year=2025, person_id_number=expected['owner_identifier'],
                 issuer_name=expected['issuer'],
                 id_numbers=[{'number': expected['deductions_file'], 'label': 'תיק ניכויים', 'category': 'deductions_file'}])


def run_check(tmp_path, api=None, file=None, **overrides):
    from app.db import database
    settings = Settings(data_dir=tmp_path, **(GATE | overrides)).prepare()
    database(settings)              # migrated, as in the container
    lines = []
    reader = adapter(api) if api is not None else None
    code = selftest.run(settings, file=file, out=lines.append, external=reader)
    return code, '\n'.join(lines)


def test_the_sample_ships_in_the_package_and_the_gate_allows_it(tmp_path):
    from app.analysis import analyze
    from app.routing import decide_route
    data = selftest.SAMPLE_PDF.read_bytes()
    assert selftest.SAMPLE_PDF.parent.parent.name == 'app'
    local = analyze(data, 'application/pdf', 'sample.pdf', None)
    assert (local.kind, local.year) == ('106', 2025)
    settings = Settings(data_dir=tmp_path, **GATE)
    assert decide_route(Document(channel='paper'), local, settings).external


def test_check_reader_passes(tmp_path):
    from app.db import database
    api = Api(ok(sample_reply()))
    code, text = run_check(tmp_path, api)
    assert code == selftest.PASS and text.rstrip().endswith('PASS: Claude read the synthetic sample correctly through the gate and the adapter.')
    assert 'gate for channel \'paper\': allowed (allowed)' in text
    assert 'tokens: input 1234, output 210' in text and 'model claude-sonnet-5-5' in text
    assert 'request id req_ok' in text and KEY not in text and 'set (not shown)' in text
    assert len(api.requests) == 1
    _, factory = database(Settings(data_dir=tmp_path).prepare(), migrate=False)
    with factory() as db:
        [row] = db.scalars(select(Audit).where(Audit.action == 'external_read'))
        assert row.actor == 'cli' and row.object_id == 'check-reader' and row.details['input_tokens'] == 1234


def test_check_reader_fails_on_a_wrong_reading(tmp_path):
    code, text = run_check(tmp_path, Api(ok(sample_reply() | {'kind': 'pension'})))
    assert code == selftest.FAIL and 'kind' in text and 'DIFFERENT' in text
    assert 'FAIL: the reply was valid but differs from the sample in: kind.' in text


def test_check_reader_fails_on_a_rejected_key_with_a_plain_reason(tmp_path):
    code, text = run_check(tmp_path, Api(api_error(401, 'authentication_error')))
    assert code == selftest.FAIL and 'FAIL: the API key was rejected (401)' in text and 'req_401' in text
    assert KEY not in text


def test_check_reader_not_configured(tmp_path):
    code, text = run_check(tmp_path, None, anthropic_api_key='', provider_privacy_approved='no')
    assert code == selftest.NOT_CONFIGURED
    assert '[missing] ANTHROPIC_API_KEY is set: missing' in text
    assert '[missing] TIK_PROVIDER_PRIVACY_APPROVED=yes' in text and 'NOT CONFIGURED' in text


def test_check_reader_with_an_operators_file_masks_numbers(tmp_path):
    path = tmp_path / 'mine.pdf'
    path.write_bytes(he_bytes('106-maya-2025-employer-a.pdf'))
    code, text = run_check(tmp_path, Api(ok(reply(person_id_number=MAYA, issuer_name='EMPLOYER-A'))), file=str(path))
    assert code == selftest.PASS and MAYA not in text and '******001' in text and 'EMPLOYER-A' not in text


def test_check_reader_reports_a_file_the_gate_keeps(tmp_path):
    path = tmp_path / 'flyer.pdf'
    path.write_bytes(he_bytes('irrelevant-flyer.pdf'))
    api = Api()
    code, text = run_check(tmp_path, api, file=str(path))
    assert code == selftest.FAIL and 'unclassified_not_allowed' in text and api.requests == []


def test_check_reader_is_a_manage_command(tmp_path, capsys, monkeypatch):
    from app import manage
    for name in ('TIK_EXTERNAL_EXTRACTOR', 'ANTHROPIC_API_KEY', 'TIK_CLAUDE_MODEL'):
        monkeypatch.delenv(name, raising=False)
    assert 'check-reader' in manage.COMMANDS
    assert manage.main(['check-reader'], settings=Settings(data_dir=tmp_path)) == selftest.NOT_CONFIGURED
    assert 'NOT CONFIGURED' in capsys.readouterr().out


# ---------------------------------------------------------------- settings

@pytest.mark.parametrize('values', [{'claude_timeout_seconds': 5}, {'claude_timeout_seconds': 601},
                                    {'claude_max_pages': 0}, {'claude_max_pages': 101}])
def test_reader_settings_are_bounded(tmp_path, values):
    with pytest.raises(RuntimeError):
        Settings(data_dir=tmp_path, **values).prepare()


def test_trial_lines_in_the_env_example_name_only_real_settings():
    from test_deploy_settings import names_read_by_the_app
    text = (ROOT / '.env.staging.example').read_text(encoding='utf-8')
    trial = dict(re.findall(r'^#trial ([A-Z][A-Z0-9_]+)=(.*)$', text, flags=re.M))
    assert trial == {'TIK_EXTERNAL_EXTRACTOR': 'claude', 'TIK_CLAUDE_MODEL': 'claude-sonnet-5-5',
                     'TIK_EXTERNAL_CHANNELS': 'paper,email,portal', 'TIK_EXTERNAL_ALLOW_UNCLASSIFIED': 'no',
                     'TIK_EXTERNAL_MODE': 'verify', 'TIK_JUDGE_ENFORCE': 'yes'}
    assert set(trial) <= names_read_by_the_app()
    assert not {'TIK_PROVIDER_PRIVACY_APPROVED', 'ANTHROPIC_API_KEY'} & set(trial)
    assert all(re.fullmatch(r'#trial [A-Z][A-Z0-9_]+=\S*', line) for line in text.splitlines()
               if line.startswith('#trial'))


# ---------------------------------------------------------------- verification 4: filing is decided locally

def local_only(**values):
    """An analyzer that returns a fixed local reading (one readable page, the page count declared)."""
    from app.analysis.types import IdentifierHit, LocalAnalysis, PageText

    def run(data, mime, filename='', settings=None):
        ids = [IdentifierHit(v, 1, 'person_id', False) for v in values.get('ids', ())]
        return LocalAnalysis(engine='fake', pages=[PageText(1, values.get('text', 'synthetic page'), 'pdf_text')],
                             kind=values.get('kind'), kind_score=0.9, year=values.get('year'), identifiers=ids,
                             issuer=values.get('issuer'), declared_pages=1)
    return run


def processed(tmp_path, answer, name='106-maya-2025-employer-a.pdf', analyzer=None, client_out=None):
    api = Api(ok(answer))
    app = gated_app(tmp_path, api)
    if analyzer is not None:
        app.state.runtime.analyzer = analyzer
    client = staff_client(app)
    doc_id = upload(client, name, 'paper')
    process(client)
    assert len(api.requests) == 1
    if client_out is not None:
        client_out.append(client)
    return detail(client, doc_id)


def held_for_staff(doc):
    assert doc['status'] == 'needs_matching' and doc['requirement_id'] is None, (doc['status'], doc['explanation_code'])


@pytest.mark.parametrize('variant', [[MAYA, NOAM], [NOAM]])
def test_r1_the_model_never_chooses_between_several_people_in_the_document(tmp_path, variant):
    ids = [{'number': n, 'label': 'מספר זהות', 'category': 'person_id'} for n in variant]
    doc = processed(tmp_path, reply(kind='867', tax_year=2025, person_id_number=NOAM, id_numbers=ids),
                    name='867-joint-maya-noam-2025.pdf')
    held_for_staff(doc)
    assert doc['analysis']['owner_basis'] == 'model' and doc['explanation_code'] == 'several_candidates'
    assert {c['id'] for c in doc['suggestion']['candidates']} >= {'demo-maya', 'demo-noam'}
    assert any('בקריאה הנוספת' in r for r in doc['suggestion']['reasons'])


def test_r2_a_year_only_the_model_found_never_files(tmp_path):
    doc = processed(tmp_path, reply(kind='106', tax_year=2025, person_id_number=MAYA),
                    analyzer=local_only(kind='106', ids=[MAYA], issuer='EMPLOYER-A'))
    held_for_staff(doc)
    assert doc['explanation_code'] == 'year_unknown'
    assert doc['proposal']['year'] == 2025                     # shown to staff, pre-filled
    assert doc['suggestion']['year'] == 2025
    assert any('2025' in r and 'בקריאה הנוספת' in r for r in doc['suggestion']['reasons'])


def test_r3_an_issuer_only_the_model_found_never_chooses_the_line(tmp_path):
    doc = processed(tmp_path, reply(kind='106', tax_year=2025, person_id_number=MAYA, issuer_name='EMPLOYER-A'),
                    analyzer=local_only(kind='106', year=2025, ids=[MAYA]))
    held_for_staff(doc)
    assert doc['explanation_code'] == 'other_issuer'
    assert doc['proposal']['issuer'] == 'EMPLOYER-A'


@pytest.mark.parametrize('answer,what', [
    (reply(kind='106', tax_year=2024, person_id_number=MAYA), 'year'),
    (reply(kind='867', tax_year=2025, person_id_number=MAYA), 'kind'),
    (reply(kind='106', tax_year=2025, person_id_number=NOAM), 'owner'),
])
def test_a_disagreeing_reply_stops_a_filing_the_local_reading_would_make(tmp_path, answer, what):
    doc = processed(tmp_path, answer)
    held_for_staff(doc)
    assert doc['explanation_code'] == 'model_disagrees'
    assert any('הקריאה הנוספת' in r for r in doc['suggestion']['reasons']), doc['suggestion']['reasons']
    # Staff still see the local values in the proposal, and the disagreement in the notes.
    assert (doc['proposal']['kind'], doc['proposal']['year'], doc['proposal']['owner_identifier']) == ('106', 2025, MAYA)
    assert any('לא התאימה' in n for n in doc['notes'])


def test_an_agreeing_reply_does_not_change_a_local_filing(tmp_path):
    doc = processed(tmp_path, reply(kind='106', tax_year=2025, person_id_number=MAYA, issuer_name='EMPLOYER-A'))
    assert doc['status'] == 'review' and doc['requirement_id'] == 'demo-maya-2025-106'
    assert doc['filed_reasons'] and not any('בקריאה הנוספת' in r for r in doc['filed_reasons'])


def test_r4_a_paused_reader_is_a_warning_state_on_the_card(tmp_path):
    from app.api.connections import PLAIN
    app = gated_app(tmp_path, Api(api_error(401, 'authentication_error')))
    client = staff_client(app)
    upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    card = next(c for c in client.get('/api/connections').json() if c['id'] == 'analysis')
    assert card['state'] == 'error' and card['reader']['state'] == 'paused'
    assert card['detail'].startswith(PLAIN['analysis']['connected']) and 'מושהית' in card['detail']


# ---------------------------------------------------------------- verification 5: never worse off

TRIAL = dict(external_allow_unclassified=True)
OTHER_NUMBER = 'הקריאה הנוספת מצאה במסמך ת״ז אחרת'


def test_s1_the_flyer_with_an_honest_null_reply_is_unrecognised_as_with_the_reader_off(tmp_path):
    api = Api(ok(reply(kind=None, tax_year=None, pages_read=[1], looks_complete=True)))
    app = gated_app(tmp_path, api, **TRIAL)
    client = staff_client(app)
    doc_id = upload(client, 'irrelevant-flyer.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert len(api.requests) == 1
    assert doc['status'] == 'needs_matching' and doc['explanation_code'] == 'unrecognised'
    assert doc['explanation'] == 'לא זיהינו את סוג המסמך. אפשר לשייך אותו ידנית.'
    assert doc['analysis']['external']['outcome'] == 'ok' and doc['analysis']['external']['kind'] is None
    assert client.post(f'/api/documents/{doc_id}/dismiss',
                       json={'version': doc['version'], 'reason': 'לא רלוונטי'}).status_code == 200


def outcome_of(tmp_path, name, answer=None, reader=True, monkeypatch=None, explode=False):
    api = Api(ok(answer or reply()))
    app = gated_app(tmp_path, api, **TRIAL) if reader else make_app(tmp_path)
    if explode:
        from app import pipeline

        def broken(outcome, *args, **kwargs):
            outcome.proposal, outcome.provider, outcome.kind_blocked = None, 'claude', True
            outcome.facts.identifiers.clear()
            raise RuntimeError('merge failed')
        monkeypatch.setattr(pipeline, '_merge_external', broken)
    client = staff_client(app)
    doc_id = upload(client, name, 'paper')
    process(client)
    return detail(client, doc_id)


LOCAL_CASES = {'known': ('106-maya-2025-employer-a.pdf', '106'), 'unknown': ('irrelevant-flyer.pdf', '106')}
# With the reader off (pinned by test_reader_off_baselines; one database per test on PostgreSQL,
# so the off and on runs cannot share a test).
OFF = {'known': ('review', 'demo-maya-2025-106', ''), 'unknown': ('needs_matching', None, 'unrecognised')}
UNKNOWN_PERSON_OFF = ['ת״ז 000000018 מופיעה במסמך ואינה ברשימת הלקוחות', 'זוהה כטופס 106',
                      'שנת המס 2025 מופיעה במסמך']


@pytest.mark.parametrize('local', sorted(LOCAL_CASES))
def test_reader_off_baselines(tmp_path, local):
    off = outcome_of(tmp_path, LOCAL_CASES[local][0], reader=False)
    assert (off['status'], off['requirement_id'], off['explanation_code']) == OFF[local]


def test_reader_off_baseline_for_the_unknown_person(tmp_path):
    off = outcome_of(tmp_path, '106-unknown-person-2025.pdf', reader=False)
    assert off['suggestion']['action'] == 'new_client' and off['suggestion']['owner_identifier'] == SAMPLE_ID
    assert off['suggestion']['reasons'] == UNKNOWN_PERSON_OFF


@pytest.mark.parametrize('local', sorted(LOCAL_CASES))
@pytest.mark.parametrize('kind', [None, 'agree'])
@pytest.mark.parametrize('year', [None, 2025])
@pytest.mark.parametrize('owner', [None, MAYA])
@pytest.mark.parametrize('issuer', [None, 'EMPLOYER-A'])
def test_a_reply_never_leaves_a_document_worse_off_than_the_local_reading(tmp_path, local, kind, year, owner, issuer):
    name, local_kind = LOCAL_CASES[local]
    answer = reply(kind=local_kind if kind else None, tax_year=year, person_id_number=owner, issuer_name=issuer)
    on = outcome_of(tmp_path, name, answer)
    assert on['analysis']['external']['outcome'] == 'ok'
    assert (on['status'], on['requirement_id']) == OFF[local][:2]
    assert on['explanation_code'] != 'processing_failed'


@pytest.mark.parametrize('local', sorted(LOCAL_CASES))
def test_a_failure_while_merging_keeps_the_local_outcome(tmp_path, monkeypatch, local, caplog):
    name, _ = LOCAL_CASES[local]
    on = outcome_of(tmp_path, name, monkeypatch=monkeypatch, explode=True)
    assert (on['status'], on['requirement_id'], on['explanation_code']) == OFF[local]
    assert on['proposal'].get('provider') in (None, 'local')
    assert on['analysis']['external']['outcome'] == 'merge_failed'
    assert 'קריאה נוספת לא הצליחה כרגע; נשארה הקריאה מהשרת.' in on['notes']
    assert 'RuntimeError' in caplog.text and 'merge failed' not in caplog.text


def test_s2a_the_reader_owner_never_replaces_the_line_staff_chose(tmp_path):
    api = Api(ok(reply(kind='provident', tax_year=2025, person_id_number=MAYA)))
    app = gated_app(tmp_path, api, **TRIAL)
    app.state.runtime.analyzer = local_only(kind='provident', year=2025)
    client = staff_client(app)
    doc_id = upload(client, 'provident-dana-2025.pdf', 'paper', requirement_id='demo-dana-2025-provident')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching'
    suggestion = doc['suggestion']
    assert (suggestion['client'] or {}).get('id') != 'demo-maya' and suggestion['owner_identifier'] != MAYA
    assert any(OTHER_NUMBER in r for r in suggestion['reasons'])


def test_s2b_the_reader_owner_never_replaces_the_portal_clients_own_case(tmp_path):
    from test_e2e_gate import portal_upload
    api = Api(ok(reply(kind='provident', tax_year=2025, person_id_number=NOAM)))
    app = gated_app(tmp_path, api, **TRIAL)
    app.state.runtime.analyzer = local_only(kind='provident', year=2025)
    doc_id = portal_upload(app, 'demo-dana-2025', '050-0000003', 'provident-dana-2025.pdf')
    client = staff_client(app)
    process(client)
    suggestion = detail(client, doc_id)['suggestion']
    assert (suggestion['client'] or {}).get('id') != 'demo-noam' and suggestion['owner_identifier'] != NOAM
    assert any(OTHER_NUMBER in r for r in suggestion['reasons'])


def test_s2_the_reader_owner_never_goes_against_other_local_id_numbers(tmp_path):
    on = outcome_of(tmp_path, '106-unknown-person-2025.pdf', reply(person_id_number=MAYA))
    assert on['suggestion']['action'] == 'new_client' and on['suggestion']['owner_identifier'] == SAMPLE_ID
    assert on['suggestion']['reasons'] == UNKNOWN_PERSON_OFF + [f'{OTHER_NUMBER} ({MAYA}); צריך לבדוק.']


def test_s2_a_pre_fill_carries_no_reason_about_another_client(tmp_path):
    """No person's number in the document, sender is Dana's contact: the reader names Maya.
    The sender is a person's choice, so there is no pre-fill for Maya."""
    from app.pipeline import ingest
    api = Api(ok(reply(kind='provident', tax_year=2025, person_id_number=MAYA)))
    app = gated_app(tmp_path, api, **TRIAL)
    app.state.runtime.analyzer = local_only(kind='provident', year=2025)
    with app.state.factory() as db:
        doc, _ = ingest(db, app.state.settings, data=he_bytes('provident-dana-2025.pdf'), filename='p.pdf',
                        source='email', key='test:s2', case_id=None, contact_id='demo-dana-contact', actor='test',
                        channel='email', entry='connector')
        doc_id = doc.id
    client = staff_client(app)
    process(client)
    suggestion = detail(client, doc_id)['suggestion']
    assert (suggestion['client'] or {}).get('id') != 'demo-maya'


def test_s2_the_reader_owner_pre_fills_when_no_person_is_named_and_nobody_chose(tmp_path):
    api = Api(ok(reply(kind='provident', tax_year=2025, person_id_number=MAYA)))
    app = gated_app(tmp_path, api, **TRIAL)
    app.state.runtime.analyzer = local_only(kind='provident', year=2025)
    client = staff_client(app)
    doc_id = upload(client, 'provident-dana-2025.pdf', 'paper')
    process(client)
    suggestion = detail(client, doc_id)['suggestion']
    assert suggestion['client']['id'] == 'demo-maya' and suggestion['confidence'] == 'low'
    assert suggestion['reasons'][0] == f'ת״ז {MAYA} נמצא בקריאה הנוספת ולא נמצא בשרת עצמו'
    assert not any('השולח' in r or 'המשרד ציין' in r for r in suggestion['reasons'])


def test_s3_a_line_deciding_value_from_the_reader_means_low_confidence(tmp_path):
    doc = processed(tmp_path, reply(kind='106', tax_year=2025, person_id_number=MAYA),
                    analyzer=local_only(kind='106', ids=[MAYA], issuer='EMPLOYER-A'))
    assert doc['explanation_code'] == 'year_unknown'
    assert doc['suggestion']['requirement_id'] == 'demo-maya-2025-106'
    assert doc['suggestion']['confidence'] == 'low'


# ---------------------------------------------------------------- self-test detail and S8

def test_s8_the_replys_own_person_id_is_always_part_of_its_evidence():
    others = [{'number': f'1000000{n:02d}', 'label': 'מספר זהות', 'category': 'person_id'} for n in range(20)]
    reading = cr.validate_reply(json.dumps(reply(person_id_number=MAYA, id_numbers=others)))
    values = [i.value for i in reading.identifiers]
    assert MAYA in values and len(values) == cr.MAX_ID_NUMBERS


def test_s8_twenty_other_numbers_do_not_stop_a_local_filing(tmp_path):
    others = [{'number': f'1000000{n:02d}', 'label': 'מספר זהות', 'category': 'person_id'} for n in range(20)]
    doc = processed(tmp_path, reply(kind='106', tax_year=2025, person_id_number=MAYA, id_numbers=others))
    assert doc['status'] == 'review' and doc['requirement_id'] == 'demo-maya-2025-106'


API_MESSAGE = 'output_config.format.schema: unsupported keyword\x07 near sk-ant-api03-abcDEF_123 and ' + KEY


@pytest.mark.parametrize('status,kind', [(400, 'invalid_request_error'), (403, 'permission_error'),
                                         (500, 'api_error')])
def test_check_reader_prints_the_apis_own_error(tmp_path, status, kind):
    code, text = run_check(tmp_path, Api(api_error(status, kind, API_MESSAGE + ' ' + 'x' * 400)))
    assert code == selftest.FAIL
    [line] = [l for l in text.splitlines() if l.strip().startswith('API said:')]
    assert f'{kind}: output_config.format.schema: unsupported keyword near [key] and [key]' in line
    assert KEY not in text and 'sk-ant-api03' not in text and '\x07' not in text
    assert len(line.split('API said: ', 1)[1]) <= 300


def test_check_reader_explains_a_404_and_a_timeout(tmp_path):
    code, text = run_check(tmp_path / 'a', Api(api_error(404, 'not_found_error', 'model: claude-sonnet-5-5')))
    assert code == selftest.FAIL and 'the model id was not found; check TIK_CLAUDE_MODEL' in text
    assert 'not_found_error: model: claude-sonnet-5-5' in text
    code, text = run_check(tmp_path / 'b', Api(httpx.ReadTimeout('slow')))
    assert code == selftest.FAIL and 'run it once more' in text and 'API said' not in text


def test_the_apis_message_never_reaches_the_log_the_database_or_the_document(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    secret_text = 'unsupported keyword SENTINEL-MESSAGE'
    api = Api(api_error(400, 'invalid_request_error', secret_text))
    app = gated_app(tmp_path, api)
    client = staff_client(app)
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    cards = client.get('/api/connections').text
    stored = json.dumps([doc, audit_rows(app)], ensure_ascii=False, default=str)
    with app.state.factory() as db:
        stored += json.dumps(reader_state.read_state(db), default=str)
    for text in (caplog.text, stored, cards):
        assert 'SENTINEL-MESSAGE' not in text
    assert 'rejected' in caplog.text and 'req_400' in caplog.text
    assert doc['analysis']['external']['outcome'] == 'rejected'


def test_s10_s11_the_api_line_is_cleaned_before_it_is_masked():
    error = ReaderError('rejected', api_error_type='invalid_request_error',
                        api_error_message=f'split={KEY[:15]}​{KEY[15:]} split2=sk-ant-‍api03-ZZZsecretZZZ line1\nline2')
    line = cr.describe_api_error(error, KEY)
    assert line == 'invalid_request_error: split=[key] split2=[key] line1 line2'


def test_s7_a_refused_pre_fill_keeps_the_local_explanation(tmp_path):
    on = outcome_of(tmp_path, '106-unknown-person-2025.pdf', reply(person_id_number=MAYA))
    assert on['suggestion']['action'] == 'new_client'
    assert on['explanation_code'] == 'owner_unknown'


def test_s7_a_refused_pre_fill_for_the_portal_client_keeps_weak_hint(tmp_path):
    from test_e2e_gate import portal_upload
    api = Api(ok(reply(kind='provident', tax_year=2025, person_id_number=NOAM)))
    app = gated_app(tmp_path, api, **TRIAL)
    app.state.runtime.analyzer = local_only(kind='provident', year=2025)
    doc_id = portal_upload(app, 'demo-dana-2025', '050-0000003', 'provident-dana-2025.pdf')
    client = staff_client(app)
    process(client)
    doc = detail(client, doc_id)
    assert doc['explanation_code'] != 'model_owner'
    assert any(OTHER_NUMBER in r for r in doc['suggestion']['reasons'])


def test_s7_an_accepted_pre_fill_still_says_model_owner(tmp_path):
    api = Api(ok(reply(kind='provident', tax_year=2025, person_id_number=MAYA)))
    app = gated_app(tmp_path, api, **TRIAL)
    app.state.runtime.analyzer = local_only(kind='provident', year=2025)
    client = staff_client(app)
    doc_id = upload(client, 'provident-dana-2025.pdf', 'paper')
    process(client)
    assert detail(client, doc_id)['explanation_code'] == 'model_owner'


# ---------------------------------------------------------------- the schema the real API accepted / rejected

SUPPORTED_KEYWORDS = {'type', 'properties', 'required', 'additionalProperties', 'items', 'enum', 'const', 'anyOf',
                      'allOf', '$ref', '$defs', 'definitions', 'default', 'description', 'title', 'format', 'minItems'}


def schema_problems(node, path='$'):
    """The structured-outputs rules, as documented and as the live API enforced them on 7 Dec 2026
    ("Enum value '106' does not match declared type '['string', 'null']'")."""
    problems = []
    if isinstance(node, dict):
        unknown = set(node) - SUPPORTED_KEYWORDS
        if unknown:
            problems.append(f'{path}: unsupported {sorted(unknown)}')
        if 'enum' in node and not isinstance(node.get('type'), str):
            problems.append(f'{path}: enum needs one plain type')
        if 'anyOf' in node and set(node) - {'anyOf', 'title', 'description'}:
            problems.append(f'{path}: anyOf beside {sorted(set(node) - {"anyOf", "title", "description"})}')
        if node.get('type') == 'object':
            if node.get('additionalProperties') is not False:
                problems.append(f'{path}: additionalProperties must be false')
            if set(node.get('required', [])) != set(node.get('properties', {})):
                problems.append(f'{path}: every property must be required')
        if 'minItems' in node and node['minItems'] not in (0, 1):
            problems.append(f'{path}: minItems only 0 or 1')
        for key, value in node.items():
            if key in ('properties', '$defs', 'definitions'):
                for name, sub in value.items():
                    problems += schema_problems(sub, f'{path}.{name}')
            elif key in ('items',):
                problems += schema_problems(value, f'{path}[]')
            elif key in ('anyOf', 'allOf'):
                for i, sub in enumerate(value):
                    problems += schema_problems(sub, f'{path}.{key}[{i}]')
    return problems


def test_the_schema_follows_every_documented_rule():
    assert schema_problems(cr.REPLY_SCHEMA) == []


def test_the_rule_walker_catches_the_mistakes_it_is_for():
    assert schema_problems({'type': ['string', 'null'], 'enum': ['106', None]})
    assert schema_problems({'type': 'string', 'anyOf': [{'type': 'string'}, {'type': 'null'}]})
    assert schema_problems({'type': 'string', 'maxLength': 3})
    assert schema_problems({'type': 'object', 'properties': {'a': {'type': 'string'}}, 'required': [],
                            'additionalProperties': False})


def test_kind_is_an_anyof_of_a_plain_enum_and_null():
    kind = cr.REPLY_SCHEMA['properties']['kind']
    assert set(kind) == {'anyOf', 'description'}
    assert kind['anyOf'] == [{'type': 'string', 'enum': [i['id'] for i in CATALOG]}, {'type': 'null'}]



def test_check_reader_says_a_rejected_format_needs_the_developer(tmp_path):
    message = ("output_config.format.schema: Invalid schema: Enum value '106' does not match declared type "
               "'['string', 'null']'")
    code, text = run_check(tmp_path, Api(api_error(400, 'invalid_request_error', message)))
    assert code == selftest.FAIL
    assert 'request format was rejected' in text and 'developer' in text
    assert 'Check TIK_CLAUDE_MODEL' not in text.splitlines()[-1]
