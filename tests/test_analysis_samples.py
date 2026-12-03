"""End-to-end analysis of the synthetic samples: fixtures/he (Hebrew) and fixtures/*.pdf (English)."""
from pathlib import Path
import json
import mimetypes
import re
import shutil

import pytest

from app.analysis import LocalAnalysis, analyze, analyze_isolated, render_page
from app.analysis.types import ENGINE_VERSION

ROOT = Path(__file__).resolve().parent.parent
HEBREW = ROOT / 'fixtures' / 'he'
EXPECTED = json.loads((HEBREW / 'expected.json').read_text(encoding='utf-8'))
MANIFEST = json.loads((ROOT / 'fixtures' / 'manifest.json').read_text(encoding='utf-8'))
HAS_TESSERACT = shutil.which('tesseract') is not None
needs_tesseract = pytest.mark.skipif(not HAS_TESSERACT, reason='tesseract is not installed; OCR path not exercised')


def mime_of(name: str) -> str:
    return mimetypes.guess_type(name)[0] or 'application/octet-stream'


def run(name: str, **kwargs) -> LocalAnalysis:
    return analyze((HEBREW / name).read_bytes(), mime_of(name), name, **kwargs)


def sample_params(ocr: bool):
    names = sorted(name for name, item in EXPECTED.items() if item['ocr'] is ocr)
    return [pytest.param(name, id=name) for name in names]


def check_against_expected(name: str, result: LocalAnalysis):
    expected = EXPECTED[name]
    found = {hit.value for hit in result.identifiers}
    assert result.kind == expected['kind'], (result.kind, result.warnings)
    assert result.year == expected['year']
    assert set(expected['identifiers']) <= found, found
    if 'issuer' in expected:
        assert result.issuer == expected['issuer']
    if 'declared_pages' in expected:
        assert result.declared_pages == expected['declared_pages']
    if expected.get('complete') is False:
        assert any('pages; file has' in warning for warning in result.warnings)


# ---------------------------------------------------------------- the two verbatim files

@pytest.mark.parametrize('name', ['types.py', '__init__.py'])
def test_shared_files_are_verbatim_from_the_spec(name):
    spec = (ROOT / 'docs' / 'plan' / 'V0_2_SPEC.md').read_text(encoding='utf-8')
    marker = f'`app/analysis/{name}`\n\n```python\n'
    start = spec.index(marker) + len(marker)
    end = spec.index('```\n', start)
    assert (ROOT / 'app' / 'analysis' / name).read_text(encoding='utf-8') == spec[start:end]


def test_samples_are_not_in_the_fixture_manifest():
    listed = {item['file'] for item in MANIFEST.values()}
    assert not listed & set(EXPECTED)


def test_every_sample_file_is_listed_and_carries_the_banner_text():
    files = {path.name for path in HEBREW.iterdir() if path.suffix in ('.pdf', '.jpg', '.png')}
    assert files == set(EXPECTED)
    for name, item in EXPECTED.items():
        if not item['ocr']:
            assert run(name).contains('מסמך סינתטי לבדיקה')


# ---------------------------------------------------------------- Hebrew samples

@pytest.mark.parametrize('name', sample_params(ocr=False))
def test_text_samples(name):
    result = run(name, settings=None)
    check_against_expected(name, result)
    assert result.ocr_used is False
    assert 'pdf_text' in {page.source for page in result.pages}


@needs_tesseract
@pytest.mark.parametrize('name', sample_params(ocr=True))
def test_ocr_samples(name):
    result = run(name)
    check_against_expected(name, result)
    assert result.ocr_used is True
    assert {page.source for page in result.pages} == {'ocr'}


@pytest.mark.parametrize('name', sample_params(ocr=True))
def test_ocr_samples_with_ocr_off_report_no_text(name):
    class Off:
        ocr = 'off'
    result = run(name, settings=Off())
    assert result.readable_pages() == []
    assert result.kind is None
    assert 'OCR is switched off' in result.warnings


def test_two_page_106_reads_both_pages_and_the_page_marker():
    result = run('106-maya-2025.pdf')
    assert result.readable_pages() == [1, 2]
    assert result.declared_pages == 2
    assert [hit.page for hit in result.identifiers if hit.value == '000000001'] == [1, 2]


@pytest.mark.parametrize('name', ['106-maya-2025.pdf', '106-noam-2025-visual.pdf', '106-maya-2025-reversed-layer.pdf'])
def test_page_text_is_logical_order_whatever_the_storage(name):
    result = run(name)
    assert result.contains('שם המעסיק')
    assert result.contains('טופס 106')
    assert result.contains('מספר תיק ניכויים')
    reversed_words = re.findall(r'(?<![א-ת])[ךםןףץ][א-ת]+', result.pages[0].text)
    assert reversed_words == []


