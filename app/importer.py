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
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select

from .analysis.facts import id_check_digit_valid
from .contacts import grant_enrolled_contacts
from .db import Audit, Case, Client, ImportBatch, audit
from .integration import fingerprint

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10000          # data rows below the header (W6)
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


# Typographic quotes and Hebrew geresh/gershayim read as the plain ASCII ones (W10).
QUOTES = str.maketrans({'”': '"', '“': '"', '„': '"', '״': '"', '″': '"',
                        '’': "'", '‘': "'", '׳': "'", '′': "'", '`': "'", '´': "'"})


def _header(value) -> str:
    text = '' if value is None else str(value)
    text = re.sub(r'\s+', ' ', text.replace('‏', '').replace('‎', '').translate(QUOTES)).strip()
    return text.rstrip(':').strip()


ID_HEADERS = {_header(h) for h in ID_HEADERS}
FILE_NUMBER_HEADERS = {_header(h) for h in FILE_NUMBER_HEADERS}
NAME_HEADERS = {_header(h) for h in NAME_HEADERS}
PHONE_HEADERS = {_header(h) for h in PHONE_HEADERS}
EMAIL_HEADERS = {_header(h) for h in EMAIL_HEADERS}
# A couple's file: optional partner columns ("ת.ז בן/בת זוג" and a name).
_PARTNER = ('בן זוג', 'בת זוג', 'בן/בת זוג', 'בן או בת זוג', 'בן־זוג', 'בת־זוג')
PARTNER_ID_HEADERS = {_header(f'{id_word} {who}') for id_word in ('ת.ז', 'ת.ז.', 'ת"ז', 'תז', 'תעודת זהות', 'מספר זהות')
                      for who in _PARTNER}
PARTNER_NAME_HEADERS = {_header(f'שם {who}') for who in _PARTNER}
MAX_EMPTY_RUN = 1000      # this many empty rows in a row: the rest of the sheet is formatting only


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
    if compact.isdigit():
        return compact
    # A CSV keeps what a spreadsheet wrote: 31415926.0 or 3.1415926E8, read like the XLSX path (W10).
    if re.fullmatch(r'\d+(\.\d+)?([eE][+]?\d+)?', text):
        try:
            number = Decimal(text)
        except InvalidOperation:
            return None
        if number == number.to_integral_value() and number < 10 ** 12:
            return str(int(number))
    return None


# Why a row of a client list is not imported (`rejected: [{row, reason_code}]`).
REJECT_CODES = ('missing_id', 'invalid_id', 'invalid_check_digit', 'missing_name', 'formula', 'name_too_long',
                'duplicate_id', 'invalid_partner_id', 'partner_clash', 'partner_has_lines')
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
            return _non_empty(book[chosen].iter_rows(values_only=True)), chosen, names
        finally:
            book.close()
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        _fail('unreadable', 'הקובץ אינו בקידוד UTF-8. שמרו אותו כ־CSV UTF-8 או כ־XLSX')
    return _non_empty(csv.reader(StringIO(text))), None, []


def _blank(values) -> bool:
    return not any(_text(x) for x in values)


def _non_empty(rows):
    """[(spreadsheet row number, values)] for rows with something in them (W6).

    Formatted-but-empty rows are skipped and a long run of them ends the sheet. At most
    HEADER_SCAN + MAX_ROWS + 1 rows are kept: enough to tell that the data rows below the
    header are over the limit."""
    kept, empty_run = [], 0
    for number, values in enumerate(rows, start=1):
        values = list(values)
        if _blank(values):
            empty_run += 1
            if empty_run >= MAX_EMPTY_RUN:
                break
            continue
        empty_run = 0
        kept.append((number, values))
        if len(kept) > HEADER_SCAN + MAX_ROWS:
            break
    return kept


def _numbered(table):
    """Accept plain rows (numbered 1, 2, …) or already numbered ones; drop empty rows."""
    if table and isinstance(table[0], tuple) and len(table[0]) == 2 and isinstance(table[0][0], int):
        return [(n, list(v)) for n, v in table if not _blank(v)]
    return [(n, list(v)) for n, v in enumerate(table, start=1) if not _blank(v)]


def _columns(headers, body):
    """Map header positions to fields; None when this row is not a usable header."""
    texts = [_header(h) for h in headers]
    found = {}
    ids = [index for index, text in enumerate(texts) if _id_header(text)]
    if ids:
        found['identifier'] = ids[0]
        found['id_candidates'] = ids
    for index, text in enumerate(texts):
        if index in ids:
            continue
        elif text in NAME_HEADERS and 'name' not in found:
            found['name'] = index
        elif text in PHONE_HEADERS and 'phone' not in found:
            found['phone'] = index
        elif text in EMAIL_HEADERS and 'email' not in found:
            found['email'] = index
        elif text in FILE_NUMBER_HEADERS and 'file_number' not in found:
            found['file_number'] = index
        elif text in PARTNER_ID_HEADERS and 'partner_identifier' not in found:
            found['partner_identifier'] = index
        elif text in PARTNER_NAME_HEADERS and 'partner_name' not in found:
            found['partner_name'] = index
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


