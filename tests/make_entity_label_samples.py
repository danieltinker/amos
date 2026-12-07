"""Generate tests/samples/106-entity-label*.pdf: synthetic 106 forms whose employee ID is labelled
"מספר ישות / זהות" (as some payroll systems print it). Invented values; banner says synthetic.
Run: .venv/bin/python tests/make_entity_label_samples.py   (needs requirements-dev.txt)
"""
from pathlib import Path
import importlib.util
import sys

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'tests' / 'samples'
EMPLOYEE = '314159260'          # valid check digit
EMPLOYEE_8 = '27182815'         # 027182815, printed without its leading zero
EMPLOYER_ENTITY = '512345679'   # a company-style number, valid check digit

SAMPLES = {
    '106-entity-label': [
        'טופס 106 — ריכוז נתוני שכר ומס לשנת המס 2025',
        f'שם המעסיק: מעסיק ישות דוגמה בע"מ   מספר ישות: {EMPLOYER_ENTITY}',
        'שם העובד: עובד בדיקה (דוגמה)',
        f'מספר ישות / זהות: {EMPLOYEE}',
        'חודשי עבודה: 12',
        'עמוד 1 מתוך 1'],
    '106-entity-label-8-digits': [
        'טופס 106 — ריכוז נתוני שכר ומס לשנת המס 2025',
        'שם המעסיק: מעסיק ישות דוגמה בע"מ',
        'שם העובד: עובד בדיקה (דוגמה)',
        f"מס' ישות/זהות: {EMPLOYEE_8}",
        'עמוד 1 מתוך 1'],
}


def main():
    spec = importlib.util.spec_from_file_location('he_fixtures', ROOT / 'scripts' / 'generate_he_fixtures.py')
    he = importlib.util.module_from_spec(spec)
    sys.modules['he_fixtures'] = he
    spec.loader.exec_module(he)
    he.OUT = OUT
    for key, lines in SAMPLES.items():
        print('wrote', he.write_pdf(he.Doc(key, [lines], {})).relative_to(ROOT))


if __name__ == '__main__':
    main()
