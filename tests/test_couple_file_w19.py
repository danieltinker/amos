"""Verification of 7de834c, W16 and W18 to W21: one click must not file a document to the wrong
person on a couple's file, and one number never resolves to two files. Synthetic data only."""
import json
import time

from sqlalchemy import select

from app import analytics
from app.analysis.facts import id_check_digit_valid
from app.analysis.types import IdentifierHit, LocalAnalysis, PageText
from app.db import Document, PipelineRun

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from test_auth_support import detail_code
from test_triage_api import MAYA, assign, detail, process, staff
from test_wet_office import env, paper, preview, valid_id  # noqa: F401
from test_couple_file import PARTNER, set_partner

THIRD = valid_id('40404040')
OTHER = valid_id('70707070')


def reading(hits, kind='106', year=2025, issuer='EMPLOYER-A'):
    """hits: [(number, context)]; the check digit is computed."""
    def run(data, mime, filename, settings):
        found = [IdentifierHit(v, 1, ctx, id_check_digit_valid(v)) for v, ctx in hits]
        return LocalAnalysis(engine='fake', engine_version='9.9', pages=[PageText(1, 'synthetic', 'pdf_text')],
                             kind=kind, year=year, identifiers=found, issuer=issuer, declared_pages=1)
    return run


def couple(c):
    assert set_partner(c).status_code == 200
    r = c.post('/api/cases/demo-maya-2025/requirements', json={'kind': '106', 'owner_identifier': PARTNER,
                                                                'issuer': 'EMPLOYER-A'})
    assert r.status_code == 200, r.text


def document(app, c, hits, **kw):
    doc_id = paper(c)
    process(app, c, reading(hits, **kw))
    return doc_id


@pytest.fixture
def trial(tmp_path):
    """Trial settings for automatic filing: the judge enforces (automatic filing of these documents is
    the judge's business; with enforcement off they file as in 0.2.0, the known and switchable risk)."""
    app = create_app(Settings(data_dir=tmp_path, workers=False, judge_enforce=True))
    with TestClient(app) as client:
        staff(client)
        yield app, client


def no_one_click(d):
    s = d['suggestion']
    assert s['action'] != 'assign' and s['requirement_id'] is None, s


# ---------------------------------------------------------------- W19: both people on one form

def test_w19_partners_form_naming_the_client_as_spouse_asks_which_of_the_two(env):  # noqa: F811
    app, c = env
    couple(c)
    for context in ('person_id', 'unknown'):                     # labelled (d2) or unlabelled (d7)
        doc_id = document(app, c, [(PARTNER, 'person_id'), (MAYA, context)])
        d = detail(c, doc_id)
        assert d['status'] == 'needs_matching'
        assert d['explanation_code'] == 'identity_conflict', d['explanation_code']
        no_one_click(d)
        s = d['suggestion']
        assert s['client']['id'] == 'demo-maya' and s['owner_identifier'] is None
        assert s['both_people'] is True and sorted(s['owners']) == sorted([MAYA, PARTNER])
        assert any('שני בני הזוג' in reason for reason in s['reasons'])
        assert d['identity_warning'] and 'שני אנשים' in d['identity_warning']['text']
        # A click under either person needs the recorded reason.
        for owner in (MAYA, PARTNER):
            r = assign(c, doc_id, owner_identifier=owner)
            assert r.status_code == 409 and detail_code(r) == 'identity_mismatch', (context, owner, r.text)
        r = assign(c, doc_id, owner_identifier=PARTNER, override_reason='בדקתי, הטופס של בן הזוג', new_line=True)
        assert r.status_code == 200, r.text


# ---------------------------------------------------------------- W20: a third person's document

def test_w20_third_persons_form_naming_the_partner_as_spouse_is_not_pre_filled(trial):
    app, c = trial
    couple(c)
    doc_id = document(app, c, [(THIRD, 'person_id'), (PARTNER, 'person_id')])
    d = detail(c, doc_id)
    no_one_click(d)
    r = assign(c, doc_id, owner_identifier=PARTNER)
    assert r.status_code == 409 and detail_code(r) == 'identity_mismatch'


def test_w20_a_number_only_as_employer_never_makes_the_owner(trial):
    app, c = trial
    couple(c)
    for number in (PARTNER, MAYA):                               # a partner exactly as a client
        doc_id = document(app, c, [(THIRD, 'person_id'), (number, 'employer')])
        d = detail(c, doc_id)
        s = d['suggestion']
        assert (s.get('client') or {}).get('id') != 'demo-maya', s
        assert s['action'] == 'new_client' and s['owner_identifier'] == THIRD
        r = assign(c, doc_id, owner_identifier=number)
        assert r.status_code == 409 and detail_code(r) == 'identity_mismatch'


