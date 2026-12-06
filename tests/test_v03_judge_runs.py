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
from test_claude_reader import GATE, Api, adapter, api_error, claude_message, ok, reply
import httpx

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
    assert Settings(data_dir=tmp_path).prepare().external_mode == 'verify'
    assert Settings(data_dir=tmp_path, external_mode='fallback').prepare().external_mode == 'fallback'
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
                                  'pages', 'text_chars', 'quality', 'sufficient'}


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


# ---------------------------------------------------------------- TIK_JUDGE_ENFORCE

ID_A, ID_B = '000000026', '000000034'     # valid check digits, no seeded client has them


def new_client(client, identifier, name):
    r = client.post('/api/clients', json={'name': name, 'identifier': identifier, 'year': 2025, 'requirements': ['106']})
    assert r.status_code == 200, r.text
    return r.json()['id']        # the 2025 case


def enforced_app(tmp_path, enforce, **overrides):
    return make_app(tmp_path, judge_enforce=enforce, **overrides)


def last_run(app, doc_id):
    return runs(app, doc_id)[-1]


def check_failed(run, code):
    return any(c['code'] == code and c['ok'] is False for c in run.judge_checks)


@pytest.mark.parametrize('enforce', [True, False])
def test_a_clean_document_with_a_valid_id_files_either_way(tmp_path, enforce):
    from test_claude_reader import local_only
    app = enforced_app(tmp_path, enforce)
    client = staff_client(app)
    new_client(client, ID_A, 'לקוח א')
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=[ID_A])
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review' and doc['requirement_id']
    run = last_run(app, doc_id)
    assert run.judge_verdict == 'pass' and run.filed and not any(c['ok'] is False for c in run.judge_checks)
    assert {'code': 'issuer_line', 'ok': True, 'detail_code': 'line_without_issuer'} in run.judge_checks


def _setup_check_digit(app, client):
    from test_claude_reader import local_only
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=['000000001'], issuer='EMPLOYER-A')
    return upload(client, '106-maya-2025-employer-a.pdf', 'paper')


def _setup_year(app, client, monkeypatch):
    from test_claude_reader import local_only
    new_client(client, ID_A, 'לקוח א')
    monkeypatch.setattr(judge, '_max_year', lambda: 2024)
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=[ID_A])
    return upload(client, '106-maya-2025-employer-a.pdf', 'paper')


def _setup_second_person(app, client):
    from test_claude_reader import local_only
    case_a = new_client(client, ID_A, 'לקוח א')
    new_client(client, ID_B, 'לקוח ב')
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=[ID_A, ID_B])
    r = client.post(f'/api/cases/{case_a}/uploads', data={'upload_id': 'second-person'},
                    files={'file': ('doc.pdf', (HE / '106-maya-2025-employer-a.pdf').read_bytes(), 'application/pdf')})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def _setup_duplicate(app, client):
    from test_claude_reader import local_only
    new_client(client, ID_A, 'לקוח א')
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=[ID_A])
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    with app.state.factory() as db:
        original = db.get(Document, doc_id)
        db.add(Document(id='synthetic-earlier-copy', filename='x.pdf', sha256=original.sha256, mime=original.mime,
                        byte_count=original.byte_count, pages=original.pages, source='portal', channel='portal',
                        status='dismissed'))
        db.commit()
    return doc_id


def _setup_issuer(app, client):
    from e2e_support import add_requirement
    from test_claude_reader import local_only
    case_a = new_client(client, ID_A, 'לקוח א')
    with app.state.factory() as db:
        for req in db.scalars(select(Requirement).where(Requirement.case_id == case_a)):
            db.delete(req)
        db.commit()
    add_requirement(client, case_a, '106', ID_A, issuer='EMPLOYER-B')
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=[ID_A], issuer='מעסיק אחר דוגמה',
                                            text='טופס 106 EMPLOYER-B מעסיק אחר דוגמה')
    return upload(client, '106-maya-2025-employer-a.pdf', 'paper')


