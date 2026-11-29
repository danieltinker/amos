"""Hebrew reading order: visual-order detection and conversion."""
import pytest

from app.analysis.bidi import (order_evidence, repair_reversed_lines, visual_line_to_logical,
                               visual_to_logical_rtl)

# (logical, visual as it sits on a page read left to right). Visual strings are written by hand so
# the test does not depend on a bidi library.
PAIRS = [
    ('עמוד 1 מתוך 2', '2 ךותמ 1 דומע'),
    ('טופס 106 לשנת המס 2025', '2025 סמה תנשל 106 ספוט'),
    ('מספר זהות: 000000001', '000000001 :תוהז רפסמ'),
    ('שם המעסיק: Intel Electronics בע"מ', 'מ"עב Intel Electronics :קיסעמה םש'),
    ('סכום: 120,000.00', '120,000.00 :םוכס'),
    ('מע"מ 18%: 180.00', '180.00 :18% מ"עמ'),
    ('המוסד לביטוח לאומי (דוגמה)', '(המגוד) ימואל חוטיבל דסומה'),
]


@pytest.mark.parametrize('logical, visual', PAIRS)
def test_visual_line_converts_to_logical(logical, visual):
    assert visual_line_to_logical(visual) == logical


@pytest.mark.parametrize('logical, visual', PAIRS)
def test_conversion_is_an_involution(logical, visual):
    assert visual_to_logical_rtl(visual_to_logical_rtl(visual)) == visual


def test_latin_line_is_untouched():
    assert visual_line_to_logical('Document type: 106') == 'Document type: 106'


def test_left_to_right_line_reverses_only_hebrew_runs():
    assert visual_line_to_logical('Issuer: EXAMPLE HOLDINGS LTD המגוד') == 'Issuer: EXAMPLE HOLDINGS LTD דוגמה'
    assert visual_line_to_logical('Owner test identifier: 000000001') == 'Owner test identifier: 000000001'


def test_final_letters_vote():
    reversed_votes, logical_votes = order_evidence('ךותמ םולש')
    assert reversed_votes > logical_votes
    reversed_votes, logical_votes = order_evidence('מתוך שלום')
    assert logical_votes > reversed_votes


def test_repair_converts_reversed_lines_and_keeps_logical_ones():
    text = '\n'.join(['2025 סמה תנשל 106 ספוט', 'שם העובד: מאיה לוי', 'Page 1 of 2'])
    repaired, converted = repair_reversed_lines(text)
    assert repaired.split('\n') == ['טופס 106 לשנת המס 2025', 'שם העובד: מאיה לוי', 'Page 1 of 2']
    assert converted == 1


def test_lines_without_evidence_follow_the_page_majority():
    # "הדיל" has no final letter and no common word: it follows the reversed majority.
    text = '\n'.join(['2 ךותמ 1 דומע', 'הדיל', 'סמה תנש'])
    repaired, converted = repair_reversed_lines(text)
    assert repaired.split('\n') == ['עמוד 1 מתוך 2', 'לידה', 'שנת המס']
    assert converted == 3


def test_logical_text_is_left_alone():
    text = 'טופס 106 לשנת המס 2025\nמספר זהות: 000000001\nעמוד 1 מתוך 2'
    repaired, converted = repair_reversed_lines(text)
    assert repaired == text
    assert converted == 0