def test_reversed_layer_is_reported():
    result = run('106-maya-2025-reversed-layer.pdf')
    assert any('reversed Hebrew lines converted' in warning for warning in result.warnings)


def test_client_names_are_found_for_the_pipeline():
    assert run('106-maya-2025.pdf').contains('מאיה לוי')
    assert run('867-joint-maya-noam-2025.pdf').contains('נועם כהן')
    assert not run('106-maya-2025.pdf').contains('דנה רז')


def test_two_known_ids_are_both_reported_as_people():
    result = run('867-joint-maya-noam-2025.pdf')
    people = {hit.value for hit in result.identifiers if hit.context == 'person_id'}
    assert people == {'000000001', '000000002'}


def test_unknown_id_has_a_valid_check_digit_and_synthetic_ids_do_not():
    unknown = run('106-unknown-person-2025.pdf')
    assert [(hit.value, hit.checksum_valid) for hit in unknown.identifiers] == [('000000018', True)]
    maya = run('106-maya-2025.pdf')
    assert all(not hit.checksum_valid for hit in maya.identifiers if hit.value == '000000001')


def test_ambiguous_and_irrelevant_documents_have_no_kind():
    assert run('car-insurance-ambiguous-dana.pdf').kind is None
    assert any('ambiguous' in warning for warning in run('car-insurance-ambiguous-dana.pdf').warnings)
    flyer = run('irrelevant-flyer.pdf')
    assert flyer.kind is None
    assert flyer.identifiers == []


# ---------------------------------------------------------------- English fixtures (hash-pinned)

@pytest.mark.parametrize('key', sorted(MANIFEST))
def test_english_fixtures_match_their_oracle(key):
    item = MANIFEST[key]
    proposal = item['proposal']
    result = analyze((ROOT / 'fixtures' / item['file']).read_bytes(), 'application/pdf', item['file'])
    assert result.kind == proposal['kind']
    assert result.year == proposal['year']
    assert proposal['owner_identifier'] in {hit.value for hit in result.identifiers}
    owner = next(hit for hit in result.identifiers if hit.value == proposal['owner_identifier'])
    assert owner.context == 'person_id'
    assert result.issuer == proposal['issuer']
    assert result.readable_pages() == proposal['pages_covered']
    assert result.declared_pages == len(proposal['pages_covered'])
    expected_fields = [(f['source_code'], f['value'], f['page']) for f in proposal['fields']]
    assert [(f.source_code, f.value, f.page) for f in result.fields] == expected_fields


# ---------------------------------------------------------------- summary, isolation, preview

def test_summary_is_json_safe_and_holds_no_page_text():
    result = run('106-maya-2025.pdf')
    summary = result.summary()
    encoded = json.dumps(summary, ensure_ascii=False)
    assert 'pages' not in summary
    assert 'ריכוז נתוני שכר ומס' not in encoded      # a line of page text
    assert summary['engine'] == 'local'
    assert summary['engine_version'] == ENGINE_VERSION
    assert summary['text_sources'] == ['pdf_text']
    assert all(len(evidence) <= 120 for evidence in summary['kind_evidence'])
    assert all(len(hit['snippet']) <= 80 for hit in summary['identifiers'])


def test_isolated_run_matches_inline_run():
    data = (HEBREW / '106-maya-2025.pdf').read_bytes()
    inline = analyze(data, 'application/pdf', '106.pdf')
    isolated = analyze_isolated(data, 'application/pdf', '106.pdf')
    assert isolated.summary() == inline.summary()
    assert [page.text for page in isolated.pages] == [page.text for page in inline.pages]
    assert isolated.fields == inline.fields


@needs_tesseract
def test_isolated_run_can_ocr():
    data = (HEBREW / '867-maya-2025-scan.png').read_bytes()
    result = analyze_isolated(data, 'image/png', 'scan.png')
    assert result.kind == '867'
    assert result.ocr_used


@pytest.mark.parametrize('name, mime', [('106-maya-2025.pdf', 'application/pdf'),
                                        ('btl-maternity-maya-2025-photo.jpg', 'image/jpeg'),
                                        ('email-signature.png', 'image/png')])
def test_render_page_returns_a_bounded_png(name, mime):
    from io import BytesIO
    from PIL import Image
    png = render_page((HEBREW / name).read_bytes(), mime, 1, 300)
    assert png.startswith(b'\x89PNG')
    image = Image.open(BytesIO(png))
    assert max(image.size) <= 300


def test_render_page_rejects_a_missing_page():
    data = (HEBREW / '106-maya-2025.pdf').read_bytes()
    assert render_page(data, 'application/pdf', 2, 200).startswith(b'\x89PNG')
    with pytest.raises(ValueError):
        render_page(data, 'application/pdf', 3, 200)
    with pytest.raises(ValueError):
        render_page((HEBREW / 'email-signature.png').read_bytes(), 'image/png', 2, 200)
