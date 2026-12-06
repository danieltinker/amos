"""v0.3 wet test, office side (spec sections 5 and 6): corrections, staff notes, F3, the importer,
the analytics API and the anonymised learning report. Synthetic data only: the ID numbers below
are generated with a valid check digit and belong to nobody."""
import csv
import io
import json
import logging
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import select

from app import manage
from app.analysis.facts import id_check_digit_valid
from app.config import Settings
from app.db import Audit, Client, Correction, Document, PipelineRun, StaffNote
from app.main import create_app

from test_auth_support import add_user, detail_code, signed_in, staging_app  # noqa: F401
from test_triage_api import MAYA, analyzer, assign, connector_doc, detail, make_pdf, process, staff

NOAM, DANA = '000000002', '000000003'


def valid_id(stem: str) -> str:
    """Nine digits: the eight-digit `stem` plus the check digit that makes it valid."""
    for digit in '0123456789':
        if id_check_digit_valid(stem + digit):
            return stem + digit
    raise AssertionError('no check digit')


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, workers=False))
    with TestClient(app) as client:
        staff(client)
        yield app, client


def paper(c, name='scan.pdf'):
    r = c.post('/api/intake/uploads', data={'upload_id': uuid.uuid4().hex, 'channel': 'paper'},
               files={'file': (name, make_pdf(), 'application/pdf')})
    assert r.status_code == 200, r.text
    return r.json()['receipt_id']


def corrections_of(app, doc_id):
    with app.state.factory() as db:
        return list(db.scalars(select(Correction).where(Correction.document_id == doc_id)
                               .order_by(Correction.at, Correction.id)))


def add_run(app, doc_id, **values):
    values.setdefault('started_at', time.time())
    with app.state.factory() as db:
        run = PipelineRun(document_id=doc_id, **values)
        db.add(run)
        db.commit()
        return run.id


def auto_filed(app, c):
    doc_id = paper(c)
    process(app, c)
    d = detail(c, doc_id)
    assert d['status'] == 'review' and d['assigned_by'] == 'auto'
    return doc_id, d


# ------------------------------------------------------------------------- corrections

def test_approving_an_automatic_filing_unchanged_is_category_none(env):
    app, c = env
    doc_id, d = auto_filed(app, c)
    run_id = add_run(app, doc_id, attempt=1, filed=True, decision_code='auto_filed', judge_verdict='pass')
    r = c.post(f'/api/documents/{doc_id}/review', json={'version': d['version'], 'requirement_id': d['requirement_id'],
                                                        'decision': 'approve', 'confirm_complete': True})
    assert r.status_code == 200, r.text
    [row] = corrections_of(app, doc_id)
    assert (row.action, row.prior, row.category, row.run_id) == ('approve', 'auto', 'none', run_id)
    assert (row.kind_equal, row.year_equal, row.owner_equal, row.line_equal) == (True, True, True, True)
    assert (row.kind_local, row.kind_staff) == ('106', '106') and row.wrong_stages == []


@pytest.mark.parametrize('how', ['unassign', 'dismiss'])
def test_removing_an_automatic_filing_is_should_not_file(env, how):
    app, c = env
    doc_id, d = auto_filed(app, c)
    if how == 'unassign':
        r = c.post(f'/api/documents/{doc_id}/unassign', json={'version': d['version']})
    else:
        r = c.post(f'/api/documents/{doc_id}/dismiss', json={'version': d['version'], 'reason': 'לא שייך בכלל'})
    assert r.status_code == 200, r.text
    [row] = corrections_of(app, doc_id)
    assert (row.action, row.prior, row.category) == (how, 'auto', 'should_not_file')
    assert row.owner_equal is None and 'filing' in row.wrong_stages


