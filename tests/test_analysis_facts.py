"""Year, identifiers, issuer, synthetic fields and page markers (spec §5)."""
import pytest

from app.analysis.facts import (find_declared_pages, find_fields, find_identifiers, find_issuer,
                                find_year, id_check_digit_valid)


# ---------------------------------------------------------------- year

@pytest.mark.parametrize('text, year', [
    ('טופס 106 לשנת המס 2025', 2025),
    ('שנת המס: 2024', 2024),
    ('לשנת 2023 בלבד', 2023),
    ('Tax year: 2025', 2025),
])
def test_explicit_year_phrases(text, year):
    result = find_year([text])
    assert result.year == year
    assert result.evidence


def test_explicit_year_wins_over_more_frequent_dates():
    text = 'הופק ב־15/01/2026 עד 31/01/2026 ובתאריך 02/02/2026\nלשנת המס 2025'
    assert find_year([text]).year == 2025


def test_dominant_year_without_explicit_phrase():
    result = find_year(['תאריך 14/03/2025\nתשלום 20/03/2025\nהופק 2026'])
    assert result.year == 2025
    assert 'most frequent' in result.evidence


def test_no_dominant_year_gives_none():
    result = find_year(['שנת ייצור: 2019\nתוקף: 31/12/2026'])
    assert result.year is None


def test_conflicting_explicit_years_give_none():
    result = find_year(['לשנת המס 2024\nלשנת המס 2025'])
    assert result.year is None
    assert result.warnings


def test_filename_year_is_a_weak_fallback_only():
    weak = find_year(['אין כאן שנה'], filename='106_2024.pdf')
    assert weak.year == 2024
    assert weak.evidence.startswith('file name only')
    assert weak.warnings
    strong = find_year(['לשנת המס 2025'], filename='106_2024.pdf')
    assert strong.year == 2025


def test_years_inside_amounts_and_ids_are_ignored():
    assert find_year(['סכום 2025.50 ומספר 120250000']).year is None


def test_implausible_years_are_ignored():
    assert find_year(['לשנת המס 1999']).year is None
    assert find_year(['לשנת המס 2090']).year is None


# ---------------------------------------------------------------- identifiers

@pytest.mark.parametrize('value, valid', [
    ('000000018', True),
    ('000000001', False),       # the seeded synthetic ids fail on purpose
    ('123456782', True),
    ('123456789', False),
    ('000000000', False),
])
def test_check_digit(value, valid):
    assert id_check_digit_valid(value) is valid


def test_identifiers_keep_failing_check_digits_and_label_context():
    text = ('מספר זהות: 000000001\nמספר תיק ניכויים: 945000012\nח.פ 510000011\n'
            'Owner test identifier: 000000002\nמספר פוליסה 777777777')
    hits = {hit.value: hit for hit in find_identifiers([text])}
    assert hits['000000001'].context == 'person_id'
    assert hits['000000001'].checksum_valid is False
    assert hits['945000012'].context == 'deductions_file'
    assert hits['510000011'].context == 'company'
    assert hits['000000002'].context == 'person_id'
    assert hits['777777777'].context == 'unknown'
    assert all(len(hit.snippet) <= 80 for hit in hits.values())


def test_eight_digit_id_after_label_is_padded():
    hits = find_identifiers(['ת"ז 12345678'])
    assert [hit.value for hit in hits] == ['012345678']
    assert hits[0].context == 'person_id'


def test_label_on_the_line_above_counts_only_when_it_ends_that_line():
    above = {hit.value: hit.context for hit in find_identifiers(['מספר זהות:\n000000001'])}
    assert above == {'000000001': 'person_id'}
    other = {hit.value: hit.context for hit in find_identifiers(['ת.ז של המעסיק אינה כאן\n000000001'])}
    assert other == {'000000001': 'unknown'}


def test_eight_digit_number_without_label_is_ignored():
    assert find_identifiers(['אסמכתא 12345678']) == []


def test_id_with_separated_check_digit():
    hits = find_identifiers(['ת.ז. 12345678-2'])
    assert hits[0].value == '123456782'


@pytest.mark.parametrize('text', ['סכום 123456789.00', 'מספר 1234567890', 'טלפון 031234567', 'יתרה 1,234,567'])
def test_amounts_long_numbers_and_phones_are_not_identifiers(text):
    assert find_identifiers([text]) == []


def test_identifier_found_on_each_page():
    hits = find_identifiers(['ת.ז 000000001', 'ת.ז 000000001'])
    assert [(hit.value, hit.page) for hit in hits] == [('000000001', 1), ('000000001', 2)]


# ---------------------------------------------------------------- issuer, fields, pages

@pytest.mark.parametrize('text, issuer', [
    ('שם המעסיק: אור ים דוגמה בע"מ', 'אור ים דוגמה בע"מ'),
    ('שם המעסיק: אור ים דוגמה בע"מ   מספר תיק ניכויים 945000012', 'אור ים דוגמה בע"מ'),
    ('שם הבנק: בנק הדוגמה לישראל', 'בנק הדוגמה לישראל'),
    ('Issuer: EMPLOYER-A', 'EMPLOYER-A'),
])
def test_issuer_needs_a_label(text, issuer):
    assert find_issuer([text]) == issuer


@pytest.mark.parametrize('text', ['אור ים דוגמה בע"מ\nטופס 106', 'Issuer: TEST PROVIDER', 'שם המעסיק: 945000012'])
def test_no_issuer_without_a_label_or_value(text):
    assert find_issuer([text]) is None


def test_fields_only_from_synthetic_format():
    fields = find_fields(['Source field 158: 120000.00\nSource field -: 6000.00', 'הכנסה ממשכורת 120,000.00'])
    assert [(f.source_code, f.value, f.page) for f in fields] == [('158', '120000.00', 1), (None, '6000.00', 1)]
    assert all(len(f.evidence) <= 200 for f in fields)


@pytest.mark.parametrize('texts, declared', [
    (['עמוד 1 מתוך 3'], 3),
    (['Page 1 of 2', 'Page 2 of 2'], 2),
    (['דף 2 מתוך 2'], 2),
    (['אין סימון עמוד'], None),
    (['עמוד 5 מתוך 3'], None),
])
def test_declared_pages(texts, declared):
    assert find_declared_pages(texts)[0] == declared


def test_disagreeing_page_markers_warn():
    declared, warnings = find_declared_pages(['עמוד 1 מתוך 2', 'עמוד 2 מתוך 3'])
    assert declared == 3
    assert warnings
