"""v0.3 (docs/plan/V0_3_WET_TEST_SPEC.md §2–4): the reader mode, the judge and the run records.

The fallback rule needs a client whose ID number passes the check digit (the seeded demo IDs fail
it on purpose, so for them the local reading is never "sufficient"): `000000018`, created here,
is the person of `fixtures/he/106-unknown-person-2025.pdf`.
"""
import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app import judge, pipeline
from app.analysis.types import LocalAnalysis
from app.config import ROOT, Settings
from app.db import Client, Document, PipelineRun, Requirement
from app.explanations import TEXT
from app.routing import decide_route
from e2e_support import detail, make_app, process, staff_client, upload
from reader_support import FixedReader, reading_result
from test_claude_reader import GATE, Api, adapter, ok, reply

VALID_ID = '000000018'
HE = ROOT / 'fixtures' / 'he'


def add_valid_client(client):
    r = client.post('/api/clients', json={'name': 'לקוח בדיקה תקין', 'identifier': VALID_ID, 'year': 2025,
                                          'requirements': ['106']})
    assert r.status_code == 200, r.text


def reader_app(tmp_path, mode, api=None, **overrides):
    app = make_app(tmp_path, **(GATE | {'external_mode': mode} | overrides))
    api = api or Api(ok(reply(kind='106', tax_year=2025, person_id_number=VALID_ID)))
    app.state.runtime.external = adapter(api)
    return app, api


def runs(app, document_id=None):
    with app.state.factory() as db:
        query = select(PipelineRun)
        if document_id:
            query = query.where(PipelineRun.document_id == document_id)
        return list(db.scalars(query.order_by(PipelineRun.started_at)))


# ---------------------------------------------------------------- §2 reader mode

def test_mode_setting_is_validated(tmp_path):
    assert Settings(data_dir=tmp_path).prepare().external_mode == 'fallback'
    assert Settings(data_dir=tmp_path, external_mode='verify').prepare().external_mode == 'verify'
    with pytest.raises(RuntimeError):
        Settings(data_dir=tmp_path, external_mode='always').prepare()


def test_fallback_makes_no_call_when_the_local_reading_is_sufficient(tmp_path):
    app, api = reader_app(tmp_path, 'fallback')
    client = staff_client(app)
    add_valid_client(client)
    doc_id = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert api.requests == []
    assert doc['analysis']['route'] == {'external': False, 'reason': 'local_sufficient'}
    assert doc['status'] == 'review' and doc['requirement_id']
    [run] = runs(app, doc_id)
    assert (run.route_allowed, run.route_reason, run.reader_outcome, run.tokens_in) == (False, 'local_sufficient', None, 0)
    assert run.filed is True and run.judge_verdict == 'pass' and run.decision_code == 'filed'


def test_verify_sends_the_same_document_and_an_agreeing_reply_changes_nothing(tmp_path):
    app, api = reader_app(tmp_path, 'verify')
    client = staff_client(app)
    add_valid_client(client)
    doc_id = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert len(api.requests) == 1 and doc['status'] == 'review'
    [run] = runs(app, doc_id)
    assert run.route_reason == 'allowed' and run.reader_outcome == 'ok' and run.tokens_in == 1234
    assert {'code': 'reader_agrees', 'ok': True, 'detail_code': ''} in run.judge_checks


@pytest.mark.parametrize('name,why', [
    ('106-maya-2025-employer-a.pdf', 'owner_check_digit'),   # seeded IDs fail the check digit
    ('867-joint-maya-noam-2025.pdf', 'owner_in_scope'),     # several candidates
])
def test_fallback_asks_when_the_local_reading_is_not_enough(tmp_path, name, why):
    app, api = reader_app(tmp_path, 'fallback')
    client = staff_client(app)
    doc_id = upload(client, name, 'paper')
    process(client)
    assert len(api.requests) == 1
    [run] = runs(app, doc_id)
    assert run.route_reason == 'allowed'
    assert any(c['code'] == why and c['ok'] is False for c in run.judge_checks)


def test_the_gate_runs_before_any_call_and_reads_only_settings_channel_and_local(tmp_path, monkeypatch):
    log = []
    real = pipeline.decide_route

    def recording(document, local, settings, **kwargs):
        assert set(kwargs) == {'sufficient'} and isinstance(kwargs['sufficient'], bool)
        assert isinstance(local, LocalAnalysis)
        route = real(document, local, settings, **kwargs)
        log.append(('route', route.external))
        return route

    monkeypatch.setattr(pipeline, 'decide_route', recording)
    app = make_app(tmp_path, **(GATE | {'external_mode': 'fallback'}))
    reader = FixedReader(reading_result(kind='106', year=2025), calls=log)
    app.state.runtime.external = reader
    client = staff_client(app)
    add_valid_client(client)
    upload(client, '106-unknown-person-2025.pdf', 'paper')      # sufficient: no call
    upload(client, '106-maya-2025-employer-a.pdf', 'paper')     # not sufficient: one call
    process(client)
    assert log == [('route', False), ('route', True), 'external']