def test_moving_an_automatic_filing_records_should_not_file_and_owner_inequality(env):
    app, c = env
    doc_id, d = auto_filed(app, c)
    r = assign(c, doc_id, client_id='demo-dana', override_reason='המסמך הגיע בטעות לתיק אחר')
    assert r.status_code == 200, r.text
    [row] = corrections_of(app, doc_id)
    assert (row.action, row.prior, row.category) == ('move', 'auto', 'should_not_file')
    assert (row.kind_equal, row.year_equal, row.owner_equal, row.line_equal) == (True, True, False, False)
    assert set(row.wrong_stages) >= {'owner', 'filing'}
    # Approving it afterwards still compares with the system's proposal, not with the move.
    d = detail(c, doc_id)
    r = c.post(f'/api/documents/{doc_id}/review', json={
        'version': d['version'], 'requirement_id': d['requirement_id'], 'decision': 'approve', 'confirm_complete': True,
        'override_reason': 'בדקתי מול הלקוחה, המסמך שלה'})
    assert r.status_code == 200, r.text
    rows = corrections_of(app, doc_id)
    assert [(x.action, x.prior, x.category) for x in rows] == [
        ('move', 'auto', 'should_not_file'), ('approve', 'staff', 'wrong_owner')]


def test_staff_filing_with_another_kind_is_wrong_kind(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c)                         # a suggestion: 106 for Maya
    r = assign(c, doc_id, kind='provident')
    assert r.status_code == 200, r.text
    [row] = corrections_of(app, doc_id)
    assert (row.action, row.prior, row.category) == ('assign', 'none', 'wrong_kind')
    assert (row.kind_equal, row.year_equal, row.owner_equal) == (False, True, True)
    assert (row.kind_local, row.kind_staff) == ('106', 'provident') and 'local' in row.wrong_stages


def test_filing_a_document_the_system_could_not_place_is_missed(env):
    app, c = env
    doc_id = connector_doc(app)
    process(app, c, analyzer(kind=None, year=None, ids=()))
    r = assign(c, doc_id)
    assert r.status_code == 200, r.text
    [row] = corrections_of(app, doc_id)
    assert row.category == 'missed' and row.kind_equal is None and row.owner_equal is None
    assert 'not_found' in row.wrong_stages


def test_a_refused_action_writes_no_correction(env):
    app, c = env
    doc_id, d = auto_filed(app, c)
    r = assign(c, doc_id, client_id='demo-dana')            # names Maya: needs a reason
    assert r.status_code == 409
    assert corrections_of(app, doc_id) == []


def test_correction_rows_hold_no_names_numbers_or_text(env):
    app, c = env
    doc_id, d = auto_filed(app, c)
    assign(c, doc_id, client_id='demo-dana', override_reason='המסמך הגיע בטעות לתיק אחר')
    with app.state.factory() as db:
        row = db.scalars(select(Correction)).one()
        values = {col.name: getattr(row, col.name) for col in Correction.__table__.columns}
    flat = json.dumps(values, ensure_ascii=False)
    for secret in (MAYA, DANA, 'מאיה', 'דנה', 'EMPLOYER-A', 'scan.pdf', 'בטעות'):
        assert secret not in flat


# ------------------------------------------------------------------------- F3

def filed_under_override(app, c):
    doc_id = connector_doc(app)
    process(app, c)                                            # Maya's 106
    r = assign(c, doc_id, client_id='demo-dana', override_reason='הלקוחה אישרה בטלפון')
    assert r.status_code == 200, r.text
    return doc_id, detail(c, doc_id)


def test_completion_request_on_an_identity_override_needs_its_own_reason(env):
    app, c = env
    doc_id, d = filed_under_override(app, c)
    assert d['identity_warning']
    body = {'version': d['version'], 'requirement_id': d['requirement_id'], 'decision': 'request_completion',
            'reason': 'חסר עמוד'}
    r = c.post(f'/api/documents/{doc_id}/review', json=body)
    assert r.status_code == 409 and r.json()['detail']['code'] == 'identity_override_blocks_request'
    assert 'ת״ז' in r.json()['detail']['message']
    assert detail(c, doc_id)['status'] == 'review'
    # The panel's confirm path sends the reason.
    r = c.post(f'/api/documents/{doc_id}/review',
               json=body | {'override_reason': 'בקשת השלמה למרות ת״ז של אדם אחר: חסר עמוד'})
    assert r.status_code == 200, r.text
    assert detail(c, doc_id)['status'] == 'needs_completion'
    with app.state.factory() as db:
        entries = [a for a in db.scalars(select(Audit).where(Audit.object_id == doc_id, Audit.action == 'identity_override'))]
    assert any(e.details.get('decision') == 'request_completion' for e in entries)


def test_completion_request_without_another_person_needs_no_reason(env):
    app, c = env
    doc_id, d = auto_filed(app, c)
    r = c.post(f'/api/documents/{doc_id}/review', json={'version': d['version'], 'requirement_id': d['requirement_id'],
                                                        'decision': 'request_completion', 'reason': 'חסר עמוד'})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------------- notes