def column_letter(index) -> str:
    letters = ''
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _find_header(table, id_column=None):
    """(position in `table`, columns). `table` is numbered rows; the header is one of the first
    HEADER_SCAN non-empty rows. Two ID columns are never chosen between silently (W7)."""
    for position, (_, row) in enumerate(table[:HEADER_SCAN]):
        columns = _columns(row, [values for _, values in table[position + 1:position + 201]])
        if not columns:
            continue
        candidates = columns.pop('id_candidates', [columns['identifier']])
        if id_column:
            wanted = str(id_column).strip().upper()
            chosen = [i for i in candidates if column_letter(i) == wanted]
            if not chosen:
                _fail('bad_id_column', f'בעמודה {wanted} אין כותרת של תעודת זהות. בחרו עמודה אחרת')
            columns['identifier'] = chosen[0]
        elif len(candidates) > 1:
            listed = [{'column': column_letter(i), 'header': _header(row[i])} for i in candidates]
            names = ' ו־'.join(f'{c["column"]} ("{c["header"]}")' for c in listed)
            raise HTTPException(422, {
                'code': 'two_id_columns', 'columns': listed,
                'message': f'בקובץ יש יותר מעמודה אחת של תעודת זהות: עמודות {names}. '
                           'בחרו איזו מהן היא של הלקוח, או שנו בקובץ את הכותרת של העמודה האחרת (למשל "ת.ז בן/בת זוג")'})
        return position, columns
    return None, None


def _parse(table, strict=True, id_column=None):
    """(good rows, rejected [{row, reason_code}], warnings [{row, code}]) from a table whose header is
    somewhere near the top. `strict` (staging) rejects a 9-digit ID with a wrong check digit; otherwise
    (test) it is imported with a warning."""
    table = _numbered(table)
    position, columns = _find_header(table, id_column)
    if columns is None:
        _fail('missing_headers', 'לא מצאנו בקובץ עמודת ת״ז ועמודת שם. בדקו שיש שורת כותרות בראש הגיליון')

    def cell(values, key):
        index = columns.get(key)
        return values[index] if index is not None and index < len(values) else None

    if len(table) - position - 1 > MAX_ROWS:
        _fail('row_count', 'בקובץ יותר מ־10,000 שורות של לקוחות. חלקו אותו לכמה קבצים')
    with_partner = 'partner_identifier' in columns or 'partner_name' in columns
    candidates, rejected = [], []
    for offset, values in table[position + 1:]:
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
        partner = partner_name = None
        if problem is None and with_partner:
            partner, partner_name, problem = _partner(cell(values, 'partner_identifier'),
                                                      _text(cell(values, 'partner_name')), identifier, strict)
        if problem:
            rejected.append({'row': offset, 'reason_code': problem})
            continue
        row = {'identifier': identifier, 'name': name, 'file_number': file_number,
               'phone': _text(cell(values, 'phone'))[:30], 'email': _text(cell(values, 'email'))[:160]}
        if with_partner:
            row |= {'partner_identifier': partner, 'partner_name': partner_name}
        candidates.append((offset, row))
    counts = {}
    for _, row in candidates:
        counts[row['identifier']] = counts.get(row['identifier'], 0) + 1
    partners = {}
    for _, row in candidates:
        if row.get('partner_identifier'):
            partners[row['partner_identifier']] = partners.get(row['partner_identifier'], 0) + 1
    rows = []
    for offset, row in candidates:
        number = row.get('partner_identifier')
        if counts[row['identifier']] > 1:
            rejected.append({'row': offset, 'reason_code': 'duplicate_id'})
        elif number and (number in counts or partners[number] > 1):
            # One number is one person: another row's client, or two rows' partner.
            rejected.append({'row': offset, 'reason_code': 'partner_clash'})
        else:
            rows.append((offset, row))
    rejected.sort(key=lambda r: r['row'])
    kept = {id(row) for _, row in rows}
    warnings = [{'row': offset, 'code': 'check_digit_unverified'} for offset, row in candidates
                if id(row) in kept and not id_check_digit_valid(row['identifier'])]
    return rows, rejected, warnings


def parse(table, strict=True, id_column=None):
    """(good rows, rejected [{row, reason_code}], warnings [{row, code}]); see `_parse`."""
    rows, rejected, warnings = _parse(table, strict, id_column)
    return [row for _, row in rows], rejected, warnings


def _partner(value, name, identifier, strict):
    """(partner number or None, partner name or None, problem or None) for one row."""
    if value is None or not _text(value):
        return None, (name[:120] or None), None
    number, problem = normalize_id(value)
    if problem or (strict and not id_check_digit_valid(number)):
        return None, None, 'invalid_partner_id'
    if number == identifier:
        return None, None, 'partner_clash'
    if name.startswith(FORMULA):
        return None, None, 'formula'
    return number, (name[:120] or None), None


