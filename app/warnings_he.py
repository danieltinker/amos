"""Short Hebrew notes for staff, translated from the analyzer's English warning codes.

The analyzer and the pipeline write short English warnings; they stay as they are in
`analysis.warnings` and `proposal.warnings` (they are codes for support and tests). Staff see
`staff_notes(...)`: one plain Hebrew sentence per distinct warning. Warnings that mean nothing to
a clerk (for example that reversed Hebrew lines were converted) are left out, and an unknown
English warning becomes one generic note rather than raw text.
"""
import re

from .contracts import KINDS

GENERIC = 'הקריאה האוטומטית לא הייתה מלאה; כדאי לבדוק את המסמך בעיון.'
FAILED = 'לא הצלחנו לקרוא את המסמך. אפשר לשייך אותו ידנית.'
EXTERNAL_FAILED = 'קריאה נוספת לא הצליחה כרגע; נשארה הקריאה מהשרת.'
HEBREW = re.compile('[֐-׿]')


def _pages_note(declared: int, found: int) -> str:
    """Agrees with the explanation: a missing page, or extra pages (V11e)."""
    if declared > found:
        return f'במסמך כתוב שיש בו {declared} עמודים, אבל בקובץ יש {found}. ייתכן שחסר עמוד.'
    return f'בקובץ יש {found} עמודים, יותר עמודים ממה שכתוב במסמך ({declared}). ייתכן שצורף עמוד של מסמך אחר.'


def _kind(kind: str) -> str:
    return KINDS.get(kind, 'סוג אחר')


# (pattern, renderer or None to hide the warning from staff)
RULES = [
    (r'^document says (\d+) pages; file has (\d+)', lambda m: _pages_note(int(m[1]), int(m[2]))),
    (r'^ambiguous kind: (\S+) [\d.]+ vs (\S+)',
     lambda m: f'לא ברור אם זה {_kind(m[1])} או {_kind(m[2])}.'),
    (r'^kind not recognised', lambda m: 'לא זיהינו את סוג המסמך.'),
    (r'^also resembles (\S+)', lambda m: f'המסמך דומה גם ל{_kind(m[1])}.'),
    (r'^other tax year also stated: (\d+)', lambda m: f'במסמך מופיעה גם שנת {m[1]}.'),
    (r'^page markers disagree', lambda m: 'מספרי העמודים במסמך אינם עקביים.'),
    (r'^no readable text', lambda m: 'לא הצלחנו לקרוא טקסט מהמסמך.'),
    (r'^text layer of page (\d+) could not be read', lambda m: f'לא הצלחנו לקרוא את עמוד {m[1]}.'),
    (r'^page (\d+) could not be rendered', lambda m: f'לא הצלחנו להציג את עמוד {m[1]}.'),
    (r'^page \d+: \d+ reversed Hebrew lines converted', None),
    (r'^OCR limit reached; pages not read: (.+)$', lambda m: f'עמודים שלא נקראו: {m[1]}.'),
    (r'^OCR timed out on page (\d+)', lambda m: f'קריאת עמוד {m[1]} הסרוק לקחה יותר מדי זמן.'),
    (r'^OCR failed on page (\d+)', lambda m: f'לא הצלחנו לקרוא את עמוד {m[1]} הסרוק.'),
    (r'^OCR (is switched off|unavailable)', lambda m: 'קריאת מסמכים סרוקים אינה פעילה בשרת; יש לבדוק את המסמך ידנית.'),
    (r'^document has (\d+) pages; only the first (\d+) were read',
     lambda m: f'נקראו רק {m[2]} העמודים הראשונים מתוך {m[1]}.'),
    (r'^empty file', lambda m: 'הקובץ ריק.'),
    (r'^declared type', lambda m: 'סוג הקובץ אינו תואם את התוכן שלו.'),
    (r'^external extraction failed', lambda m: EXTERNAL_FAILED),
    (r'^external reading failed', lambda m: EXTERNAL_FAILED),
    (r'^external reading paused', lambda m: 'קריאה נוספת מושהית כרגע; נשארה הקריאה מהשרת.'),
    (r'^external reading skipped: skipped_(size|pages)',
     lambda m: 'הקובץ גדול מדי לקריאה נוספת; נשארה הקריאה מהשרת.'),
    (r'^external reading skipped', lambda m: 'אי אפשר לשלוח את הקובץ הזה לקריאה נוספת; נשארה הקריאה מהשרת.'),
    (r'^external kind not in catalog', None),
    (r'^external \w+ disagrees', lambda m: 'הקריאה הנוספת לא התאימה לקריאה בשרת; נשארה הקריאה מהשרת.'),
    (r'(analysis failed|analysis stopped|analysis could not start|analysis process failed|'
     r'analysis output|engine is not installed|local analysis failed|could not be opened|'
     r'only JPEG and PNG|image too large|page has no size)', lambda m: FAILED),
]
COMPILED = [(re.compile(pattern), render) for pattern, render in RULES]


def note_for(warning: str) -> str | None:
    """One Hebrew sentence for an English warning, or None when staff need not see it."""
    text = (warning or '').strip()
    if not text:
        return None
    if HEBREW.search(text):
        return text
    for pattern, render in COMPILED:
        match = pattern.search(text)
        if match:
            return render(match) if render else None
    return GENERIC


def staff_notes(*warning_lists) -> list[str]:
    """Distinct Hebrew notes, in order, from any number of warning lists."""
    notes = []
    for warnings in warning_lists:
        for warning in warnings or []:
            note = note_for(str(warning))
            if note and note not in notes:
                notes.append(note)
    return notes