def test_notes_are_written_by_staff_and_read_by_admins_only(staging_app, caplog):  # noqa: F811
    add_user(staging_app, 'admin.one', role='admin')
    add_user(staging_app, 'staff.two')
    worker = signed_in(staging_app, 'staff.two')
    admin = signed_in(staging_app, 'admin.one')
    secret = 'הערה סודית על לקוח בשם יוסי ' + uuid.uuid4().hex
    with caplog.at_level(logging.DEBUG):
        r = worker.post('/api/notes', json={'text': secret})
    assert r.status_code == 201 and r.json()['status'] == 'open' and r.json()['actor_id']
    note_id = r.json()['id']
    assert secret not in caplog.text
    assert worker.post('/api/notes', json={'text': 'x' * 2001}).status_code == 422
    assert worker.post('/api/notes', json={'text': '   '}).status_code == 422
    r = worker.post('/api/notes', json={'text': 'בעיה', 'document_id': 'missing'})
    assert r.status_code == 404 and detail_code(r) == 'not_found'
    r = worker.get('/api/notes')
    assert r.status_code == 403 and detail_code(r) == 'admin_only'
    assert worker.patch(f'/api/notes/{note_id}', json={'status': 'closed'}).status_code == 403
    notes = admin.get('/api/notes').json()
    assert [n['text'] for n in notes] == [secret] and notes[0]['by_name'] == 'עובדת לדוגמה'
    r = admin.patch(f'/api/notes/{note_id}', json={'status': 'closed'})
    assert r.status_code == 200 and r.json()['status'] == 'closed' and r.json()['closed_by']
    assert admin.get('/api/notes?status=open').json() == []
    assert [n['status'] for n in admin.get('/api/notes').json()] == ['closed']
    assert admin.patch('/api/notes/missing', json={'status': 'closed'}).status_code == 404
    with staging_app.state.factory() as db:
        assert not any(secret in json.dumps(a.details, ensure_ascii=False) for a in db.scalars(select(Audit)))


def test_a_note_may_name_a_document(env):
    app, c = env
    doc_id = connector_doc(app)
    r = c.post('/api/notes', json={'text': 'המערכת שייכה לא נכון', 'document_id': doc_id})
    assert r.status_code == 201
    assert [n['document_id'] for n in c.get(f'/api/notes?document_id={doc_id}').json()] == [doc_id]


# ------------------------------------------------------------------------- importer

PEOPLE = [valid_id(f'{n:08d}') for n in (31415926, 27182818, 16180339, 14142135)]


def short_valid():
    """A valid ID with a leading zero, as Excel stores it: an 8-digit number."""
    for stem in range(1000000, 9999999):
        candidate = valid_id(f'0{stem:07d}')
        if candidate.startswith('0'):
            return candidate
    raise AssertionError


def short_invalid():
    """An 8-digit number whose zero-padded form has a wrong check digit."""
    for n in range(12345670, 12345690):
        if not id_check_digit_valid(f'{n:09d}'):
            return n
    raise AssertionError


def office_workbook():
    """Five yearly sheets; title rows above the header; ID and file number side by side."""
    book = Workbook()
    book.remove(book.active)
    padded = short_valid()
    for year in (2021, 2022, 2023, 2024, 2025):
        sheet = book.create_sheet(f'לקוחות {year}')
        sheet.append([f'רשימת לקוחות לשנת {year}'])
        sheet.append(['משרד לדוגמה בלבד'])
        sheet.append([])
        sheet.append(["מס' תיק", 'תעודת זהות', 'שם הלקוח', 'טלפון'])
        sheet.append([101, int(PEOPLE[0]), f'לקוחה א · דוגמה {year}', '050-0000000'])
        sheet.append([102, PEOPLE[1], 'לקוח ב · דוגמה', None])
        sheet.append([103, int(padded), 'לקוח עם אפס מוביל · דוגמה', None])      # row 7: padded, valid
        sheet.append([104, short_invalid(), 'מספר קצר לא תקין · דוגמה', None])   # row 8: rejected
        sheet.append([105, PEOPLE[2], 'כפול ראשון · דוגמה', None])               # row 9: duplicate
        sheet.append([106, PEOPLE[2], 'כפול שני · דוגמה', None])                 # row 10: duplicate
        sheet.append([107, None, 'בלי מספר · דוגמה', None])                      # row 11: no ID
        sheet.append([108, PEOPLE[3], '', None])                                 # row 12: no name
    book.active = 0
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), padded