CASES = {
    'judge_check_digit': ('owner_check_digit', lambda app, client, mp: _setup_check_digit(app, client)),
    'judge_year': ('year_plausible', lambda app, client, mp: _setup_year(app, client, mp)),
    'judge_second_person': ('second_person', lambda app, client, mp: _setup_second_person(app, client)),
    'judge_duplicate': ('duplicate_hash', lambda app, client, mp: _setup_duplicate(app, client)),
}
# The issuer check now uses the filing rule (W3), so on the automatic path a line the local rule
# chose is always compatible; `judge_issuer` is tested on a line chosen at upload (W2) instead.


@pytest.mark.parametrize('code', sorted(CASES))
@pytest.mark.parametrize('enforce', [True, False])
def test_each_check_holds_only_when_enforced(tmp_path, monkeypatch, code, enforce):
    check, setup = CASES[code]
    app = enforced_app(tmp_path, enforce)
    client = staff_client(app)
    doc_id = setup(app, client, monkeypatch)
    process(client)
    doc = detail(client, doc_id)
    run = last_run(app, doc_id)
    assert check_failed(run, check)
    if enforce:
        assert doc['status'] == 'needs_matching' and doc['requirement_id'] is None
        assert doc['explanation_code'] == code and doc['explanation'] == TEXT[code]
        assert (run.judge_verdict, run.decision_code, run.filed) == ('hold', code, False)
    else:
        assert doc['status'] == 'review' and doc['requirement_id']
        # Never `pass` when a check failed (W2): the judge objected, enforcement was off.
        assert (run.judge_verdict, run.decision_code, run.filed) == ('hold', 'filed', True)


def test_every_judge_hold_code_has_hebrew_text_saying_what_to_look_at():
    for code in judge.HOLD_CODES.values():
        assert any('֐' <= ch <= '׿' for ch in TEXT[code]) and 'כדאי לבדוק' in TEXT[code]


def test_no_reply_turns_an_enforced_hold_into_a_filing(tmp_path, monkeypatch):
    agreeing = reply(kind='106', tax_year=2025, person_id_number='000000001', issuer_name='EMPLOYER-A',
                     id_numbers=[{'number': '000000001', 'label': 'מספר זהות', 'category': 'person_id'}])
    app, api = reader_app(tmp_path, 'verify', Api(ok(agreeing)), judge_enforce=True)
    client = staff_client(app)
    doc_id = _setup_check_digit(app, client)
    process(client)
    doc = detail(client, doc_id)
    assert len(api.requests) == 1
    assert doc['status'] == 'needs_matching' and doc['explanation_code'] == 'judge_check_digit'
    assert last_run(app, doc_id).judge_verdict == 'hold'


def test_enforced_fallback_makes_no_call_for_a_clean_text_layer_document(tmp_path):
    """The saving the owner wants to measure: valid-ID client, clean text PDF, no external call."""
    app, api = reader_app(tmp_path, 'fallback', judge_enforce=True)
    client = staff_client(app)
    add_valid_client(client)
    doc_id = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert api.requests == [] and doc['analysis']['route']['reason'] == 'local_sufficient'
    assert doc['status'] == 'review'
    run = last_run(app, doc_id)
    assert (run.route_reason, run.judge_verdict, run.filed, run.tokens_in) == ('local_sufficient', 'pass', True, 0)



# ---------------------------------------------------------------- verification 6 (W1, W2, W3, W12)

SAMPLES = Path(__file__).resolve().parent / 'samples'
W1_ID = '314159260'       # valid check digit; the client in the verifier's two files


