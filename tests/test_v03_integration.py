"""v0.3 integration (the seams between the pipeline, the judge, the office records and the screens).

These tests drive the real pipeline and read the real `pipeline_runs` rows it writes, instead of
rows built by hand, and check that the analytics, the CSV and the learning report agree with what
happened. They also hold the code lists in one place: every code the backend can return has a
Hebrew line in `frontend/src/lib/codes.ts`, and that file lists no code the backend cannot return.
Synthetic data only.
"""
import csv
import io
import json
import re
import time

import pytest
from sqlalchemy import select

from app import analytics, corrections, importer, judge, manage, pipeline, routing
from app.claude_reader import ERROR_CODES, ReaderError
from app.config import ROOT
from app.db import Correction, Document, Job, PipelineRun
from app.explanations import TEXT
from e2e_support import detail, make_app, process, staff_client, upload
from reader_support import FixedReader, reading_result
from test_claude_reader import GATE, Api, adapter, ok, reply

VALID_ID = '000000018'          # the person of fixtures/he/106-unknown-person-2025.pdf
CODES_TS = ROOT / 'frontend' / 'src' / 'lib' / 'codes.ts'


def add_valid_client(client):
    r = client.post('/api/clients', json={'name': 'לקוח בדיקה תקין', 'identifier': VALID_ID, 'year': 2025,
                                          'requirements': ['106']})
    assert r.status_code == 200, r.text


def all_runs(app):
    with app.state.factory() as db:
        return list(db.scalars(select(PipelineRun).order_by(PipelineRun.started_at)))


# ---------------------------------------------------------------- analytics on real run rows

@pytest.fixture
def wet(tmp_path, monkeypatch):
    """The wet-test settings: fallback mode, the judge enforcing, unclassified not sent.

    Four documents: one the server files alone (no call), one the reader is asked about and
    confirms, one the reader cannot be asked about (skipped before sending), and one whose
    processing fails at the apply stage."""
    app = make_app(tmp_path, **(GATE | {'external_mode': 'fallback', 'judge_enforce': 'yes'}))
    api = Api(ok(reply(kind='106', tax_year=2025, person_id_number='000000001')))
    app.state.runtime.external = adapter(api)
    client = staff_client(app)
    add_valid_client(client)
    alone = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    asked = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    app.state.runtime.external = FixedReader(error=ReaderError('skipped_size', sent=False))
    skipped = upload(client, '106-noam-2025-visual.pdf', 'paper')
    process(client)
    real_apply = pipeline._apply

    def broken(db, settings, doc, outcome):
        raise RuntimeError('synthetic failure')
    monkeypatch.setattr(pipeline, '_apply', broken)
    failed = upload(client, '857-noam-2025.pdf', 'paper')
    process(client)
    monkeypatch.setattr(pipeline, '_apply', real_apply)
    return app, client, api, {'alone': alone, 'asked': asked, 'skipped': skipped, 'failed': failed}


def test_every_processed_or_failed_document_has_a_real_run_row(wet):
    app, client, api, ids = wet
    by_doc = {r.document_id: r for r in all_runs(app)}
    assert set(by_doc) == set(ids.values())
    alone, asked, skipped, failed = (by_doc[ids[k]] for k in ('alone', 'asked', 'skipped', 'failed'))
    assert (alone.route_reason, alone.reader_outcome, alone.filed, alone.decision_code) == \
        ('local_sufficient', None, True, 'filed')
    assert asked.route_reason == 'allowed' and asked.reader_outcome == 'ok' and asked.tokens_in > 0
    assert skipped.route_reason == 'allowed' and skipped.reader_outcome == 'skipped_size' and skipped.tokens_in == 0
    assert (failed.error_stage, failed.error_type, failed.decision_code) == ('apply', 'RuntimeError', 'processing_failed')
    assert len(api.requests) == 1