def preview(c, data, name='list.xlsx', **form):
    return c.post('/api/imports/preview', data={'year': '2025'} | form, files={'file': (name, data)})


def test_import_reads_the_years_sheet_below_title_rows_and_rejects_only_bad_rows(env):
    app, c = env
    data, padded = office_workbook()
    r = preview(c, data)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['sheet'] == 'לקוחות 2025' and len(body['sheets']) == 5
    assert body['rejected'] == [{'row': 8, 'reason_code': 'invalid_id'}, {'row': 9, 'reason_code': 'duplicate_id'},
                                {'row': 10, 'reason_code': 'duplicate_id'}, {'row': 11, 'reason_code': 'missing_id'},
                                {'row': 12, 'reason_code': 'missing_name'}]
    added = {row['identifier']: row for row in body['diff']['added']}
    assert set(added) == {PEOPLE[0], PEOPLE[1], padded}
    assert added[PEOPLE[0]]['name'] == 'לקוחה א · דוגמה 2025' and added[PEOPLE[0]]['file_number'] == '101'
    assert c.post(f"/api/imports/{body['id']}/apply").status_code == 200
    with app.state.factory() as db:
        imported = {x.identifier: x for x in db.scalars(select(Client))}
    assert imported[padded].file_number == '103' and imported[PEOPLE[1]].file_number == '102'
    assert PEOPLE[2] not in imported and PEOPLE[3] not in imported
    # Nothing was imported that was not previewed and confirmed; the demo clients stay.
    assert {'000000001', '000000002', '000000003'} <= set(imported)


def test_import_sheet_parameter_and_fallback_to_the_active_sheet(env):
    _, c = env
    data, _ = office_workbook()
    r = preview(c, data, sheet='לקוחות 2022')
    assert r.status_code == 200 and r.json()['sheet'] == 'לקוחות 2022'
    assert r.json()['diff']['added'][0]['name'] == 'לקוחה א · דוגמה 2022'
    r = preview(c, data, year='2030')
    assert r.json()['sheet'] == 'לקוחות 2021'               # no 2030 sheet: the active one
    r = preview(c, data, sheet='אין כזה')
    assert r.status_code == 422 and r.json()['detail']['code'] == 'sheet_not_found'


def test_case_number_column_is_the_id_only_when_it_holds_valid_ids():
    from app.importer import parse
    rows, rejected, _ = parse([['מספר תיק', 'שם תיק'], [PEOPLE[0], 'א · דוגמה'], [PEOPLE[1], 'ב · דוגמה']])
    assert [r['identifier'] for r in rows] == PEOPLE[:2] and rejected == []
    rows, _, _ = parse([['תעודת זהות', 'מספר תיק', 'שם'], [PEOPLE[0], '17', 'א · דוגמה']])
    assert rows[0]['identifier'] == PEOPLE[0] and rows[0]['file_number'] == '17'
    with pytest.raises(Exception) as caught:
        parse([['מספר תיק', 'שם'], ['17', 'א · דוגמה'], ['18', 'ב · דוגמה']])
    assert caught.value.detail['code'] == 'missing_headers'


def test_import_never_pads_into_an_invalid_id():
    from app.importer import normalize_id
    assert normalize_id(int(short_valid())) == (short_valid(), None)
    assert normalize_id(short_invalid()) == (None, 'invalid_id')
    assert normalize_id('123') == (None, 'invalid_id')          # 000000123 has a wrong check digit
    assert normalize_id('1234567890') == (None, 'invalid_id')
    assert normalize_id('abc') == (None, 'invalid_id')
    assert normalize_id(None) == (None, 'missing_id')
    assert normalize_id('  ') == (None, 'missing_id')


BAD_NINE = '123456789'          # nine digits, wrong check digit