def upload_sample(client, name, channel='paper', **form):
    data = {'upload_id': name + str(len(form)), 'channel': channel, **form}
    r = client.post('/api/intake/uploads', data=data,
                    files={'file': (name, (SAMPLES / name).read_bytes(), 'application/pdf')})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def w1_app(tmp_path, mode='fallback', enforce=True, reader=True, answer=None):
    overrides = dict(GATE, external_mode=mode) if reader else {}
    app = make_app(tmp_path, judge_enforce=enforce, **overrides)
    api = Api(ok(answer or reply(kind='pension', tax_year=2025, person_id_number=W1_ID)))
    if reader:
        app.state.runtime.external = adapter(api)
    client = staff_client(app)
    r = client.post('/api/clients', json={'name': 'לקוח בדיקה', 'identifier': W1_ID, 'year': 2025,
                                          'requirements': ['106', 'pension']})
    assert r.status_code == 200, r.text
    return app, client, api


@pytest.mark.parametrize('name,check,detail_code', [
    ('w1-pension-says-not-106.pdf', 'kind_evidence', 'denied_in_text'),
    ('w1-106-employee-not-client-spouse-is.pdf', 'second_person', 'second_person'),
])
def test_w1_a_competing_signal_is_never_sufficient_in_fallback(tmp_path, name, check, detail_code):
    app, client, api = w1_app(tmp_path)
    doc_id = upload_sample(client, name)
    process(client)
    run = last_run(app, doc_id)
    assert run.local['sufficient'] is False and run.route_reason == 'allowed' and len(api.requests) == 1
    assert {'code': check, 'ok': False, 'detail_code': detail_code} in run.judge_checks
    assert detail(client, doc_id)['status'] == 'needs_matching'


@pytest.mark.parametrize('name,code', [('w1-pension-says-not-106.pdf', 'judge_kind'),
                                       ('w1-106-employee-not-client-spouse-is.pdf', 'judge_second_person')])
def test_w1_enforcement_holds_them_without_any_reader(tmp_path, name, code):
    app, client, _ = w1_app(tmp_path, reader=False)
    doc_id = upload_sample(client, name)
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['explanation_code'] == code


@pytest.mark.parametrize('name', ['w1-pension-says-not-106.pdf', 'w1-106-employee-not-client-spouse-is.pdf'])
def test_w1_with_enforcement_off_and_no_reader_nothing_changes(tmp_path, name):
    app, client, _ = w1_app(tmp_path, enforce=False, reader=False)
    doc_id = upload_sample(client, name)
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review' and doc['requirement_id']      # as in 0.2.0: the known risk
    assert last_run(app, doc_id).judge_verdict == 'hold'            # but the record says the judge objects


def test_w1_verify_records_what_fallback_would_have_done(tmp_path):
    app, api = reader_app(tmp_path, 'verify')
    client = staff_client(app)
    add_valid_client(client)
    doc_id = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    run = last_run(app, doc_id)
    assert len(api.requests) == 1 and run.route_reason == 'allowed' and run.local['sufficient'] is True


@pytest.mark.parametrize('enforce', [True, False])
def test_w2_a_line_chosen_at_upload_does_not_skip_the_judge(tmp_path, enforce):
    from test_claude_reader import local_only
    app = enforced_app(tmp_path, enforce)
    client = staff_client(app)
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=['000000001'], issuer='EMPLOYER-A',
                                            text='טופס 106 EMPLOYER-A')
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper', requirement_id='demo-maya-2025-106')
    process(client)
    doc = detail(client, doc_id)
    run = last_run(app, doc_id)
    assert check_failed(run, 'owner_check_digit') and run.judge_verdict == 'hold'
    if enforce:
        assert doc['status'] == 'needs_matching' and doc['explanation_code'] == 'judge_check_digit'
        assert doc['suggestion']['requirement_id'] == 'demo-maya-2025-106'
        assert doc['suggestion']['action'] == 'assign'
        assert run.filed is False and run.decision_code == 'judge_check_digit'
    else:
        assert doc['status'] == 'review' and doc['requirement_id'] == 'demo-maya-2025-106' and run.filed