def test_summary_counts_the_real_rows(wet):
    app, client, api, ids = wet
    s = client.get('/api/analytics/summary').json()
    assert (s['documents'], s['auto_filed'], s['failed']) == (4, 1, 1)
    assert s['held'] == 2
    # A skipped reading sent nothing: it is not a call (the analytics once counted it as one).
    assert s['reader']['calls'] == 1 and s['reader']['avoided'] == 1
    # The failing document was also skipped by the reader before its apply stage broke.
    assert {'outcome': 'skipped_size', 'count': 2} in s['reader']['by_outcome']
    assert s['by_error'] == [{'stage': 'apply', 'type': 'RuntimeError', 'count': 1}]
    assert {'code': 'filed', 'count': 1} in s['by_decision']
    assert {'code': 'processing_failed', 'count': 1} in s['by_decision']
    checks = {c['code'] for c in s['judge']['by_check']}
    assert checks <= set(judge.CHECK_CODES) and 'owner_check_digit' in checks
    # The failed run has no verdict; W16: a verdict counts only where a filing was proposed
    # (filed, or stopped by a judge hold), so the document held for another reason is left out.
    assert s['judge']['pass'] + s['judge']['hold'] == 2
    # A check that did not apply (ok None, e.g. no declared page count) is not a failure.
    latest = {}
    for run in all_runs(app):
        latest[run.document_id] = run
    expected = {}
    for run in latest.values():
        for check in run.judge_checks:
            expected[check['code']] = expected.get(check['code'], 0) + (1 if check['ok'] is False else 0)
    assert {c['code']: c['failed'] for c in s['judge']['by_check']} == expected
    reader_used = client.get('/api/analytics/documents?filter=reader_used').json()['items']
    assert [row['document_id'] for row in reader_used] == [ids['asked']]
    failed = client.get('/api/analytics/documents?filter=failed').json()['items']
    assert [row['document_id'] for row in failed] == [ids['failed']]


def test_csv_and_report_from_real_rows_hold_codes_only(wet, tmp_path):
    app, client, api, ids = wet
    text = client.get('/api/analytics/export.csv').text
    rows = list(csv.DictReader(io.StringIO(text.lstrip('﻿'))))
    assert sum(1 for r in rows if r['record'] == 'run') == 4
    out = tmp_path / 'out' / 'report'
    assert manage.main(['learning-report', '--out', str(out)], settings=app.state.settings) == 0
    report = json.loads((tmp_path / 'out' / 'report.json').read_text(encoding='utf-8'))
    md = (tmp_path / 'out' / 'report.md').read_text(encoding='utf-8')
    assert report['totals']['documents'] == 4
    assert report['reader']['calls'] == 1 and report['reader']['not_sent'] == 2
    assert report['reader']['avoided_local_sufficient'] == 1
    with app.state.factory() as db:
        secrets = [d.filename for d in db.scalars(select(Document))] + list(ids.values()) + \
            ['000000001', '000000002', VALID_ID, 'מאיה', 'נועם', 'לקוח בדיקה תקין', 'synthetic failure']
    blob = json.dumps(report, ensure_ascii=False) + md
    for secret in secrets:
        assert secret not in blob, secret


def test_a_correction_points_at_the_real_run_and_the_report_names_the_stage(wet, tmp_path):
    app, client, api, ids = wet
    d = detail(client, ids['alone'])
    r = client.post(f'/api/documents/{ids["alone"]}/unassign', json={'version': d['version']})
    assert r.status_code == 200, r.text
    with app.state.factory() as db:
        [row] = db.scalars(select(Correction).where(Correction.document_id == ids['alone']))
        run_id = db.scalar(select(PipelineRun.id).where(PipelineRun.document_id == ids['alone']))
    assert row.run_id == run_id and row.category == 'should_not_file' and row.kind_local == '106'
    report = analytics.learning_report(app.state.factory())
    assert report['wrong_stage_by_category']['should_not_file'] == {'filing': 1}
    assert report['rules_to_write'][0]['kind'] == '106'