def check_digit_table():
    """Header plus four rows: valid 9-digit, invalid 9-digit, short valid after padding, short invalid."""
    assert not id_check_digit_valid(BAD_NINE)
    return [['ת.ז', 'שם'], [PEOPLE[0], 'תקין · דוגמה'], [BAD_NINE, 'ספרת ביקורת שגויה · דוגמה'],
            [int(short_valid()), 'קצר תקין · דוגמה'], [short_invalid(), 'קצר לא תקין · דוגמה']]


def test_staging_parse_rejects_a_nine_digit_id_with_a_wrong_check_digit():
    from app.importer import parse
    rows, rejected, warnings = parse(check_digit_table(), strict=True)
    assert [r['identifier'] for r in rows] == [PEOPLE[0], short_valid()]
    assert rejected == [{'row': 3, 'reason_code': 'invalid_check_digit'}, {'row': 5, 'reason_code': 'invalid_id'}]
    assert warnings == []


def test_test_environment_parse_keeps_it_with_a_warning():
    from app.importer import parse
    rows, rejected, warnings = parse(check_digit_table(), strict=False)
    assert [r['identifier'] for r in rows] == [PEOPLE[0], BAD_NINE, short_valid()]
    assert rejected == [{'row': 5, 'reason_code': 'invalid_id'}]
    assert warnings == [{'row': 3, 'code': 'check_digit_unverified'}]


def test_test_environment_import_accepts_it_and_warns(env):
    app, c = env
    raw = f'ת.ז,שם\n{PEOPLE[0]},א · דוגמה\n{BAD_NINE},ב · דוגמה\n'.encode()
    body = preview(c, raw, name='x.csv').json()
    assert body['rejected'] == [] and body['warnings'] == [{'row': 3, 'code': 'check_digit_unverified'}]
    assert {r['identifier'] for r in body['diff']['added']} == {PEOPLE[0], BAD_NINE}
    assert c.post(f"/api/imports/{body['id']}/apply").status_code == 200
    with app.state.factory() as db:
        assert db.scalar(select(Client).where(Client.identifier == BAD_NINE)) is not None


