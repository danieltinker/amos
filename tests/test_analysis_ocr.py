"""OCR preparation: skew and orientation. Tesseract runs are skipped when it is not installed."""
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app.analysis import analyze, reading

ROOT = Path(__file__).resolve().parent.parent
SCAN = Image.open(ROOT / 'fixtures' / 'he' / '867-maya-2025-scan.png').convert('L')
needs_tesseract = pytest.mark.skipif(not reading.tesseract_path(), reason='tesseract is not installed; OCR path not exercised')


def as_jpeg(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.convert('RGB').save(buffer, format='JPEG', quality=80)
    return buffer.getvalue()


@pytest.mark.parametrize('tilt', [-4.0, 0.0, 3.0])
def test_skew_is_estimated_within_a_degree(tilt):
    tilted = SCAN.rotate(tilt, resample=Image.BICUBIC, expand=True, fillcolor=255)
    assert abs(reading.estimate_skew(tilted) + tilt) <= 1.0


def test_reading_quality_counts_known_words_only():
    assert reading._reading_quality('טופס 106 לשנת המס 2025 שם המעסיק') >= 3
    assert reading._reading_quality('uatil tag cul uaul atua') == 0


@needs_tesseract
@pytest.mark.parametrize('turn', [90, 180, 270])
def test_turned_scan_is_read(turn):
    turned = SCAN.rotate(turn, expand=True)
    result = analyze(as_jpeg(turned), 'image/jpeg', 'turned.jpg')
    assert result.kind == '867'
    assert '000000001' in {hit.value for hit in result.identifiers}


@needs_tesseract
def test_tilted_scan_is_read():
    tilted = SCAN.rotate(5, resample=Image.BICUBIC, expand=True, fillcolor=255)
    result = analyze(as_jpeg(tilted), 'image/jpeg', 'tilted.jpg')
    assert result.kind == '867'
    assert result.year == 2025


@needs_tesseract
def test_tesseract_has_hebrew_english_and_orientation_data():
    """The OCR tests skip only when the tesseract binary is missing. Missing language data must fail
    loudly instead: without heb/eng nothing is read, without osd turned scans are not fixed.
    Debian/Ubuntu packages: tesseract-ocr tesseract-ocr-heb tesseract-ocr-eng tesseract-ocr-osd."""
    import subprocess
    listed = subprocess.run([reading.tesseract_path(), '--list-langs'], capture_output=True, text=True, timeout=30)
    languages = set((listed.stdout + listed.stderr).split())
    missing = {'heb', 'eng', 'osd'} - languages
    assert not missing, f'tesseract language data missing: {sorted(missing)}'