def test_w2_an_incompatible_issuer_on_a_chosen_line_is_held(tmp_path):
    from e2e_support import add_requirement
    from test_claude_reader import local_only
    app = enforced_app(tmp_path, True)
    client = staff_client(app)
    case_a = new_client(client, ID_A, 'לקוח א')
    line = add_requirement(client, case_a, '106', ID_A, issuer='EMPLOYER-B')
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=[ID_A], issuer='מעסיק אחר דוגמה',
                                            text='טופס 106 מעסיק אחר דוגמה')
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper', requirement_id=line['id'])
    process(client)
    doc = detail(client, doc_id)
    assert doc['explanation_code'] == 'judge_issuer' and doc['suggestion']['requirement_id'] == line['id']


@pytest.mark.parametrize('line_issuer,printed', [('אור ים דוגמה', 'אור ים דוגמה בע"מ'), ('EMPLOYER-A', 'EMPLOYER-A סניף ירושלים')])
def test_w3_the_issuer_check_uses_the_filing_rule(tmp_path, line_issuer, printed):
    from e2e_support import add_requirement
    from test_claude_reader import local_only
    app = enforced_app(tmp_path, True)
    client = staff_client(app)
    case_a = new_client(client, ID_A, 'לקוח א')
    with app.state.factory() as db:
        for req in db.scalars(select(Requirement).where(Requirement.case_id == case_a)):
            db.delete(req)
        db.commit()
    add_requirement(client, case_a, '106', ID_A, issuer=line_issuer)
    app.state.runtime.analyzer = local_only(kind='106', year=2025, ids=[ID_A], issuer=printed,
                                            text=f'טופס 106 שם המעסיק: {printed}')
    doc_id = upload(client, '106-maya-2025-employer-a.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'review', doc['explanation_code']
    run = last_run(app, doc_id)
    assert not check_failed(run, 'issuer_line') and run.judge_verdict == 'pass'


def test_w12_attempt_counts_per_document(tmp_path):
    app = make_app(tmp_path)
    client = staff_client(app)
    doc_id = upload(client, '106-maya-2025.pdf', 'paper')
    process(client)
    version = detail(client, doc_id)['version']
    assert client.post(f'/api/documents/{doc_id}/reanalyze', json={'version': version}).status_code == 200
    process(client)
    assert [r.attempt for r in runs(app, doc_id)] == [1, 2]


# ---------------------------------------------------------------- verification 6 re-check (W13, W15)

W13 = ['w13-caregiver-employer-id.pdf', 'w13-caregiver-noid.pdf', 'w13-caregiver-passport.pdf']


def test_w13_the_analyzer_reads_an_employers_id_label_as_employer():
    from app.analysis import analyze
    result = analyze((SAMPLES / 'w13-caregiver-employer-id.pdf').read_bytes(), 'application/pdf', 'x.pdf', None)
    assert [(h.value, h.context) for h in result.identifiers] == [(W1_ID, 'employer')]


@pytest.mark.parametrize('name', W13)
def test_w13_a_household_employers_106_is_held_under_enforcement(tmp_path, name):
    app, client, _ = w1_app(tmp_path, reader=False)
    doc_id = upload_sample(client, name)
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['explanation_code'] == 'judge_owner_context'
    run = last_run(app, doc_id)
    assert {'code': 'owner_context', 'ok': False, 'detail_code': 'not_person_context'} in run.judge_checks
    assert run.local['sufficient'] is False


@pytest.mark.parametrize('name', W13)
def test_w13_with_enforcement_off_nothing_changes_but_the_record(tmp_path, name):
    app, client, _ = w1_app(tmp_path, enforce=False, reader=False)
    doc_id = upload_sample(client, name)
    process(client)
    assert detail(client, doc_id)['status'] == 'review'
    run = last_run(app, doc_id)
    assert run.judge_verdict == 'hold' and check_failed(run, 'owner_context')


def test_w13_the_owner_context_check_holds_no_clean_sample():
    """The measurement, kept as a test: across fixtures/he and the valid-ID samples, the owner's
    number never appears only in a non-person context (OCR'd scans lose labels: `unknown`)."""
    from app.analysis import analyze
    owners = {'000000001', '000000002', '000000003', '000000018', W1_ID}
    files = [p for p in sorted(HE.iterdir()) if p.suffix.lower() in ('.pdf', '.jpg', '.png')]
    files += [SAMPLES / 'w1-pension-says-not-106.pdf', SAMPLES / 'w1-106-employee-not-client-spouse-is.pdf',
              SAMPLES / 'w15-106-two-years.pdf']
    mimes = {'.pdf': 'application/pdf', '.jpg': 'image/jpeg', '.png': 'image/png'}
    held = []
    for path in files:
        result = analyze(path.read_bytes(), mimes[path.suffix.lower()], path.name, None)
        for owner in owners:
            if judge.owner_context(result, owner).ok is False:
                held.append(path.name)
    assert held == []


def test_w13_a_reply_that_reads_the_owner_as_another_role_is_a_disagreement(tmp_path):
    answer = reply(kind='106', tax_year=2025, person_id_number=None,
                   id_numbers=[{'number': VALID_ID, 'label': 'תיק ניכויים', 'category': 'deductions_file'}])
    app, api = reader_app(tmp_path, 'verify', Api(ok(answer)))
    client = staff_client(app)
    add_valid_client(client)
    doc_id = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['explanation_code'] == 'model_disagrees'
    assert any('תיק ניכויים' in r for r in doc['suggestion']['reasons'])
    assert {'code': 'reader_agrees', 'ok': False, 'detail_code': 'owner_role'} in last_run(app, doc_id).judge_checks


def test_w13_a_reply_that_reads_the_owner_as_the_person_agrees(tmp_path):
    answer = reply(kind='106', tax_year=2025, person_id_number=VALID_ID,
                   id_numbers=[{'number': VALID_ID, 'label': 'מספר זהות', 'category': 'person_id'}])
    app, _ = reader_app(tmp_path, 'verify', Api(ok(answer)))
    client = staff_client(app)
    add_valid_client(client)
    doc_id = upload(client, '106-unknown-person-2025.pdf', 'paper')
    process(client)
    assert detail(client, doc_id)['status'] == 'review'


def test_w15_two_printed_tax_years_say_so(tmp_path):
    app, client, _ = w1_app(tmp_path, enforce=False, reader=False)
    doc_id = upload_sample(client, 'w15-106-two-years.pdf')
    process(client)
    doc = detail(client, doc_id)
    assert doc['explanation_code'] == 'several_years' and doc['explanation'] == TEXT['several_years']
    assert 'כמה שנות מס' in TEXT['several_years']


# ---------------------------------------------------------------- verify + enforce: a second reading is required

def verify_enforced(tmp_path, api=None, mode='verify', enforce=True, reader=True):
    app = make_app(tmp_path, **(GATE | {'external_mode': mode, 'judge_enforce': enforce}))
    api = api or Api(ok(reply(kind='106', tax_year=2025, person_id_number=VALID_ID)))
    app.state.runtime.external = adapter(api) if reader else None
    client = staff_client(app)
    add_valid_client(client)
    return app, client, api


def clean_upload(client, channel='paper', **form):
    return upload(client, '106-unknown-person-2025.pdf', channel, **form)


def held_for_no_second_reading(app, client, doc_id, detail_code):
    doc = detail(client, doc_id)
    assert doc['status'] == 'needs_matching' and doc['requirement_id'] is None, doc['explanation_code']
    assert doc['explanation_code'] == 'reader_unavailable' and doc['explanation'] == TEXT['reader_unavailable']
    assert doc['suggestion'] and doc['suggestion']['action'] in ('assign', 'add_requirement')
    run = last_run(app, doc_id)
    assert (run.judge_verdict, run.decision_code, run.filed) == ('hold', 'reader_unavailable', False)
    assert {'code': 'reader_available', 'ok': False, 'detail_code': detail_code} in run.judge_checks


@pytest.mark.parametrize('answer,detail_code', [
    (lambda: api_error(401, 'authentication_error'), 'auth'),
    (lambda: api_error(402, 'billing_error'), 'billing'),
    (lambda: api_error(429, 'rate_limit_error'), 'rate_limited'),
    (lambda: api_error(529, 'overloaded_error'), 'overloaded'),
    (lambda: api_error(500, 'api_error'), 'server'),
    (lambda: api_error(400, 'invalid_request_error'), 'rejected'),
    (lambda: httpx.ReadTimeout('slow'), 'timeout'),
    (lambda: httpx.ConnectError('offline'), 'network'),
    (lambda: ok(stop_reason='refusal'), 'refused'),
    (lambda: ok(stop_reason='max_tokens'), 'truncated'),
    (lambda: httpx.Response(200, json=claude_message(None, text='not json')), 'invalid_reply'),
])
def test_verify_enforced_holds_when_no_second_reading_arrives(tmp_path, answer, detail_code):
    app, client, api = verify_enforced(tmp_path, Api(answer()))
    doc_id = clean_upload(client)
    process(client)
    assert len(api.requests) >= 1
    held_for_no_second_reading(app, client, doc_id, detail_code)


def test_verify_enforced_holds_while_the_reader_is_paused(tmp_path):
    app, client, api = verify_enforced(tmp_path, Api(api_error(401, 'authentication_error')))
    upload(client, '106-maya-2025-employer-a.pdf', 'paper')          # rejected key: pause
    process(client)
    doc_id = clean_upload(client)
    process(client)
    assert len(api.requests) == 1
    held_for_no_second_reading(app, client, doc_id, 'paused')


def test_verify_enforced_holds_when_the_merge_fails(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError('synthetic')
    monkeypatch.setattr(pipeline, '_merge_external', broken)
    app, client, _ = verify_enforced(tmp_path)
    doc_id = clean_upload(client)
    process(client)
    held_for_no_second_reading(app, client, doc_id, 'merge_failed')


def test_verify_enforced_holds_when_no_reader_is_running(tmp_path):
    app, client, _ = verify_enforced(tmp_path, reader=False)
    doc_id = clean_upload(client)
    process(client)
    held_for_no_second_reading(app, client, doc_id, 'not_called')


def test_verify_enforced_holds_a_line_chosen_at_upload_too(tmp_path):
    app, client, _ = verify_enforced(tmp_path, Api(api_error(529, 'overloaded_error')))
    with app.state.factory() as db:
        line = db.scalar(select(Requirement).join(Client, Client.identifier == VALID_ID)
                         .where(Requirement.owner_identifier == VALID_ID, Requirement.kind == '106'))
        line_id = line.id
    doc_id = clean_upload(client, requirement_id=line_id)
    process(client)
    doc = detail(client, doc_id)
    assert doc['explanation_code'] == 'reader_unavailable' and doc['suggestion']['requirement_id'] == line_id


def test_verify_enforced_files_when_the_second_reading_agrees(tmp_path):
    app, client, _ = verify_enforced(tmp_path)
    doc_id = clean_upload(client)
    process(client)
    assert detail(client, doc_id)['status'] == 'review'
    assert {'code': 'reader_available', 'ok': True, 'detail_code': 'ok'} in last_run(app, doc_id).judge_checks


@pytest.mark.parametrize('mode,enforce', [('verify', False), ('fallback', True), ('fallback', False)])
def test_without_verify_and_enforcement_a_failed_reader_changes_nothing(tmp_path, mode, enforce):
    app, client, _ = verify_enforced(tmp_path, Api(api_error(529, 'overloaded_error')), mode=mode, enforce=enforce)
    doc_id = clean_upload(client)
    process(client)
    assert detail(client, doc_id)['status'] == 'review'
    assert not any(c['code'] == 'reader_available' for c in last_run(app, doc_id).judge_checks)


def test_documents_the_gate_keeps_local_behave_as_today(tmp_path):
    app, client, api = verify_enforced(tmp_path)
    doc_id = clean_upload(client, channel='whatsapp')          # channel not allowed: never sent
    process(client)
    assert api.requests == [] and detail(client, doc_id)['analysis']['route']['reason'] == 'channel_not_allowed'
    assert detail(client, doc_id)['status'] == 'review'
