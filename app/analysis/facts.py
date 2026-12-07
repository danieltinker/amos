"""Tax year, identifiers, issuer, synthetic fields and page markers from logical-order page text."""
from collections import Counter
from dataclasses import dataclass
import datetime
import re

from .types import FieldHit, IdentifierHit, normalize

_HEB = 'א-ת'
EARLIEST_YEAR = 2000

# ---------------------------------------------------------------- tax year

_EXPLICIT_YEAR = re.compile(
    r'(?:(?<![' + _HEB + r'])[לב]?שנת\s*(?:ה)?מס|(?<![' + _HEB + r'])לשנת|tax\s*year|for\s*the\s*year)'
    r'\s*[:\-]?\s*((?:19|20)\d\d)(?!\d)')
_ANY_YEAR = re.compile(r'(?<!\d)((?:19|20)\d\d)(?!\d)(?![.,]\d)')
_FILENAME_YEAR = re.compile(r'(?<!\d)(20\d\d)(?!\d)')


@dataclass
class YearResult:
    year: int | None
    evidence: str
    warnings: list[str]


def _plausible(year: int) -> bool:
    return EARLIEST_YEAR <= year <= datetime.date.today().year + 1


def find_year(page_texts: list[str], filename: str = '') -> YearResult:
    explicit = Counter()
    explicit_snippet = {}
    loose = Counter()
    for text in page_texts:
        normalized = normalize(text)
        for match in _EXPLICIT_YEAR.finditer(normalized):
            year = int(match.group(1))
            if _plausible(year):
                explicit[year] += 1
                explicit_snippet.setdefault(year, match.group(0))
        for match in _ANY_YEAR.finditer(normalized):
            year = int(match.group(1))
            if _plausible(year):
                loose[year] += 1
    if explicit:
        ranked = explicit.most_common()
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            years = ', '.join(str(year) for year, _ in ranked[:3])
            return YearResult(None, '', [f'several tax years stated: {years}'])
        year = ranked[0][0]
        warnings = []
        if len(ranked) > 1:
            warnings.append(f'other tax year also stated: {ranked[1][0]}')
        return YearResult(year, explicit_snippet[year], warnings)
    if loose:
        ranked = loose.most_common()
        top_year, top_count = ranked[0]
        second_count = ranked[1][1] if len(ranked) > 1 else 0
        if top_count >= 2 * second_count and top_count > second_count:
            return YearResult(top_year, f'most frequent year in the text ({top_count}x)', [])
        return YearResult(None, '', ['no single tax year in the text'])
    name_match = _FILENAME_YEAR.search(filename or '')
    if name_match and _plausible(int(name_match.group(1))):
        year = int(name_match.group(1))
        return YearResult(year, f'file name only: {filename[:80]}', ['tax year taken from the file name only'])
    return YearResult(None, '', [])


# ---------------------------------------------------------------- identifiers

_LABELS = [
    # "מספר ישות / זהות" (and "מס' ישות/זהות", "מס. זהות/ישות", "מספר ישות"): payroll systems print it
    # for the employee's ID, but an entity number can also be a company's. Listed first: it ends
    # where a bare "זהות" label ends, and the first listed wins a tie. `find_identifiers` then
    # decides between person, employer and unknown (`_entity_context`).
    ('entity', r'(?:מספר|מס\s?[\'".]?)\s*(?:ישות\s*(?:/\s*זהות)?|זהות\s*/\s*ישות)(?![' + _HEB + r'])'),
    ('person_id', r'(?<![' + _HEB + r'])[ה]?ת\s?[."\']?\s?ז(?![' + _HEB + r'])|תעודת\s*זהות|מספר\s*זהות|'
                  r'מס[\'"]?\s*זהות|(?<![' + _HEB + r'])זהות|owner\s*test\s*identifier|identity|'
                  r'(?<![a-z])id(?:\s*(?:no|number))?(?![a-z])'),
    # An ID number labelled as the employer's ("ת.ז מעסיק", "מספר זהות של המעסיק"): ends after the
    # person label, so it wins over it (verification 6, W13: a household employer's 106).
    ('employer', r'(?:ת\s?[."\']?\s?ז|זהות|ישות|מספר)\s*(?:/\s*(?:זהות|ישות)\s*)?(?:של\s*)?ה?מעסיק(?![' + _HEB + r'])'),
    ('deductions_file', r'תיק\s*(?:ה)?ניכויים'),
    ('company', r'(?<![' + _HEB + r'])ח\s?[."\']?\s?פ(?![' + _HEB + r'])|עוסק\s*מורשה|'
                r'(?<![' + _HEB + r'])ע\s?[."\']\s?מ(?![' + _HEB + r'])|מספר\s*עוסק|'
                r'(?<![' + _HEB + r'])ע\s?[."\']\s?ר(?![' + _HEB + r'])|מספר\s*חברה|company\s*(?:no|number)|'
                r'vat\s*(?:no|number)'),
    ('phone', r'טלפון|(?<![' + _HEB + r'])טל[\'".]|פקס|נייד|phone|(?<![a-z])tel(?![a-z])|fax|mobile'),
]
_LABEL_REGEX = [(context, re.compile(pattern)) for context, pattern in _LABELS]
_NINE = re.compile(r'(?<![\d.,])(\d{9}|\d{8}-\d)(?![\d])(?![.,]\d)')
_EIGHT = re.compile(r'(?<![\d.,\-])(\d{8})(?![\d\-])(?![.,]\d)')
LABEL_WINDOW = 45