def test_w20_reader_naming_another_owner_needs_a_reason(env):  # noqa: F811
    app, c = env
    couple(c)
    doc_id = document(app, c, [(PARTNER, 'person_id')])
    with app.state.factory() as db:
        doc = db.get(Document, doc_id)
        # The reply: the owner is THIRD; the partner is listed as the employer.
        doc.analysis = {**doc.analysis, 'external': {
            'called': True, 'ok': True, 'outcome': 'ok', 'identifiers': [
                {'value': THIRD, 'category': 'person_id', 'checksum_valid': True, 'label': 'x'},
                {'value': PARTNER, 'category': 'employer_or_business', 'checksum_valid': True, 'label': 'x'}]}}
        db.commit()
    d = detail(c, doc_id)
    if d['status'] == 'review':
        assert c.post(f'/api/documents/{doc_id}/unassign', json={'version': d['version']}).status_code == 200
    r = assign(c, doc_id, owner_identifier=PARTNER)
    assert r.status_code == 409 and detail_code(r) == 'identity_mismatch'


def test_one_persons_own_document_still_files_by_itself_and_by_one_click(env):  # noqa: F811
    app, c = env
    couple(c)
    filed = document(app, c, [(PARTNER, 'person_id'), (OTHER, 'employer')])  # an employer number too
    assert detail(c, filed)['status'] == 'review'
    own = document(app, c, [(MAYA, 'person_id')], kind='provident', issuer='')
    assert detail(c, own)['status'] == 'review'


# ---------------------------------------------------------------- W21: one number, one file

def test_w21_a_number_owning_lines_in_another_file_cannot_become_a_partner(env):  # noqa: F811
    app, c = env
    r = c.post('/api/cases/demo-noam-2025/requirements', json={'kind': '106', 'owner_identifier': THIRD})
    assert r.status_code == 200, r.text
    r = set_partner(c, number=THIRD)
    assert r.status_code == 409 and detail_code(r) == 'identity_in_use'
    assert 'נועם' in r.json()['detail']['message']
    r = c.post('/api/clients', json={'name': 'חדש · דוגמה', 'identifier': THIRD, 'year': 2025})
    assert r.status_code == 409 and detail_code(r) == 'identity_in_use'
    body = preview(c, f'ת.ז,שם\n{THIRD},חדש · דוגמה\n{OTHER},אחר · דוגמה\n'.encode(), name='x.csv').json()
    assert body['rejected'] == [{'row': 2, 'reason_code': 'partner_clash'}]


def test_w21_old_style_lines_in_the_same_file_allow_setting_the_partner(env):  # noqa: F811
    _, c = env
    r = c.post('/api/cases/demo-maya-2025/requirements', json={'kind': '106', 'owner_identifier': PARTNER})
    assert r.status_code == 200
    assert set_partner(c).status_code == 200


def test_w21_a_partner_with_lines_cannot_be_cleared_or_replaced(env):  # noqa: F811
    _, c = env
    couple(c)
    for number in ('', OTHER):
        r = set_partner(c, number=number)
        assert r.status_code == 409 and detail_code(r) == 'partner_in_use', r.text
        assert 'שורות' in r.json()['detail']['message'] and '2025' in r.json()['detail']['message']
    # The name alone may change.
    version = c.get('/api/clients/demo-maya').json()['client']['version']
    r = c.patch('/api/clients/demo-maya', json={'version': version, 'partner_name': 'שם אחר · דוגמה'})
    assert r.status_code == 200 and r.json()['partner_identifier'] == PARTNER
    r = set_partner(c, client_id='demo-dana')
    assert r.status_code == 409 and detail_code(r) == 'identity_in_use'


# ---------------------------------------------------------------- W16, W18

def test_w16_a_judge_hold_counts_only_when_a_filing_was_stopped(env):  # noqa: F811
    app, c = env
    flyer = paper(c)
    held = paper(c)
    with app.state.factory() as db:
        db.add(PipelineRun(document_id=flyer, started_at=time.time(), decision_code='unrecognised', judge_verdict='hold', filed=False))
        db.add(PipelineRun(document_id=held, started_at=time.time(), decision_code='judge_second_person', judge_verdict='hold', filed=False))
        db.commit()
        s = analytics.summary(db)
    assert s['judge']['hold'] == 1