def test_earlier_refusals_still_win_and_sufficiency_matters_only_in_fallback(tmp_path):
    def route(channel, kind, mode, sufficient, **extra):
        cfg = Settings(data_dir=tmp_path, **(GATE | {'external_mode': mode} | extra))
        return decide_route(Document(channel=channel), LocalAnalysis(kind=kind), cfg, sufficient=sufficient).reason
    assert route('paper', '106', 'fallback', True) == 'local_sufficient'
    assert route('paper', '106', 'fallback', False) == 'allowed'
    assert route('paper', '106', 'verify', True) == 'allowed'
    assert route('paper', 'id', 'fallback', False) == 'identity_document'
    assert route('whatsapp', '106', 'fallback', True) == 'channel_not_allowed'
    assert route('paper', None, 'fallback', False) == 'unclassified_not_allowed'
    assert route('paper', '106', 'fallback', True, external_extractor='none') == 'external_not_configured'


# ---------------------------------------------------------------- §3 the judge

def test_the_judge_holds_only_on_a_disagreement():
    checks = [judge.Check('owner_check_digit', False, 'invalid')]
    assert judge.judge(checks).verdict == 'pass'
    held = judge.judge(checks, [('year', 2025, 2024)], external_merged=True)
    assert (held.verdict, held.hold_code) == ('hold', 'model_disagrees')
    assert held.as_list()[-1] == {'code': 'reader_agrees', 'ok': False, 'detail_code': 'year'}


def test_a_disagreement_is_the_judges_hold_and_is_recorded(tmp_path):
    app, api = reader_app(tmp_path, 'verify', Api(ok(reply(kind='106', tax_year=2024, person_id_number=VALID_ID))))
    client = staff_client(app)
    add_valid_client(client)
    doc_id = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['explanation_code'] == 'model_disagrees'
    assert doc['analysis']['judge']['verdict'] == 'hold'
    [run] = runs(app, doc_id)
    assert run.judge_verdict == 'hold' and run.decision_code == 'model_disagrees' and run.filed is False


def test_every_hold_and_decision_code_has_hebrew_staff_text():
    assert 'model_disagrees' in TEXT and TEXT['model_disagrees']
    for code in ('model_kind', 'model_owner', 'unrecognised', 'year_unknown', 'identity_conflict'):
        assert any('֐' <= ch <= '׿' for ch in TEXT[code])


# ---------------------------------------------------------------- §4 run records

def test_a_failed_attempt_leaves_a_run_row(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    client = staff_client(app)
    doc_id = upload(client, '106-maya-2025.pdf', 'paper')

    def broken(doc, settings):
        raise OSError('synthetic')
    monkeypatch.setattr(pipeline, 'read_original', broken)
    process(client)
    [run] = runs(app, doc_id)
    assert (run.error_stage, run.error_type, run.decision_code, run.filed) == \
        ('read_original', 'OSError', 'processing_failed', False)
    assert run.attempt == 1 and run.channel == 'paper' and run.finished_at >= run.started_at


def test_every_processed_document_has_a_run_row_with_stage_timings(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    ids = [upload(client, name, 'paper') for name in ('106-maya-2025.pdf', 'irrelevant-flyer.pdf')]
    process(client)
    for doc_id in ids:
        [run] = runs(app, doc_id)
        assert {'read_original', 'analyze', 'checks', 'route', 'apply'} <= set(run.stage_ms)
        assert run.route_reason == 'external_not_configured' and run.error_type is None
        assert set(run.local) == {'kind', 'year', 'owner_found', 'owner_candidates', 'basis', 'ocr_used',
                                  'pages', 'text_chars', 'quality'}


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def test_run_rows_hold_no_names_ids_issuers_or_file_names(tmp_path):
    """Every seeded Hebrew sample, with the reader on in verify mode and a reply that echoes
    names and numbers: no stored run row contains a seeded name, ID number, issuer or file name."""
    expected = json.loads((HE / 'expected.json').read_text(encoding='utf-8'))
    echo = reply(kind='106', tax_year=2025, person_id_number='000000001', issuer_name='מאיה לוי',
                 id_numbers=[{'number': '000000002', 'label': 'נועם כהן', 'category': 'person_id'}])
    app, _ = reader_app(tmp_path, 'verify', Api(ok(echo)), external_allow_unclassified=True)
    client = staff_client(app)
    names = sorted(p.name for p in HE.iterdir() if p.suffix.lower() in ('.pdf', '.jpg', '.png'))
    for name in names:
        upload(client, name, 'paper')
    process(client)
    with app.state.factory() as db:
        secrets = {c.name for c in db.scalars(select(Client))} | {c.identifier for c in db.scalars(select(Client))}
        secrets |= {r.issuer for r in db.scalars(select(Requirement)) if r.issuer}
    for item in expected.values():
        secrets |= set(item.get('identifiers') or [])
        if item.get('issuer'):
            secrets.add(item['issuer'])
    secrets |= set(names) | {Path(n).stem for n in names}
    rows = runs(app)
    assert len(rows) >= len(names) - 1     # identical bytes are stored once
    for row in rows:
        values = {c.name: getattr(row, c.name) for c in PipelineRun.__table__.columns}
        for text in _strings(values):
            for secret in secrets:
                assert secret not in text, (row.document_id, secret)