def id_check_digit_valid(value: str) -> bool:
    """Israeli ID check digit (weights 1,2,1,2...; two-digit products are summed)."""
    if len(value) != 9 or not value.isdigit() or value == '000000000':
        return False
    total = 0
    for index, char in enumerate(value):
        product = int(char) * (1 + index % 2)
        total += product - 9 if product > 9 else product
    return total % 10 == 0


def _last_label(segment: str) -> tuple[str | None, int]:
    """Context of the label that ends last in the segment, and where it ends."""
    best_context = None
    best_position = -1
    for context, regex in _LABEL_REGEX:
        for match in regex.finditer(segment):
            if match.end() > best_position:
                best_position = match.end()
                best_context = context
    return best_context, best_position


def _nearest_label(text: str, start: int, end: int) -> str | None:
    """Context of the closest label before the token on its line.

    When the token starts its line, a label that ends the previous line counts too (a label cell
    above its value). Failing both, a label right after the token on the same line counts.
    """
    line_start = text.rfind('\n', 0, start) + 1
    before = text[max(line_start, start - LABEL_WINDOW):start]
    context, _ = _last_label(before)
    if context:
        return context
    if not before.strip() and line_start > 0:
        previous_start = text.rfind('\n', 0, line_start - 1) + 1
        previous_tail = text[max(previous_start, line_start - 1 - 25):line_start - 1]
        context, position = _last_label(previous_tail)
        if context and not previous_tail[position:].strip(' :.-'):
            return context
    line_end = text.find('\n', end)
    after = text[end:min(end + 15, line_end if line_end >= 0 else len(text))]
    context, _ = _last_label(after)
    return context


def _snippet(text: str, start: int, end: int) -> str:
    piece = text[max(0, start - 40):end + 30]
    return re.sub(r'\s+', ' ', piece).strip()[:80]


_EMPLOYER_NEIGHBOURS = re.compile(r'מעסיק|ניכויים|ח\s?[."\']?\s?פ(?![' + _HEB + r'])|עוסק|חברה|company|employer')


def _entity_context(text: str, start: int, value: str) -> str:
    """An "entity number" label: the person's ID when the number passes the ID check digit and no
    employer, deductions-file or company label stands earlier on the same line (a payroll 106
    prints "שם המעסיק: …  מספר ישות: …" for the employer); otherwise `employer` or `unknown`."""
    line_start = text.rfind('\n', 0, start) + 1
    if _EMPLOYER_NEIGHBOURS.search(text[line_start:start]):
        return 'employer'
    return 'person_id' if id_check_digit_valid(value) else 'unknown'


