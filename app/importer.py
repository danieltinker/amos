"""Client-list import: preview, then an explicit apply (spec v0.3 section 5, "Importer").

Office lists are spreadsheets kept by people: title rows above the header, one sheet per year,
the office's own file number beside the ID, IDs that lost their leading zeroes, and the odd bad
row. So:

- the header row is found within the first 15 rows;
- `תעודת זהות`, `ת.ז` (and spellings) are the ID; `מספר תיק` is the ID only when its values are
  9-digit valid IDs; `שם תיק`, `שם הלקוח`, `שם` are the name;
- when an ID column and a file-number column (`מס' תיק`) both exist, the ID is the identifier and
  the file number goes to `clients.file_number`;
- a short number is padded to nine digits only when the padded number has a valid check digit;
- the sheet is the `sheet` parameter, else the sheet whose title contains the import year, else
  the active one;
- bad rows do not reject the file: the preview lists them as `rejected: [{row, reason_code}]`
  (spreadsheet row numbers) and only the good rows are imported, after staff confirm (apply).
  An ID that appears twice is ambiguous, so every row with it is rejected.
"""
from io import BytesIO, StringIO
import csv
import re
import zipfile

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select

from .analysis.facts import id_check_digit_valid
from .contacts import grant_enrolled_contacts
from .db import Case, Client, ImportBatch, audit
from .integration import fingerprint

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10001
HEADER_SCAN = 15

ID_HEADERS = {'תעודת זהות', 'ת.ז', 'תז', 'ת"ז', 'ת״ז', "ת'ז", 'מספר זהות', 'מס זהות', 'identifier'}
CASE_NUMBER = 'מספר תיק'          # the ID when its values are valid IDs, else a file number
FILE_NUMBER_HEADERS = {"מס' תיק", 'מס׳ תיק', 'מס תיק', 'מס. תיק', 'file_number'}
NAME_HEADERS = {'שם תיק', 'שם הלקוח', 'שם לקוח', 'שם', 'name'}
PHONE_HEADERS = {'טלפון', 'נייד', 'טלפון נייד', 'phone'}
EMAIL_HEADERS = {'מייל', 'דוא"ל', 'דוא״ל', 'אימייל', 'email'}
FORMULA = ('=', '+', '-', '@')


def baseline(db):
    return fingerprint(sorted((c.id, c.version) for c in db.scalars(select(Client))))


def _fail(code, message, status=422):
    raise HTTPException(status, {'code': code, 'message': message})


def _header(value) -> str:
    text = '' if value is None else str(value)
    text = re.sub(r'\s+', ' ', text.replace('‏', '').replace('‎', '')).strip()
    return text.rstrip(':').strip()


def _id_header(text):
    return text in ID_HEADERS or text.rstrip('.') in ID_HEADERS


