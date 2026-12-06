"""Verification 6 findings W4, W6, W7, W10, W11 (office side). Synthetic data only."""
import io

from openpyxl import Workbook
from openpyxl.styles import PatternFill
from sqlalchemy import select

from app.db import Client, Correction, Document

from test_triage_api import analyzer, assign, connector_doc, detail, process
from test_wet_office import PEOPLE, auto_filed, env, preview, valid_id  # noqa: F401


def xlsx(book):
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def review(c, doc_id, **body):
    d = detail(c, doc_id)
    payload = {'version': d['version'], 'requirement_id': d['requirement_id'], 'decision': 'request_completion',
               'reason': 'חסר עמוד'} | body
    return c.post(f'/api/documents/{doc_id}/review', json=payload)


# ---------------------------------------------------------------- W4

def test_completion_request_only_on_a_document_filed_to_that_line(env):  # noqa: F811
    app, c = env
    waiting = connector_doc(app)
    process(app, c)
    assert detail(c, waiting)['status'] == 'needs_matching'
    r = review(c, waiting, requirement_id='demo-noam-2025-867')
    assert r.status_code == 409 and r.json()['detail']['code'] == 'not_filed_here'
    assert detail(c, waiting)['status'] == 'needs_matching'
    filed, d = auto_filed(app, c)
    r = review(c, filed, requirement_id='demo-maya-2025-provident')       # another line
    assert r.status_code == 409 and r.json()['detail']['code'] == 'not_filed_here'


def test_completion_request_after_a_failed_reading_needs_a_reason(env):  # noqa: F811
    app, c = env
    filed, _ = auto_filed(app, c)
    with app.state.factory() as db:
        db.get(Document, filed).analysis = {}                 # the last reading failed
        db.commit()
    r = review(c, filed)
    assert r.status_code == 409 and r.json()['detail']['code'] == 'identity_override_blocks_request'
    assert 'לא הצלחנו לקרוא' in r.json()['detail']['message']
    r = review(c, filed, override_reason='בדקתי את המסמך בעין, הוא של הלקוחה')
    assert r.status_code == 200, r.text


def test_completion_request_writes_a_correction(env):  # noqa: F811
    app, c = env
    filed, _ = auto_filed(app, c)
    assert review(c, filed).status_code == 200
    with app.state.factory() as db:
        rows = list(db.scalars(select(Correction).where(Correction.document_id == filed)))
    assert [(r.action, r.prior, r.category) for r in rows] == [('request_completion', 'auto', 'none')]


# ---------------------------------------------------------------- W6

def test_formatted_empty_rows_do_not_count_toward_the_limit(env):  # noqa: F811
    _, c = env
    book = Workbook()
    sheet = book.active
    sheet.append(['ת.ז', 'שם'])
    sheet.append([PEOPLE[0], 'א · דוגמה'])
    sheet.append([PEOPLE[1], 'ב · דוגמה'])
    for row in range(4, 10011):
        sheet.cell(row=row, column=1).fill = PatternFill('solid', fgColor='FFFF00')
    r = preview(c, xlsx(book))
    assert r.status_code == 200, r.text
    assert len(r.json()['diff']['added']) == 2


def many_rows(title_rows, data_rows):
    lines = [f'כותרת {n}' for n in range(title_rows)] + ['ת.ז,שם']
    for n in range(data_rows):
        lines.append(f"{valid_id(f'{20000000 + n:08d}')},לקוח {n} · דוגמה")
    return ('\n'.join(lines) + '\n').encode()


def test_title_rows_do_not_count_toward_the_limit(env):  # noqa: F811
    _, c = env
    r = preview(c, many_rows(13, 9995), name='x.csv')
    assert r.status_code == 200, r.text
    assert len(r.json()['diff']['added']) == 9995


def test_more_than_ten_thousand_data_rows_is_refused(env):  # noqa: F811
    _, c = env
    r = preview(c, many_rows(0, 10001), name='x.csv')
    assert r.status_code == 422 and r.json()['detail']['code'] == 'row_count'


# ---------------------------------------------------------------- W7

def two_id_columns():
    book = Workbook()
    sheet = book.active
    sheet.append(['שם', 'ת.ז', 'טלפון', 'ת.ז'])
    sheet.append(['א · דוגמה', PEOPLE[2], '', PEOPLE[0]])       # spouse first, client second
    return xlsx(book)


def test_two_id_columns_are_not_chosen_silently(env):  # noqa: F811
    app, c = env
    r = preview(c, two_id_columns())
    assert r.status_code == 422
    detail_ = r.json()['detail']
    assert detail_['code'] == 'two_id_columns'
    assert 'B' in detail_['message'] and 'D' in detail_['message']
    assert detail_['columns'] == [{'column': 'B', 'header': 'ת.ז'}, {'column': 'D', 'header': 'ת.ז'}]
    r = preview(c, two_id_columns(), id_column='D')
    assert r.status_code == 200, r.text
    assert [x['identifier'] for x in r.json()['diff']['added']] == [PEOPLE[0]]
    r = preview(c, two_id_columns(), id_column='C')
    assert r.status_code == 422 and r.json()['detail']['code'] == 'bad_id_column'


# ---------------------------------------------------------------- W10

def test_typographic_quotes_in_headers():
    from app.importer import parse
    rows, rejected, _ = parse([['ת”ז', 'מס’ תיק', 'שם'], [PEOPLE[0], '17', 'א · דוגמה']])
    assert rows[0]['identifier'] == PEOPLE[0] and rows[0]['file_number'] == '17' and rejected == []
    rows, _, _ = parse([['ת״ז', 'מס׳ תיק', 'שם'], [PEOPLE[0], '18', 'א · דוגמה']])
    assert rows[0]['file_number'] == '18'


def test_csv_float_strings_are_read_like_the_xlsx_path(env):  # noqa: F811
    _, c = env
    whole = int(PEOPLE[0])
    short = valid_id('01234567')
    assert short.startswith('0')
    raw = (f'ת.ז,שם\n{whole}.0,א · דוגמה\n{float(whole):.8E},ב · דוגמה\n{int(short)}.0,ג · דוגמה\n'
           f'{whole}.5,ד · דוגמה\n').encode()
    body = preview(c, raw, name='x.csv').json()
    assert [x['identifier'] for x in body['diff']['added']] == [short]
    assert body['rejected'] == [{'row': 2, 'reason_code': 'duplicate_id'}, {'row': 3, 'reason_code': 'duplicate_id'},
                                {'row': 5, 'reason_code': 'invalid_id'}]


# ---------------------------------------------------------------- W11

def test_preview_says_when_a_name_staff_changed_will_be_replaced(env):  # noqa: F811
    app, c = env
    client = c.get('/api/clients/demo-maya').json()['client']
    r = c.patch('/api/clients/demo-maya', json={'version': client['version'], 'name': 'מאיה לוי-כהן · דוגמה'})
    assert r.status_code == 200, r.text
    raw = 'identifier,name\n000000001,מאיה לוי · דוגמה\n000000002,נועם כהן חדש · דוגמה\n'.encode()
    body = preview(c, raw, name='x.csv').json()
    changed = {x['identifier']: x for x in body['diff']['changed']}
    assert changed['000000001']['staff_renamed'] is True
    assert changed['000000002']['staff_renamed'] is False
    assert changed['000000001']['current_name'] == 'מאיה לוי-כהן · דוגמה'
    assert body['diff']['staff_renamed'] == 1