def find_identifiers(page_texts: list[str]) -> list[IdentifierHit]:
    hits: dict[tuple[str, int], IdentifierHit] = {}
    order: dict[tuple[str, int], int] = {}
    for page_number, raw_text in enumerate(page_texts, start=1):
        text = '\n'.join(normalize(line) for line in raw_text.split('\n'))
        candidates = []
        for match in _NINE.finditer(text):
            candidates.append((match.start(), match.end(), match.group(1).replace('-', ''), False))
        for match in _EIGHT.finditer(text):
            candidates.append((match.start(), match.end(), '0' + match.group(1), True))
        for start, end, value, padded in candidates:
            context = _nearest_label(text, start, end)
            if context == 'entity':
                context = _entity_context(text, start, value)
            if padded and context != 'person_id':
                continue
            if context == 'phone' and value.startswith('0') and not padded:
                continue
            if context == 'phone':
                context = 'unknown'
            hit = IdentifierHit(value=value, page=page_number, context=context or 'unknown',
                                checksum_valid=id_check_digit_valid(value),
                                snippet=_snippet(text, start, end))
            key = (value, page_number)
            existing = hits.get(key)
            if existing is None or (existing.context == 'unknown' and hit.context != 'unknown'):
                hits[key] = hit
                order.setdefault(key, start)
    return sorted(hits.values(), key=lambda hit: (hit.page, order[(hit.value, hit.page)]))


# ---------------------------------------------------------------- issuer

_ISSUER_LABEL = re.compile(
    r'(?:שם\s*(?:ה)?מעסיק|שם\s*הקופה|שם\s*הקרן|שם\s*(?:ה)?חברה\s*המנהלת|החברה\s*המנהלת|שם\s*הבנק|'
    r'שם\s*(?:ה)?משלם|שם\s*המבטח|חברת\s*הביטוח|שם\s*המנפיק|שם\s*העוסק|שם\s*הרשות|issuer|employer)'
    r'\s*:?\s*'
    r'|(?<![' + _HEB + r'])(?:המעסיק|הבנק|המשלם|המבטח)\s*:\s*', re.IGNORECASE)
_ISSUER_STOP = re.compile(
    r'\s{3,}|\s(?:תיק|מספר|מס[\'"]|ח\s?[."\']\s?פ|ת\s?[."\']\s?ז|כתובת|טלפון|tax|page|document|owner)(?![a-zA-Z])'
    r'|\d{5,}', re.IGNORECASE)
_HAS_LETTER = re.compile(r'[A-Za-z' + _HEB + r']')
# scripts/generate_fixtures.py prints this placeholder when a fixture has no issuer.
SYNTHETIC_NO_ISSUER = 'TEST PROVIDER'


def find_issuer(page_texts: list[str]) -> str | None:
    for text in page_texts:
        for line in text.split('\n'):
            match = _ISSUER_LABEL.search(line)
            if not match:
                continue
            rest = line[match.end():]
            stop = _ISSUER_STOP.search(rest)
            if stop:
                rest = rest[:stop.start()]
            value = re.sub(r'\s+', ' ', rest).strip(' :;,.-|')
            if value.upper() == SYNTHETIC_NO_ISSUER:
                return None
            if 2 <= len(value) <= 80 and _HAS_LETTER.search(value):
                return value
    return None


# ---------------------------------------------------------------- synthetic fields and page markers

_SYNTHETIC_FIELD = re.compile(r'source\s+field\s+([0-9A-Za-z]+|-)\s*:\s*(\d[\d,]*(?:\.\d+)?)', re.IGNORECASE)
_PAGE_MARKER = re.compile(r'(?:עמוד|דף|page)\s*(\d{1,3})\s*(?:מתוך|of)\s*(\d{1,3})(?!\d)', re.IGNORECASE)


def find_fields(page_texts: list[str]) -> list[FieldHit]:
    """Only the synthetic 'Source field 158: 120000.00' lines. Real layouts are not guessed."""
    fields = []
    for page_number, text in enumerate(page_texts, start=1):
        for line in text.split('\n'):
            for match in _SYNTHETIC_FIELD.finditer(line):
                code = match.group(1)
                source_code = None if code == '-' else code
                fields.append(FieldHit(label=f'Source field {code}', value=match.group(2), page=page_number,
                                       evidence=line.strip()[:200], source_code=source_code))
    return fields


def find_declared_pages(page_texts: list[str]) -> tuple[int | None, list[str]]:
    totals = set()
    for text in page_texts:
        for match in _PAGE_MARKER.finditer(normalize(text)):
            current = int(match.group(1))
            total = int(match.group(2))
            if 1 <= current <= total <= 500:
                totals.add(total)
    if not totals:
        return None, []
    warnings = []
    if len(totals) > 1:
        warnings.append('page markers disagree: ' + ', '.join(str(t) for t in sorted(totals)))
    return max(totals), warnings