def test_staging_import_rejects_it_and_imports_the_rest(staging_app):  # noqa: F811
    add_user(staging_app, 'staff.two')
    worker = signed_in(staging_app, 'staff.two')
    raw = f'ת.ז,שם\n{PEOPLE[0]},א · דוגמה\n{BAD_NINE},ב · דוגמה\n{int(short_valid())},ג · דוגמה\n'.encode()
    r = worker.post('/api/imports/preview', data={'year': '2025'}, files={'file': ('x.csv', raw)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['rejected'] == [{'row': 3, 'reason_code': 'invalid_check_digit'}] and body['warnings'] == []
    assert worker.post(f"/api/imports/{body['id']}/apply").status_code == 200
    with staging_app.state.factory() as db:
        imported = {x.identifier for x in db.scalars(select(Client))}
    assert imported == {PEOPLE[0], short_valid()}
    only_bad = f'ת.ז,שם\n{BAD_NINE},ב · דוגמה\n'.encode()
    r = worker.post('/api/imports/preview', data={'year': '2025'}, files={'file': ('x.csv', only_bad)})
    assert r.status_code == 422 and detail_code(r) == 'no_valid_rows'


def test_import_warning_codes_have_hebrew_on_the_screen():
    import re
    from app import importer
    from app.config import ROOT
    source = (ROOT / 'frontend' / 'src' / 'lib' / 'codes.ts').read_text(encoding='utf-8')
    table = re.search(r'const IMPORT_WARNING: Table = \{(.*?)\n\};', source, re.S).group(1)
    assert set(re.findall(r"^\s*'?([A-Za-z0-9_]+)'?\s*:", table, re.M)) == set(importer.WARNING_CODES)


def test_csv_with_a_title_row_and_a_bad_row(env):
    _, c = env
    raw = f'רשימה לדוגמה\n\nת.ז,שם\n{PEOPLE[0]},א · דוגמה\n12,ב · דוגמה\n'.encode()
    r = preview(c, raw, name='x.csv')
    assert r.status_code == 200, r.text
    assert [x['identifier'] for x in r.json()['diff']['added']] == [PEOPLE[0]]
    assert r.json()['rejected'] == [{'row': 5, 'reason_code': 'invalid_id'}]


def test_import_with_no_good_row_is_refused(env):
    _, c = env
    r = preview(c, f'ת.ז,שם\n{PEOPLE[0]},א\n{PEOPLE[0]},ב\n'.encode(), name='x.csv')
    assert r.status_code == 422 and r.json()['detail']['code'] == 'no_valid_rows'
    assert r.json()['detail']['rejected'] == [{'row': 2, 'reason_code': 'duplicate_id'},
                                              {'row': 3, 'reason_code': 'duplicate_id'}]


# ------------------------------------------------------------------------- analytics

def seed_measurements(app, c):
    """Three documents: auto-filed then moved, held after a reader call, failed."""
    moved, _ = auto_filed(app, c)
    held = connector_doc(app)
    failed = connector_doc(app)
    process(app, c)
    # The pipeline wrote its own run rows; replace them with hand-made ones so that every number
    # below is known. tests/test_v03_integration.py checks the same summary against real rows.
    with app.state.factory() as db:
        for run in db.scalars(select(PipelineRun).where(PipelineRun.document_id.in_([moved, held, failed]))):
            db.delete(run)
        db.commit()
    now = time.time()
    add_run(app, moved, attempt=1, started_at=now - 5, finished_at=now - 4, channel='paper',
            local={'kind': '106', 'year': 2025, 'owner_found': True}, route_allowed=False,
            route_reason='local_sufficient', judge_verdict='pass',
            judge_checks=[{'code': 'owner_check_digit', 'ok': True}], decision_code='filed', filed=True)
    add_run(app, held, attempt=1, started_at=now - 3, finished_at=now - 1, channel='email',
            local={'kind': '106', 'year': 2025, 'owner_found': True}, route_allowed=True, route_reason='allowed',
            reader_outcome='ok', reader_model='model-x', tokens_in=1200, tokens_out=80, judge_verdict='hold',
            judge_checks=[{'code': 'owner_in_scope', 'ok': False, 'detail_code': 'none'}],
            decision_code='sender_not_authorised')
    add_run(app, failed, attempt=1, started_at=now - 2, finished_at=None, channel='email',
            local={}, route_reason=None, error_stage='analyze', error_type='TimeoutError',
            decision_code='processing_failed')
    r = assign(c, moved, client_id='demo-dana', override_reason='המסמך הגיע בטעות לתיק אחר')
    assert r.status_code == 200, r.text
    return moved, held, failed


def test_analytics_summary_documents_and_csv(env):
    app, c = env
    moved, held, failed = seed_measurements(app, c)
    s = c.get('/api/analytics/summary').json()
    assert (s['documents'], s['auto_filed'], s['held'], s['failed']) == (3, 1, 1, 1)
    assert {'code': 'filed', 'count': 1} in s['by_decision']
    assert s['by_error'] == [{'stage': 'analyze', 'type': 'TimeoutError', 'count': 1}]
    reader = {k: v for k, v in s['reader'].items() if k not in ('fallback_by_kind', 'fallback_min_calls')}
    assert reader == {'calls': 1, 'by_outcome': [{'outcome': 'ok', 'count': 1}], 'tokens_in': 1200,
                      'tokens_out': 80, 'avoided': 1}
    assert s['judge'] == {'pass': 1, 'hold': 1, 'by_check': [{'code': 'owner_in_scope', 'failed': 1},
                                                             {'code': 'owner_check_digit', 'failed': 0}]}
    assert s['corrections']['total'] == 1
    assert s['corrections']['by_category'] == [{'category': 'should_not_file', 'count': 1}]
    assert s['corrections']['by_kind'] == [{'kind': '106', 'total': 1, 'wrong': 1}]
    assert s['timings']['p50_ms'] in (1000, 2000) and s['timings']['p95_ms'] == 2000
    assert c.get('/api/analytics/summary?from=2000-01-01&to=2000-01-02').json()['documents'] == 0
    assert c.get('/api/analytics/summary?from=2026-02-01&to=2026-01-01').status_code == 422
    # The screen sends Unix seconds.
    assert c.get(f'/api/analytics/summary?from={int(time.time()) - 3600}').json()['documents'] == 3
    assert c.get(f'/api/analytics/summary?from=0&to={int(time.time()) - 86400}').json()['documents'] == 0
    assert c.get('/api/analytics/summary?from=yesterday').status_code == 422

    for which, expected in (('failed', failed), ('held', held), ('corrected', moved), ('reader_used', held)):
        body = c.get(f'/api/analytics/documents?filter={which}').json()
        assert [row['document_id'] for row in body['items']] == [expected], which
        assert set(body['items'][0]) == {'document_id', 'received_at', 'channel', 'decision_code',
                                         'judge_verdict', 'reader_outcome', 'category'}
    assert c.get('/api/analytics/documents?filter=corrected').json()['items'][0]['category'] == 'should_not_file'
    page = c.get('/api/analytics/documents?filter=held&limit=1&cursor=0').json()
    assert page['total'] == 1 and page['next_cursor'] is None
    assert c.get('/api/analytics/documents?filter=nope').status_code == 422
    assert c.get('/api/analytics/documents?cursor=x').status_code == 422

    r = c.get('/api/analytics/export.csv')
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/csv')
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip('﻿'))))
    assert [row['record'] for row in rows].count('run') == 3 and [row['record'] for row in rows].count('correction') == 1
    for secret in (MAYA, DANA, 'מאיה', 'דנה', 'EMPLOYER-A', 'mail.pdf', 'scan.pdf', 'בטעות'):
        assert secret not in r.text


