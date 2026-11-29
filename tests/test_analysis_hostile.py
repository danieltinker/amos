"""Hostile and broken input, resource limits, OCR availability and the no-network rule."""
from io import BytesIO
from pathlib import Path
import socket
import struct
import zlib

import pytest
from PIL import Image

from app.analysis import analyze, analyze_isolated, engine, reading

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = (ROOT / 'fixtures' / 'he' / '106-maya-2025.pdf').read_bytes()
SCAN = (ROOT / 'fixtures' / 'he' / '867-maya-2025-scan.png').read_bytes()


class Off:
    ocr = 'off'


def png_claiming_size(width: int, height: int) -> bytes:
    """A tiny PNG whose header claims a huge size: a decompression-bomb stand-in."""
    buffer = BytesIO()
    Image.new('L', (1, 1)).save(buffer, format='PNG')
    data = bytearray(buffer.getvalue())
    header = b'IHDR' + struct.pack('>II', width, height) + bytes(data[24:29])
    data[16:24] = struct.pack('>II', width, height)
    data[29:33] = struct.pack('>I', zlib.crc32(header) & 0xFFFFFFFF)
    return bytes(data)


def many_page_pdf(pages: int) -> bytes:
    from pypdf import PdfWriter
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize('data, mime', [
    (b'', 'application/pdf'),
    (b'%PDF-1.7\n garbage that is not a pdf', 'application/pdf'),
    (b'\x89PNG\r\n\x1a\n broken', 'image/png'),
    (b'\xff\xd8\xff broken jpeg', 'image/jpeg'),
    (b'GIF89a......', 'image/gif'),
    (b'MZ\x90\x00 an executable', 'application/octet-stream'),
    (SAMPLE[: len(SAMPLE) // 3], 'application/pdf'),
])
def test_corrupt_or_unsupported_bytes_return_warnings_not_exceptions(data, mime):
    result = analyze(data, mime, 'x')
    assert result.kind is None
    assert result.warnings
    assert result.identifiers == []


def test_declared_type_is_checked_against_the_content():
    result = analyze(SAMPLE, 'image/png', 'x.png')
    assert result.kind == '106'
    assert any('does not match' in warning for warning in result.warnings)


def test_huge_page_count_is_bounded():
    result = analyze(many_page_pdf(1200), 'application/pdf', 'many.pdf', Off())
    assert len(result.pages) == reading.MAX_TEXT_PAGES
    assert any('1200 pages' in warning for warning in result.warnings)


@pytest.mark.skipif(not reading.tesseract_path(), reason='tesseract is not installed')
def test_ocr_page_count_is_bounded(monkeypatch):
    calls = []

    def fake_ocr(image, langs, timeout):
        calls.append(timeout)
        return ''
    monkeypatch.setattr(reading, 'ocr_image', fake_ocr)
    result = analyze(many_page_pdf(40), 'application/pdf', 'blank.pdf')
    assert len(calls) == reading.MAX_OCR_PAGES
    assert any('OCR limit reached' in warning for warning in result.warnings)
    assert all(timeout <= reading.OCR_PAGE_TIMEOUT for timeout in calls)


def test_decompression_bomb_image_is_refused_before_decoding():
    bomb = png_claiming_size(60_000, 60_000)
    assert len(bomb) < 200
    result = analyze(bomb, 'image/png', 'bomb.png')
    assert any('image too large' in warning for warning in result.warnings)
    with pytest.raises(reading.ReadError):
        engine.render_page(bomb, 'image/png', 1, 200)


def test_huge_pdf_page_is_rendered_within_the_pixel_cap():
    from reportlab.pdfgen import canvas
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(14_000, 14_000))
    pdf.drawString(100, 100, 'x')
    pdf.showPage()
    pdf.save()
    document = reading.open_pdf(buffer.getvalue())
    image = reading.render_pdf_page(document[0], reading.RENDER_LONG_SIDE, reading.RENDER_PIXEL_CAP)
    assert image.width * image.height <= reading.RENDER_PIXEL_CAP
    document.close()


def test_exif_orientation_is_honoured():
    image = Image.new('RGB', (40, 20), 'white')
    exif = Image.Exif()
    exif[0x0112] = 6          # rotate 90 degrees clockwise on display
    buffer = BytesIO()
    image.save(buffer, format='JPEG', exif=exif)
    opened = reading.open_image(buffer.getvalue())
    assert opened.size == (20, 40)


def test_missing_tesseract_is_a_warning(monkeypatch):
    monkeypatch.setattr(reading, 'tesseract_path', lambda: None)
    result = analyze(SCAN, 'image/png', 'scan.png')
    assert result.readable_pages() == []
    assert 'OCR unavailable: tesseract is not installed' in result.warnings


def test_unknown_ocr_setting_falls_back_to_auto_and_bad_languages_are_refused(monkeypatch):
    class Odd:
        ocr = 'sometimes'
        ocr_langs = 'heb; rm -rf /'
    result = analyze(SCAN, 'image/png', 'scan.png', Odd())
    assert result.readable_pages() == []
    assert any('OCR failed' in warning or 'OCR unavailable' in warning for warning in result.warnings)


def test_isolated_time_limit(monkeypatch):
    monkeypatch.setattr(engine, 'LIMITS', engine.IsolationLimits(wall_seconds=0.05))
    result = analyze_isolated(SAMPLE, 'application/pdf', 'slow.pdf')
    assert result.kind is None
    assert result.pages == []
    assert any('time limit' in warning for warning in result.warnings)


def test_isolated_memory_limit_turns_a_crash_into_a_warning(monkeypatch):
    monkeypatch.setattr(engine, 'LIMITS', engine.IsolationLimits(memory_bytes=40 * 1024 ** 2))
    result = analyze_isolated(SAMPLE, 'application/pdf', 'big.pdf')
    assert result.kind is None
    assert any('analysis process failed' in warning for warning in result.warnings)


def test_isolated_child_gets_no_secrets(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'sk-test-not-a-key')
    monkeypatch.setenv('TIK_SECRET_KEY', 'x' * 40)
    environment = engine._child_environment()
    assert 'ANTHROPIC_API_KEY' not in environment
    assert 'TIK_SECRET_KEY' not in environment
    assert set(environment) <= {'PATH', 'LANG', 'OMP_THREAD_LIMIT', 'PYTHONDONTWRITEBYTECODE', 'TESSDATA_PREFIX'}


def test_isolated_corrupt_input_returns_a_warning():
    result = analyze_isolated(b'%PDF-1.4 broken', 'application/pdf', 'x.pdf')
    assert result.warnings == ['pdf could not be opened']


def test_analysis_makes_no_network_connections(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('network use during analysis')
    monkeypatch.setattr(socket.socket, 'connect', refuse)
    monkeypatch.setattr(socket.socket, 'connect_ex', refuse)
    monkeypatch.setattr(socket, 'create_connection', refuse)
    for name in ['106-maya-2025.pdf', '867-maya-2025-scan.png', 'btl-maternity-maya-2025-photo.jpg']:
        data = (ROOT / 'fixtures' / 'he' / name).read_bytes()
        mime = 'application/pdf' if name.endswith('.pdf') else ('image/png' if name.endswith('.png') else 'image/jpeg')
        analyze(data, mime, name)


def test_analysis_package_imports_no_network_or_database_modules():
    forbidden = ('import httpx', 'import requests', 'import urllib', 'import socket', 'sqlalchemy',
                 'from ..db', 'from app.db', 'import logging')
    for path in (ROOT / 'app' / 'analysis').glob('*.py'):
        source = path.read_text(encoding='utf-8')
        for word in forbidden:
            assert word not in source, f'{path.name} uses {word}'