def _clashes_with_office(db, rows, rejected_rows):
    """Drop rows whose numbers another client already holds in the other role."""
    from .people import holder
    kept = []
    for offset, row in rows:
        own = db.scalar(select(Client).where(Client.identifier == row['identifier']))
        clash = None
        held = holder(db, row['identifier'], exclude_client_id=own.id if own else None)
        if held:
            clash = held
        if row.get('partner_identifier'):
            clash = clash or holder(db, row['partner_identifier'], exclude_client_id=own.id if own else None)
        if clash:
            rejected_rows.append({'row': offset, 'reason_code': 'partner_clash'})
        elif own is not None and _replaces_partner_with_lines(db, own, row):
            # W23: the same rule as editing the client: a partner who has lines is not replaced.
            rejected_rows.append({'row': offset, 'reason_code': 'partner_has_lines'})
        else:
            kept.append(row)
    return kept


def _replaces_partner_with_lines(db, client, row) -> bool:
    from .people import lines_of
    new = row.get('partner_identifier')
    old = client.partner_identifier
    return bool(new and old and new != old and lines_of(db, client.id, old))


def preview(db, data, filename, year, sheet=None, strict=True, id_column=None):
    if len(data) > MAX_BYTES:
        _fail('too_large', 'קובץ הייבוא גדול מדי (עד 5 MB)')
    table, chosen, names = _read_table(data, filename, year, sheet)
    if not table:
        _fail('row_count', 'הקובץ ריק')
    numbered, rejected, warnings = _parse(table, strict, id_column)
    rows = _clashes_with_office(db, numbered, rejected)
    rejected.sort(key=lambda r: r['row'])
    if not rows:
        raise HTTPException(422, {'code': 'no_valid_rows', 'rejected': rejected[:500],
                                  'message': 'לא נמצאה בקובץ אף שורה תקינה לייבוא'})
    seen = {r['identifier'] for r in rows}
    old = {x.identifier: x for x in db.scalars(select(Client))}

    def changed(row):
        client = old[row['identifier']]
        return (client.name != row['name'] or (row['file_number'] and row['file_number'] != client.file_number)
                or (row.get('partner_identifier') and row['partner_identifier'] != client.partner_identifier)
                or (row.get('partner_name') and row['partner_name'] != client.partner_name))

    renamed_by_staff = _renamed_by_staff(db)

    def change(row):
        """W11: say when applying replaces a name that staff changed by hand."""
        client = old[row['identifier']]
        by_hand = client.id in renamed_by_staff and client.name != row['name']
        return dict(row) | {'current_name': client.name, 'staff_renamed': by_hand}

    changed_rows = [change(x) for x in rows if x['identifier'] in old and changed(x)]
    diff = {'added': [x for x in rows if x['identifier'] not in old],
            'changed': changed_rows,
            'staff_renamed': sum(1 for x in changed_rows if x['staff_renamed']),
            'absent': [{'identifier': x.identifier, 'name': x.name} for k, x in old.items() if k not in seen],
            'unchanged': sum(1 for x in rows if x['identifier'] in old and not changed(x)),
            'rejected': rejected, 'warnings': warnings,
            'sheet': chosen, 'sheets': names,
            'baseline': baseline(db)}
    batch = ImportBatch(year=year, rows=rows, diff=diff)
    db.add(batch)
    db.commit()
    return batch


def _renamed_by_staff(db) -> set[str]:
    """Clients whose name a staff member edited on the client page."""
    out = set()
    for object_id, details in db.execute(select(Audit.object_id, Audit.details).where(Audit.action == 'client_updated')):
        if 'name' in ((details or {}).get('fields') or []):
            out.add(object_id)
    return out


def apply(db, batch, actor):
    if batch.status == 'applied':
        return batch
    if baseline(db) != batch.diff['baseline']:
        raise HTTPException(409, 'רשימת הלקוחות השתנתה; נדרש ייבוא מקדים מחדש')
    for row in batch.rows:
        client = db.scalar(select(Client).where(Client.identifier == row['identifier']))
        if client is not None and _replaces_partner_with_lines(db, client, row):
            continue        # lines appeared since the preview: nothing about this client changes
        file_number = row.get('file_number') or None
        if not client:
            client = Client(identifier=row['identifier'], name=row['name'], phone=row.get('phone') or '',
                            email=row.get('email') or '', file_number=file_number,
                            partner_identifier=row.get('partner_identifier') or None,
                            partner_name=row.get('partner_name') or None)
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
            # A file without partner columns, or an empty cell, never removes a partner.
            for key in ('partner_identifier', 'partner_name'):
                if row.get(key) and getattr(client, key) != row[key]:
                    setattr(client, key, row[key])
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
