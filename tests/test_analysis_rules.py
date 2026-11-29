"""Kind classification rules (spec §4 catalog, §5 Kind)."""
import pytest

from app.analysis import rules
from app.analysis.rules import classify

# Spec §4 catalog ids. 'other' is never assigned by the analyzer.
CATALOG_IDS = ['106', 'pension', 'unemployment', 'reserve_duty', 'maternity', 'retirement', 'nii_exempt',
               '857', 'rent_income', '867', 'provident', 'life_insurance', 'disabled_child', 'id',
               'vehicle_license', 'mandatory_insurance', 'comprehensive_insurance', 'arnona',
               'business_insurance', 'receipt', 'tax_invoice', 'pnl', 'other']

# One short synthetic text per kind: a title line then a detail line.
SAMPLES = {
    '106': 'טופס 106 לשנת המס 2025\nשם המעסיק: דוגמה',
    'pension': 'אישור שנתי על קצבה\nמקבל הקצבה: נועם כהן',
    'unemployment': 'המוסד לביטוח לאומי\nאישור שנתי למס הכנסה - אבטלה',
    'reserve_duty': 'אישור על תשלום תגמולי מילואים\nלשנת 2025',
    'maternity': 'אישור שנתי למס הכנסה\nדמי לידה',
    'retirement': 'טופס 161 - הודעה על פרישה\nמענק פרישה',
    'nii_exempt': 'המוסד לביטוח לאומי\nאישור על תשלום קצבת נכות כללית',
    '857': 'טופס 857\nאישור שנתי על ניכוי מס הכנסה מתשלומים',
    'rent_income': 'הסכם שכירות\nדמי שכירות חודשיים',
    '867': 'אישור מס שנתי - טופס 867\nרווחי הון ודיבידנד',
    'provident': 'אישור שנתי על הפקדות\nקופת גמל',
    'life_insurance': 'ביטוח חיים\nאישור על תשלומי פרמיה',
    'disabled_child': 'אישור על ילד נטול יכולת\nועדה רפואית',
    'id': 'מדינת ישראל - רשות האוכלוסין\nתעודת זהות\nשם האב: דוגמה',
    'vehicle_license': 'רישיון רכב\nמשרד התחבורה',
    'mandatory_insurance': 'תעודת ביטוח חובה\nמספר פוליסה 1',
    'comprehensive_insurance': 'פוליסת ביטוח רכב מקיף\nצד ג',
    'arnona': 'חשבון ארנונה\nמספר נכס 1',
    'business_insurance': 'פוליסת ביטוח בית עסק\nאחריות מקצועית',
    'receipt': 'קבלה מספר 17\nהתקבל מאת: דוגמה',
    'tax_invoice': 'חשבונית מס 3021\nסה"כ לפני מע"מ',
    'pnl': 'דוח רווח והפסד לשנת 2025\nרווח גולמי',
}


def test_every_catalog_kind_has_rules():
    covered = {rule.kind for rule in rules.RULES if rule.kind}
    assert covered == set(CATALOG_IDS) - {'other'}


def test_every_rule_names_a_catalog_kind_and_a_basis():
    for rule in rules.RULES:
        assert rule.kind is None or rule.kind in CATALOG_IDS
        assert rule.basis.strip()
        assert 0 <= rule.weight <= 2.0


@pytest.mark.parametrize('kind', sorted(SAMPLES))
def test_sample_text_is_classified(kind):
    result = classify([SAMPLES[kind]])
    assert result.kind == kind, result.scores
    assert 0 < result.score <= 1
    assert result.evidence


@pytest.mark.parametrize('kind', rules.SYNTHETIC_KINDS)
def test_english_synthetic_format(kind):
    result = classify([f'TIK / SYNTHETIC TEST DOCUMENT\nDocument type: {kind}\nTax year: 2025'])
    assert result.kind == kind


@pytest.mark.parametrize('text', [
    'סכום לתשלום: 106 ₪ בלבד',              # a bare number
    'חייגו 03-106-1234',                    # inside a phone number
    'יתרה: 1,106.00',                       # inside an amount
    'הוראת קבע 106 867 857',                # bare form numbers together
    'טלפון 0501068670',
])
def test_bare_numbers_never_classify(text):
    assert classify([text]).kind is None


@pytest.mark.parametrize('text', [
    'מבצע חורף! מזגנים בהנחה\nמשלוח חינם\nחייגו עכשיו',
    'בברכה,\nדנה רז | סטודיו דוגמה\nנייד: 050-0000003',
    '',
])
def test_unrelated_documents_stay_unclassified(text):
    result = classify([text])
    assert result.kind is None
    assert result.score == 0


def test_close_scores_are_ambiguous():
    result = classify(['פוליסת ביטוח רכב\nכיסויים: ביטוח חובה וביטוח מקיף'])
    assert result.kind is None
    assert any('ambiguous' in warning for warning in result.warnings)


def test_combined_invoice_receipt_is_a_tax_invoice_not_a_receipt():
    result = classify(['חשבונית מס/קבלה מספר 55\nסה"כ לפני מע"מ'])
    assert result.kind == 'tax_invoice'
    assert result.scores.get('receipt') is None


def test_generic_id_label_is_not_an_identity_card():
    result = classify(['שם העובד: מאיה לוי\nמספר תעודת זהות: 000000001'])
    assert result.kind is None


def test_title_low_on_the_page_counts_less():
    filler = '\n'.join(f'שורה {n}' for n in range(12))
    top = classify(['חשבונית מס\n' + filler])
    low = classify([filler + '\nניתן לקבל חשבונית מס בדואר'])
    assert top.kind == 'tax_invoice'
    assert low.kind is None


def test_pension_payers_106_is_pension():
    result = classify(['טופס 106 לפנסיונר לשנת 2025\nמקבל הקצבה: נועם כהן'])
    assert result.kind == 'pension'


def test_a_form_title_with_supporting_phrases_beats_a_passing_mention():
    text = 'טופס 106 לשנת המס 2025\nשם המעסיק: דוגמה\nתיק ניכויים 945000012\nהפקדות לקופת גמל'
    assert classify([text]).kind == '106'


def test_evidence_lists_matched_phrases():
    result = classify(['טופס 867\nרווחי הון'])
    assert result.evidence[:2] == ['טופס 867', 'רווחי הון']