def test_analytics_are_for_admins_only(staging_app):  # noqa: F811
    add_user(staging_app, 'admin.one', role='admin')
    add_user(staging_app, 'staff.two')
    worker = signed_in(staging_app, 'staff.two')
    admin = signed_in(staging_app, 'admin.one')
    for path in ('/api/analytics/summary', '/api/analytics/documents', '/api/analytics/export.csv'):
        r = worker.get(path)
        assert r.status_code == 403 and detail_code(r) == 'admin_only', path
        assert admin.get(path).status_code == 200, path


# ------------------------------------------------------------------------- learning report

def test_learning_report_contains_no_seeded_name_number_issuer_file_name_or_note(env, tmp_path):
    app, c = env
    person = valid_id('20240607')
    other = valid_id('19700101')
    with app.state.factory() as db:
        db.add(Client(id='wet-client', name='ישראלה טסטובסקי', identifier=person, file_number='4711'))
        db.commit()
    moved, held, failed = seed_measurements(app, c)
    marked = paper(c, name='תלוש-של-ישראלה-טסטובסקי.pdf')
    process(app, c, analyzer(kind='867', ids=(person, other), issuer='בנק דוגמה סודי'))
    with app.state.factory() as db:
        doc = db.get(Document, marked)
        doc.proposal = {**(doc.proposal or {}), 'issuer': 'בנק דוגמה סודי'}
        db.add(StaffNote(text='הערה פנימית שאסור שתצא: ' + person, actor_id='t'))
        db.commit()
        names = [x.name for x in db.scalars(select(Client))]
        identifiers = [x.identifier for x in db.scalars(select(Client))]
        filenames = [x.filename for x in db.scalars(select(Document))]
        doc_ids = [x.id for x in db.scalars(select(Document))]
    add_run(app, marked, attempt=1, channel='paper', local={'kind': '867', 'year': 2025, 'owner_found': True},
            route_allowed=True, reader_outcome='ok', tokens_in=900, tokens_out=50, judge_verdict='pass',
            decision_code='sender_not_authorised')
    assert c.post(f'/api/documents/{marked}/dismiss',
                  json={'version': detail(c, marked)['version'], 'reason': 'שייך לישראלה טסטובסקי'}).status_code == 200

    out = tmp_path / 'report'
    assert manage.main(['learning-report', '--out', str(out)], settings=app.state.settings) == 0
    text = (tmp_path / 'report.json').read_text(encoding='utf-8') + (tmp_path / 'report.md').read_text(encoding='utf-8')
    report = json.loads((tmp_path / 'report.json').read_text(encoding='utf-8'))
    assert report['totals']['documents'] == 4 and report['totals']['corrections'] == 2
    assert report['reader_only_confirmed']['calls'] == 2
    assert report['reader_only_confirmed']['tokens_in'] == 2100
    assert any(row['staff'] == '106' for row in report['kind_confusion'])
    assert report['wrong_stage_by_category']['should_not_file']['filing'] == 1

    seeded = (names + identifiers + filenames + doc_ids
              + ['ישראלה', 'טסטובסקי', 'EMPLOYER-A', 'בנק דוגמה סודי', '4711', 'הערה פנימית', 'בטעות',
                 'model-x', person, other])
    for secret in seeded:
        assert secret not in text, secret