def _digits(value) -> str | None:
    """A cell as a digit string: 12345678, 12345678.0, '012345678', '01234567-8'. None if not a number."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value) if value >= 0 else None
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() and value >= 0 else None
    text = str(value).strip()
    if not text:
        return ''
    compact = re.sub(r'[\s\-]', '', text)
    return compact if compact.isdigit() else None


# Why a row of a client list is not imported (`rejected: [{row, reason_code}]`).
REJECT_CODES = ('missing_id', 'invalid_id', 'invalid_check_digit', 'missing_name', 'formula', 'name_too_long',
                'duplicate_id')
# Rows that are imported but that staff should look at (`warnings: [{row, code}]`).
# `check_digit_unverified`: a 9-digit ID that fails the check digit, accepted only in the test
# environment, whose synthetic clients have such IDs on purpose. In staging that row is rejected
# with `invalid_check_digit`: a client nobody's document could ever match (or the wrong one).
WARNING_CODES = ('check_digit_unverified',)


def normalize_id(value):
    """(identifier, None) or (None, reason_code). Padding never makes up a valid-looking ID."""
    digits = _digits(value)
    if value is None or digits == '':
        return None, 'missing_id'
    if digits is None or len(digits) > 9:
        return None, 'invalid_id'
    if len(digits) == 9:
        return digits, None
    padded = digits.zfill(9)
    if id_check_digit_valid(padded):
        return padded, None
    return None, 'invalid_id'


def _text(value) -> str:
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _read_table(data, filename, year, sheet):
    """(rows, chosen sheet name or None, sheet names)."""
    if filename.lower().endswith('.xlsx'):
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                if sum(i.file_size for i in archive.infolist()) > 30 * 1024 * 1024:
                    raise ValueError('Workbook expansion limit')
            book = load_workbook(BytesIO(data), read_only=True, data_only=True)
        except Exception:
            _fail('unreadable', 'לא הצלחנו לקרוא את הקובץ. שמרו אותו כ־XLSX או CSV ונסו שוב')
        try:
            names = list(book.sheetnames)
            if sheet:
                if sheet not in names:
                    _fail('sheet_not_found', 'הגיליון שנבחר לא נמצא בקובץ')
                chosen = sheet
            else:
                by_year = [n for n in names if str(year) in n]
                chosen = by_year[0] if by_year else book.active.title
            table = []
            for row in book[chosen].iter_rows(values_only=True):
                table.append(list(row))
                if len(table) > MAX_ROWS:
                    break
            return table, chosen, names
        finally:
            book.close()
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        _fail('unreadable', 'הקובץ אינו בקידוד UTF-8. שמרו אותו כ־CSV UTF-8 או כ־XLSX')
    return list(csv.reader(StringIO(text))), None, []


def _columns(headers, body):
    """Map header positions to fields; None when this row is not a usable header."""
    texts = [_header(h) for h in headers]
    found = {}
    for index, text in enumerate(texts):
        if _id_header(text) and 'identifier' not in found:
            found['identifier'] = index
        elif text in NAME_HEADERS and 'name' not in found:
            found['name'] = index
        elif text in PHONE_HEADERS and 'phone' not in found:
            found['phone'] = index
        elif text in EMAIL_HEADERS and 'email' not in found:
            found['email'] = index
        elif text in FILE_NUMBER_HEADERS and 'file_number' not in found:
            found['file_number'] = index
    case_number = next((i for i, t in enumerate(texts) if t == CASE_NUMBER), None)
    if case_number is not None:
        if 'identifier' not in found and _mostly_valid_ids(body, case_number):
            found['identifier'] = case_number
        elif 'file_number' not in found:
            found['file_number'] = case_number
    if 'identifier' not in found or 'name' not in found:
        return None
    return found


def _mostly_valid_ids(body, index):
    values = [row[index] for row in body if index < len(row) and _text(row[index])]
    if not values:
        return False
    valid = sum(1 for v in values if normalize_id(v)[0] and id_check_digit_valid(normalize_id(v)[0]))
    return valid * 2 > len(values)


def _find_header(table):
    for position, row in enumerate(table[:HEADER_SCAN]):
        columns = _columns(row, table[position + 1:position + 201])
        if columns:
            return position, columns
    return None, None


def parse(table, strict=True):
    """(good rows, rejected [{row, reason_code}], warnings [{row, code}]) from a table whose header is
    somewhere near the top. `strict` (staging) rejects a 9-digit ID with a wrong check digit; otherwise
    (test) it is imported with a warning."""
    position, columns = _find_header(table)
    if columns is None:
        _fail('missing_headers', 'לא מצאנו בקובץ עמודת ת״ז ועמודת שם. בדקו שיש שורת כותרות בראש הגיליון')

    def cell(values, key):
        index = columns.get(key)
        return values[index] if index is not None and index < len(values) else None

    candidates, rejected = [], []
    for offset, values in enumerate(table[position + 1:], start=position + 2):
        if not any(_text(x) for x in values):
            continue
        identifier, problem = normalize_id(cell(values, 'identifier'))
        unverified = problem is None and not id_check_digit_valid(identifier)
        if unverified and strict:
            problem = 'invalid_check_digit'
        name = _text(cell(values, 'name'))
        file_number = _text(cell(values, 'file_number'))[:50] or None
        if problem is None and not name:
            problem = 'missing_name'
        if problem is None and (name.startswith(FORMULA) or (file_number or '').startswith(FORMULA)):
            problem = 'formula'
        if problem is None and len(name) > 120:
            problem = 'name_too_long'
        if problem:
            rejected.append({'row': offset, 'reason_code': problem})
            continue
        candidates.append((offset, {'identifier': identifier, 'name': name, 'file_number': file_number,
                                    'phone': _text(cell(values, 'phone'))[:30],
                                    'email': _text(cell(values, 'email'))[:160]}))
    counts = {}
    for _, row in candidates:
        counts[row['identifier']] = counts.get(row['identifier'], 0) + 1
    rows = []
    for offset, row in candidates:
        if counts[row['identifier']] > 1:
            rejected.append({'row': offset, 'reason_code': 'duplicate_id'})
        else:
            rows.append(row)
    rejected.sort(key=lambda r: r['row'])
    kept = {id(row) for row in rows}
    warnings = [{'row': offset, 'code': 'check_digit_unverified'} for offset, row in candidates
                if id(row) in kept and not id_check_digit_valid(row['identifier'])]
    return rows, rejected, warnings


def preview(db, data, filename, year, sheet=None, strict=True):
    if len(data) > MAX_BYTES:
        _fail('too_large', 'קובץ הייבוא גדול מדי (עד 5 MB)')
    table, chosen, names = _read_table(data, filename, year, sheet)
    if not table or len(table) > MAX_ROWS:
        _fail('row_count', 'הקובץ ריק או ארוך מדי (עד 10,000 שורות)')
    rows, rejected, warnings = parse(table, strict)
    if not rows:
        raise HTTPException(422, {'code': 'no_valid_rows', 'rejected': rejected[:500],
                                  'message': 'לא נמצאה בקובץ אף שורה תקינה לייבוא'})
    seen = {r['identifier'] for r in rows}
    old = {x.identifier: x for x in db.scalars(select(Client))}

    def changed(row):
        client = old[row['identifier']]
        return client.name != row['name'] or (row['file_number'] and row['file_number'] != client.file_number)

    diff = {'added': [x for x in rows if x['identifier'] not in old],
            'changed': [x for x in rows if x['identifier'] in old and changed(x)],
            'absent': [{'identifier': x.identifier, 'name': x.name} for k, x in old.items() if k not in seen],
            'unchanged': sum(1 for x in rows if x['identifier'] in old and not changed(x)),
            'rejected': rejected, 'warnings': warnings,
            'sheet': chosen, 'sheets': names,
            'baseline': baseline(db)}
    batch = ImportBatch(year=year, rows=rows, diff=diff)
    db.add(batch)
    db.commit()
    return batch


def apply(db, batch, actor):
    if batch.status == 'applied':
        return batch
    if baseline(db) != batch.diff['baseline']:
        raise HTTPException(409, 'רשימת הלקוחות השתנתה; נדרש ייבוא מקדים מחדש')
    for row in batch.rows:
        client = db.scalar(select(Client).where(Client.identifier == row['identifier']))
        file_number = row.get('file_number') or None
        if not client:
            client = Client(identifier=row['identifier'], name=row['name'], phone=row.get('phone') or '',
                            email=row.get('email') or '', file_number=file_number)
            db.add(client)
            db.flush()
        else:
            touched = False
            if client.name != row['name']:
                client.name = row['name']
                touched = True
            if file_number and client.file_number != file_number:
                client.file_number = file_number
                touched = True
            if touched:
                client.version += 1
        if not db.scalar(select(Case).where(Case.client_id == client.id, Case.year == batch.year)):
            case = Case(client_id=client.id, year=batch.year)
            db.add(case)
            db.flush()
            grant_enrolled_contacts(db, case)
    batch.status = 'applied'
    audit(db, actor, 'import_applied', batch.id, added=len(batch.diff['added']),
          absent_retained=len(batch.diff['absent']), rejected=len(batch.diff.get('rejected') or []))
    db.commit()
    return batch
