"""Generate app/samples/reader-check-106.pdf, the synthetic sample `check-reader` sends.

It ships inside the app package because the staging image has no fixtures/ directory. Every
value is invented; the person's ID number belongs to no demo client. The banner says it is
synthetic. Run: .venv/bin/python tests/make_reader_sample.py   (needs requirements-dev.txt)
"""
from pathlib import Path
import importlib.util
import json
import sys

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'app' / 'samples' / 'reader-check-106.pdf'
EXPECTED = ROOT / 'app' / 'samples' / 'reader-check-106.json'

# The same values the self-test expects back (app/selftest.py reads the JSON file).
SAMPLE = {
    'kind': '106',
    'year': 2025,
    'owner_identifier': '000000018',     # valid check digit, no demo client has it
    'issuer': 'מאפיית הבדיקה דוגמה בע"מ',
    'deductions_file': '945000079',
    'pages': 1,
}


def lines():
    return [
        'טופס 106 — ריכוז נתוני שכר ומס לשנת המס 2025',
        f'שם המעסיק: {SAMPLE["issuer"]}',
        f'מספר תיק ניכויים: {SAMPLE["deductions_file"]}',
        'שם העובד: עובד בדיקה (דוגמה)',
        f'מספר זהות: {SAMPLE["owner_identifier"]}',
        'תקופת עבודה: 01/2025 עד 12/2025',
        'חודשי עבודה: 12',
        'סך הכנסה ממשכורת (דוגמה): 100,000',
        'מס הכנסה שנוכה (דוגמה): 5,000',
        'הסכומים במסמך זה אינם נתונים אמיתיים',
        'עמוד 1 מתוך 1',
    ]


def main():
    spec = importlib.util.spec_from_file_location('he_fixtures', ROOT / 'scripts' / 'generate_he_fixtures.py')
    he = importlib.util.module_from_spec(spec)
    sys.modules['he_fixtures'] = he
    spec.loader.exec_module(he)
    OUT.parent.mkdir(exist_ok=True)
    he.OUT = OUT.parent
    doc = he.Doc('reader-check-106', [lines()], {})
    path = he.write_pdf(doc)
    assert path == OUT, path
    EXPECTED.write_text(json.dumps(SAMPLE, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'wrote {OUT.relative_to(ROOT)} and {EXPECTED.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