def test_w18_per_kind_reader_tokens_are_hidden_below_three_calls(env, tmp_path):  # noqa: F811
    from app import manage
    app, c = env
    doc = paper(c)
    with app.state.factory() as db:
        db.add(PipelineRun(document_id=doc, started_at=time.time(), local={'kind': 'maternity', 'year': 2025, 'owner_found': True},
                           route_allowed=True, reader_outcome='ok', tokens_in=1000, tokens_out=50,
                           decision_code='judge_owner', judge_verdict='hold'))
        db.commit()
    assert manage.main(['learning-report', '--out', str(tmp_path / 'r')], settings=app.state.settings) == 0
    text = (tmp_path / 'r.json').read_text(encoding='utf-8') + (tmp_path / 'r.md').read_text(encoding='utf-8')
    assert '1050' not in text and '1,050' not in text
    report = json.loads((tmp_path / 'r.json').read_text(encoding='utf-8'))
    maternity = [x for x in report['reader']['by_kind'] if x['kind'] == 'maternity']
    assert maternity and maternity[0]['tokens'] == '<3'


# ---------------------------------------------------------------- 0008 -> 0009 with old-style lines

def _insert(connection, table_name, **values):
    """Insert one row into the table as it stands at this revision, filling NOT NULL columns."""
    import sqlalchemy as sa
    table = sa.Table(table_name, sa.MetaData(), autoload_with=connection)
    row = dict(values)
    for column in table.columns:
        if column.name in row or column.nullable or column.server_default is not None:
            continue
        try:
            kind = column.type.python_type
        except NotImplementedError:
            kind = dict
        row[column.name] = {str: '', int: 0, float: 0.0, bool: False}.get(kind, {})
    connection.execute(table.insert().values(**row))


def test_upgrade_0008_to_0009_keeps_old_style_partner_lines(tmp_path):
    """Runs on the active database (PostgreSQL with TIK_TEST_POSTGRES=1). A partner's line made
    the old way (staff typed the partner's ID with a reason) survives the upgrade unchanged, the
    partner is not set by itself, and setting it afterwards is allowed (same file)."""
    from sqlalchemy.orm import Session
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.db import Client, Requirement, make_engine, run_migrations, current_revision, head_revision
    from app.main import create_app
    settings = Settings(data_dir=tmp_path, workers=False, seed=False).prepare()
    engine = make_engine(settings)
    run_migrations(engine, '0008')
    with engine.begin() as connection:
        _insert(connection, 'clients', id='c1', name='לקוחה · דוגמה', identifier=MAYA, version=1)
        _insert(connection, 'cases', id='c1-2025', client_id='c1', year=2025, version=1, closed=False)
        _insert(connection, 'requirements', id='r-own', case_id='c1-2025', kind='106', label='טופס 106',
                owner_identifier=MAYA, issuer='', status='missing', occurrence=1, version=1)
        _insert(connection, 'requirements', id='r-partner', case_id='c1-2025', kind='106', label='טופס 106',
                owner_identifier=PARTNER, issuer='', status='received', document_id='d1', occurrence=1, version=1)
        _insert(connection, 'documents', id='d1', case_id='c1-2025', filename='a.pdf', sha256='ab',
                mime='application/pdf', byte_count=1, pages=1, source='office', status='review',
                requirement_id='r-partner', version=1, created_at=1.0, assigned_by='staff')
    run_migrations(engine)
    with engine.connect() as connection:
        assert current_revision(connection) == head_revision()
    with Session(engine) as db:
        client = db.get(Client, 'c1')
        assert client.partner_identifier is None and client.partner_name is None
        line = db.get(Requirement, 'r-partner')
        assert (line.owner_identifier, line.status, line.document_id) == (PARTNER, 'received', 'd1')
    url = engine.url.render_as_string(hide_password=False)
    engine.dispose()
    app = create_app(Settings(data_dir=tmp_path, workers=False, seed=False, database_url=url))
    with TestClient(app) as c:
        c.headers['X-CSRF-Token'] = c.post('/api/test/staff-login').json()['csrf']
        r = c.patch('/api/clients/c1', json={'version': 1, 'partner_identifier': PARTNER})
        assert r.status_code == 200, r.text
        r = c.patch('/api/clients/c1', json={'version': 2, 'partner_identifier': ''})
        assert r.status_code == 409 and detail_code(r) == 'partner_in_use'
