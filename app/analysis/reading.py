"""Turn PDF and image bytes into logical-order page text. Rendering and OCR are bounded.

Nothing here writes page text to disk or to a log. Images reach tesseract through its stdin.
"""
from dataclasses import dataclass
from io import BytesIO
import ctypes
import os
import re
import shutil
import subprocess
import time
import warnings

from PIL import Image, ImageOps

from .bidi import repair_reversed_lines, visual_line_to_logical

PDF_MIME = 'application/pdf'
IMAGE_MIMES = ('image/jpeg', 'image/png')

MAX_TEXT_PAGES = 50          # pages whose text layer is read
MAX_OCR_PAGES = 15           # pages sent to OCR per document
OCR_PAGE_TIMEOUT = 40        # seconds for one tesseract run
OCR_TOTAL_SECONDS = 100      # OCR budget per document
IMAGE_PIXEL_CAP = 30_000_000  # larger images are refused before decoding
RENDER_LONG_SIDE = 3300      # pixels; about 300 dpi on A4
RENDER_PIXEL_CAP = 12_000_000
OCR_MIN_LONG_SIDE = 1800     # small photos are enlarged before OCR
USABLE_TEXT_MIN_CHARS = 25   # letters and digits a text layer needs to count as readable
_LANGS = re.compile(r'^[a-z_]{3,8}(\+[a-z_]{3,8}){0,4}$')
_ALNUM = re.compile(r'[0-9A-Za-zא-ת]')
_PLAUSIBLE = re.compile(r'[\s0-9A-Za-zא-ת֑-ׇ.,:;!?"\'()\[\]/\\\-+*%&@#₪$=_<>|~״׳–—’‘“”]')


class ReadError(Exception):
    """The bytes could not be opened as the declared type."""


@dataclass
class PageRead:
    number: int
    text: str
    source: str                # 'pdf_text' | 'ocr' | 'none'
    reversed_lines: int = 0


def sniff_mime(data: bytes, mime: str) -> str:
    """Trust the magic bytes over the declared type."""
    if data.startswith(b'%PDF-'):
        return PDF_MIME
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    return mime or ''


# ---------------------------------------------------------------- PDF text layer

def _char_records(textpage, raw) -> list[tuple[str, float, float, float, float]]:
    """(char, left, right, baseline, size) for every real glyph on the page."""
    count = raw.FPDFText_CountChars(textpage)
    left = ctypes.c_double()
    right = ctypes.c_double()
    bottom = ctypes.c_double()
    top = ctypes.c_double()
    origin_x = ctypes.c_double()
    origin_y = ctypes.c_double()
    records = []
    for index in range(max(count, 0)):
        if raw.FPDFText_IsGenerated(textpage, index) == 1:
            continue
        code = raw.FPDFText_GetUnicode(textpage, index)
        if code in (0, 0xFFFE, 0xFFFF) or code > 0x10FFFF:
            continue
        char = chr(code)
        if char in '\r\n':
            continue
        if not raw.FPDFText_GetCharBox(textpage, index, left, right, bottom, top):
            continue
        raw.FPDFText_GetCharOrigin(textpage, index, origin_x, origin_y)
        size = raw.FPDFText_GetFontSize(textpage, index) or (top.value - bottom.value) or 10.0
        records.append((char, left.value, right.value, origin_y.value, float(size)))
    return records


def _group_lines(records):
    """Cluster glyphs into lines by baseline, top of the page first."""
    lines = []
    for record in sorted(records, key=lambda r: -r[3]):
        baseline = record[3]
        size = record[4]
        if lines and abs(lines[-1]['baseline'] - baseline) <= max(2.0, 0.45 * size):
            lines[-1]['chars'].append(record)
        else:
            lines.append({'baseline': baseline, 'chars': [record]})
    return [line['chars'] for line in lines]


def _visual_string(chars) -> str:
    """Glyphs of one line, left to right, with spaces inferred from gaps."""
    pieces = []
    previous_right = None
    for char, left, right, _, size in sorted(chars, key=lambda r: (r[1] + r[2]) / 2):
        if char.isspace():
            if pieces and pieces[-1] != ' ':
                pieces.append(' ')
            previous_right = right if right > left else previous_right
            continue
        if previous_right is not None:
            gap = left - previous_right
            if gap > 2.5 * size:
                pieces.append('   ')
            elif gap > 0.25 * size and pieces and pieces[-1] != ' ':
                pieces.append(' ')
        pieces.append(char)
        previous_right = right
    return re.sub(r' {4,}', '   ', ''.join(pieces)).strip()


def text_layer_is_usable(text: str) -> bool:
    letters = len(_ALNUM.findall(text))
    if letters < USABLE_TEXT_MIN_CHARS:
        return False
    visible = [c for c in text if not c.isspace()]
    plausible = len(_PLAUSIBLE.findall(''.join(visible)))
    return plausible >= 0.85 * len(visible)


def pdf_page_text(page) -> tuple[str, int]:
    """Logical-order text of one pdfium page and the number of reversed lines repaired."""
    import pypdfium2.raw as raw
    textpage = page.get_textpage()
    try:
        records = _char_records(textpage.raw, raw)
    finally:
        textpage.close()
    logical_lines = []
    for chars in _group_lines(records):
        visual = _visual_string(chars)
        if visual:
            logical_lines.append(visual_line_to_logical(visual))
    return repair_reversed_lines('\n'.join(logical_lines))