def test_a_check_that_did_not_apply_is_not_counted_as_failed(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    doc_id = upload(client, '857-noam-2025.pdf', 'paper')
    process(client)
    with app.state.factory() as db:
        run = db.scalar(select(PipelineRun).where(PipelineRun.document_id == doc_id))
        run.judge_checks = [{'code': 'page_count', 'ok': None, 'detail_code': 'not_declared'},
                            {'code': 'owner_check_digit', 'ok': False, 'detail_code': 'invalid'}]
        db.commit()
    s = client.get('/api/analytics/summary').json()
    assert {c['code']: c['failed'] for c in s['judge']['by_check']} == {'page_count': 0, 'owner_check_digit': 1}
    report = analytics.learning_report(app.state.factory())
    assert [(c['code'], c['evaluated'], c['failed']) for c in report['per_check']] == [('owner_check_digit', 1, 1)]
    rows = list(csv.DictReader(io.StringIO(client.get('/api/analytics/export.csv').text.lstrip('\ufeff'))))
    assert rows[0]['failed_checks'] == 'owner_check_digit'


def test_retries_exhausted_leaves_a_run_row(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    doc_id = upload(client, '857-noam-2025.pdf', 'paper')
    with app.state.factory() as db:
        job = db.scalar(select(Job).where(Job.document_id == doc_id))
        job.status, job.attempts, job.lease_until = 'processing', pipeline.MAX_ATTEMPTS, time.time() - 1
        db.commit()
    process(client)
    [run] = [r for r in all_runs(app) if r.document_id == doc_id]
    assert (run.decision_code, run.error_stage, run.error_type) == ('retries_exhausted', 'retries', 'RetriesExhausted')
    assert detail(client, doc_id)['explanation_code'] == 'retries_exhausted'


# ---------------------------------------------------------------- one list of codes

def ts_table(name: str) -> set[str]:
    """The keys of `const NAME: Table = { ... };` in codes.ts."""
    source = CODES_TS.read_text(encoding='utf-8')
    match = re.search(r'const ' + name + r': Table = \{(.*?)\n\};', source, re.S)
    assert match, name
    return set(re.findall(r"^\s*'?([A-Za-z0-9_]+)'?\s*:", match.group(1), re.M))


def source_codes(module, pattern: str) -> set[str]:
    return set(re.findall(pattern, open(module.__file__, encoding='utf-8').read()))


def test_backend_code_lists_match_their_sources():
    # A new code written in the source without its list entry fails here.
    assert source_codes(routing, r"Route\((?:True|False), '([a-z_]+)'\)") == set(routing.ROUTE_REASONS)
    assert source_codes(judge, r"Check\('([a-z_]+)'") == set(judge.CHECK_CODES)
    assert source_codes(pipeline, r"run\.stage\('([a-z_]+)'\)") | {'start', 'record', 'retries'} == set(pipeline.RUN_STAGES)
    assert source_codes(pipeline, r"'outcome': '([a-z_]+)'") <= set(pipeline.READER_OUTCOMES_OWN)
    from app import claude_reader
    assert source_codes(claude_reader, r"ReaderError\('([a-z_]+)'") <= set(ERROR_CODES)
    assert source_codes(importer, r"'(missing_id|invalid_id|missing_name|formula|name_too_long|duplicate_id|"
                                  r"[a-z]+_[a-z_]+)'\s*$") <= set(importer.REJECT_CODES) | {'name_too_long'}
    explained = source_codes(pipeline, r"return '([a-z_]+)'") | source_codes(pipeline, r"code = '([a-z_]+)'")
    from app import filing, triage
    explained |= source_codes(filing, r"return '(pages_[a-z_]+)'") | source_codes(triage, r"explain\(doc, '([a-z_]+)'\)")
    assert explained - {'filed'} <= set(TEXT), explained - set(TEXT)


def test_every_backend_code_has_hebrew_on_the_screen_and_nothing_else():
    decisions = {'filed'} | set(TEXT) | {'none'}           # 'none': a run without a decision
    assert ts_table('DECISION') == decisions
    assert ts_table('ROUTE') == set(routing.ROUTE_REASONS)
    assert ts_table('READER') == set(ERROR_CODES) | set(pipeline.READER_OUTCOMES_OWN)
    assert ts_table('STAGE') == set(pipeline.RUN_STAGES)
    assert ts_table('JUDGE_CHECK') == set(judge.CHECK_CODES)
    assert ts_table('VERDICT') == {judge.PASS, judge.HOLD}
    assert ts_table('CORRECTION') == set(corrections.CATEGORIES)
    assert ts_table('IMPORT_REJECT') == set(importer.REJECT_CODES)
    # Error types are Python exception names: an open set. The screen names a few and shows a
    # neutral line for the rest; it must at least know the ones the pipeline itself writes.
    assert {'RetriesExhausted', 'TimeoutError', 'MemoryError'} <= ts_table('ERROR_TYPE')
    # The screen's "filed by itself" set is exactly the backend's filed code.
    assert re.search(r"FILED_CODES = new Set\(\['filed'\]\)", CODES_TS.read_text(encoding='utf-8'))


# ---------------------------------------------------------------- when can fallback be switched on

def upload_copy(client, name, marker):
    """A fixture with a comment appended after %%EOF: same reading, a different hash."""
    data = (ROOT / 'fixtures' / 'he' / name).read_bytes() + f'\n%synthetic copy {marker}\n'.encode()
    r = client.post('/api/intake/uploads', data={'upload_id': f'copy-{marker}-0000000000', 'channel': 'paper'},
                    files={'file': (f'copy-{marker}.pdf', data, 'application/pdf')})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def test_fallback_evidence_per_kind_in_verify_mode(tmp_path, monkeypatch):
    """In `verify` (the wet-test mode) every call made while the local reading was sufficient is
    either a confirmation (tokens fallback would save) or a caught difference (a filing fallback
    would have let through). Staff undoing a confirmed filing counts against the kind too."""
    app = make_app(tmp_path, **(GATE | {'external_mode': 'verify', 'judge_enforce': 'yes'}))
    agree = ok(reply(kind='106', tax_year=2025, person_id_number=VALID_ID))
    differ = ok(reply(kind='106', tax_year=2024, person_id_number=VALID_ID))
    api = Api(agree, differ, agree)
    app.state.runtime.external = adapter(api)
    client = staff_client(app)
    add_valid_client(client)
    first = upload_copy(client, '106-unknown-person-2025.pdf', 'a')
    process(client)
    caught = upload_copy(client, '106-unknown-person-2025.pdf', 'b')
    process(client)
    needed = upload(client, '106-maya-2025.pdf', 'paper')      # seeded ID: not sufficient
    process(client)
    assert len(api.requests) == 3
    by_doc = {r.document_id: r for r in all_runs(app)}
    assert by_doc[first].local['sufficient'] is True and by_doc[first].filed is True
    assert by_doc[caught].local['sufficient'] is True and by_doc[caught].decision_code == 'model_disagrees'
    assert by_doc[needed].local['sufficient'] is False

    s = client.get('/api/analytics/summary').json()
    [row106] = [r for r in s['reader']['fallback_by_kind'] if r['kind'] == '106']
    assert (row106['sufficient_calls'], row106['confirmed'], row106['caught_difference'], row106['needed_calls']) == (2, 1, 1, 1)
    assert row106['confirmed_tokens'] == by_doc[first].tokens_in + by_doc[first].tokens_out > 0
    assert row106['fallback_candidate'] is False and row106['miss_rate_upper_bound'] is None

    # Without the caught difference, and with the evidence bar lowered, the kind is a candidate...
    monkeypatch.setattr(analytics, 'FALLBACK_MIN_CALLS', 1)
    runs = [r for r in all_runs(app) if r.document_id != caught]
    [only] = [r for r in analytics.fallback_evidence(runs, {}) if r['kind'] == '106']
    assert only['fallback_candidate'] is True and only['miss_rate_upper_bound'] == 3.0
    # ...until staff undo the filing the reader had confirmed.
    d = detail(client, first)
    assert client.post(f'/api/documents/{first}/unassign', json={'version': d['version']}).status_code == 200
    exact = analytics.learning_report_exact(app.state.factory())
    [rep] = [r for r in exact['fallback_readiness']['by_kind'] if r['kind'] == '106']
    assert rep['staff_wrong_after_confirm'] == 1 and rep['fallback_candidate'] is False
    report = analytics.learning_report(app.state.factory())
    [rep] = [r for r in report['fallback_readiness']['by_kind'] if r['kind'] == '106']
    assert rep['staff_wrong_after_confirm'] == '<3' and rep['confirmed'] == '<3' and rep['caught_difference'] == '<3'
    md = analytics.report_markdown(report)
    assert 'When can `fallback` be switched on for a kind' in md
    for secret in (VALID_ID, '000000001', 'copy-a', 'copy-b', first, caught, 'לקוח בדיקה תקין', 'מאיה'):
        assert secret not in md and secret not in json.dumps(report, ensure_ascii=False), secret


def test_report_writes_small_per_kind_counts_as_less_than_three(wet, tmp_path):
    """W9: one document of a kind in a small office can point to one person once the report leaves
    the server, so every per-kind count of 1 or 2 is "<3", and the rates of those rows are left out."""
    app, client, api, ids = wet
    exact = analytics.learning_report_exact(app.state.factory())
    assert any(row['documents'] in (1, 2) for row in exact['per_kind'])
    out = tmp_path / 'r' / 'report'
    assert manage.main(['learning-report', '--out', str(out)], settings=app.state.settings) == 0
    report = json.loads((tmp_path / 'r' / 'report.json').read_text(encoding='utf-8'))
    md = (tmp_path / 'r' / 'report.md').read_text(encoding='utf-8')

    def small_ints(value):
        if isinstance(value, bool):
            return []
        if isinstance(value, int):
            return [value] if 0 < value < 3 else []
        if isinstance(value, dict):
            return [v for x in value.values() for v in small_ints(x)]
        if isinstance(value, list):
            return [v for x in value for v in small_ints(x)]
        return []
    per_kind_parts = (report['per_kind'], report['kind_confusion'], report['local_misses'],
                      report['highest_miss_rate_kinds'],
                      [{k: v for k, v in row.items() if k != 'reader_tokens'} for row in report['rules_to_write']],
                      report['reader']['by_kind'], report['reader_only_confirmed']['by_kind'],
                      [{k: v for k, v in row.items() if k not in ('confirmed_tokens', 'sufficient_tokens')}
                       for row in report['fallback_readiness']['by_kind']])
    for part in per_kind_parts:
        assert small_ints(part) == [], part
    for row in report['per_kind']:
        if row['documents'] == '<3':
            assert row['auto_rate'] is None and row['wrong_rate'] is None
    assert '<3' in md
    # Totals stay exact.
    assert report['totals']['documents'] == 4