def open_pdf(data: bytes):
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(data)
    except Exception as error:  # pdfium raises its own error types for damaged files
        raise ReadError('pdf could not be opened') from error


# ---------------------------------------------------------------- images and rendering

def open_image(data: bytes) -> Image.Image:
    """Open a JPEG or PNG with the pixel cap checked before decoding, EXIF orientation applied."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', Image.DecompressionBombWarning)
            previous_cap = Image.MAX_IMAGE_PIXELS
            Image.MAX_IMAGE_PIXELS = None
            try:
                image = Image.open(BytesIO(data))
            finally:
                Image.MAX_IMAGE_PIXELS = previous_cap
            if image.format not in ('JPEG', 'PNG'):
                raise ReadError('only JPEG and PNG images are read')
            width, height = image.size
            if width * height > IMAGE_PIXEL_CAP:
                raise ReadError(f'image too large ({width}x{height} pixels)')
            if image.format == 'JPEG':
                image.draft('RGB', (RENDER_LONG_SIDE, RENDER_LONG_SIDE))
            image.load()
    except ReadError:
        raise
    except Exception as error:
        raise ReadError('image could not be opened') from error
    return ImageOps.exif_transpose(image)


def render_pdf_page(page, long_side: int, pixel_cap: int) -> Image.Image:
    width, height = page.get_size()
    if width <= 0 or height <= 0:
        raise ReadError('page has no size')
    scale = long_side / max(width, height)
    area_scale = (pixel_cap / (width * height)) ** 0.5
    scale = max(0.05, min(scale, area_scale))
    bitmap = page.render(scale=scale)
    try:
        return bitmap.to_pil().copy()
    finally:
        bitmap.close()


def fit_within(image: Image.Image, max_px: int) -> Image.Image:
    image = image.copy()
    image.thumbnail((max_px, max_px))
    return image


def to_png(image: Image.Image) -> bytes:
    if image.mode not in ('RGB', 'L'):
        image = image.convert('RGB')
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


# ---------------------------------------------------------------- OCR

def tesseract_path() -> str | None:
    return shutil.which('tesseract')


def _prepare_for_ocr(image: Image.Image) -> Image.Image:
    gray = image.convert('L')
    long_side = max(gray.size)
    if long_side < OCR_MIN_LONG_SIDE:
        factor = OCR_MIN_LONG_SIDE / long_side
        gray = gray.resize((round(gray.width * factor), round(gray.height * factor)), Image.LANCZOS)
    elif long_side > RENDER_LONG_SIDE:
        gray.thumbnail((RENDER_LONG_SIDE, RENDER_LONG_SIDE))
    return ImageOps.autocontrast(gray, cutoff=1)


def _run_tesseract(binary: str, png: bytes, arguments: list[str], timeout: float) -> str:
    environment = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'OMP_THREAD_LIMIT': '1',
                   'LANG': 'C.UTF-8'}
    if os.environ.get('TESSDATA_PREFIX'):
        environment['TESSDATA_PREFIX'] = os.environ['TESSDATA_PREFIX']
    completed = subprocess.run([binary, 'stdin', 'stdout', *arguments], input=png,
                               capture_output=True, timeout=timeout, env=environment, check=False)
    if completed.returncode != 0:
        raise RuntimeError('tesseract failed')
    return completed.stdout.decode('utf-8', errors='replace')


def _detected_rotation(binary: str, png: bytes, timeout: float) -> int:
    """Degrees (clockwise) tesseract's orientation detector says the page must turn; 0 if unsure."""
    try:
        report = _run_tesseract(binary, png, ['--psm', '0'], timeout)
    except (RuntimeError, subprocess.TimeoutExpired):
        return 0
    rotate = re.search(r'Rotate:\s*(\d+)', report)
    confidence = re.search(r'Orientation confidence:\s*([\d.]+)', report)
    if not rotate or not confidence or float(confidence.group(1)) < 2.0:
        return 0
    return int(rotate.group(1)) % 360


def ocr_image(image: Image.Image, langs: str, timeout: float) -> str:
    """Logical-order OCR text of one image. Tries one orientation fix when little is read."""
    binary = tesseract_path()
    if not binary:
        raise RuntimeError('tesseract is not installed')
    if not _LANGS.match(langs):
        raise ValueError('invalid OCR language list')
    started = time.monotonic()
    prepared = _prepare_for_ocr(image)
    png = to_png(prepared)
    text = _run_tesseract(binary, png, ['-l', langs, '--psm', '3'], timeout)
    if len(_ALNUM.findall(text)) < 40:
        remaining = timeout - (time.monotonic() - started)
        rotation = _detected_rotation(binary, png, max(1.0, remaining / 2)) if remaining > 2 else 0
        if rotation:
            turned = to_png(prepared.rotate(-rotation, expand=True))
            remaining = timeout - (time.monotonic() - started)
            if remaining > 1:
                second = _run_tesseract(binary, turned, ['-l', langs, '--psm', '3'], remaining)
                if len(_ALNUM.findall(second)) > len(_ALNUM.findall(text)):
                    text = second
    cleaned = '\n'.join(line.strip() for line in text.splitlines() if line.strip())
    repaired, _ = repair_reversed_lines(cleaned)
    return repaired
