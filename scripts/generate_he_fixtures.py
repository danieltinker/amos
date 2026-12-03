"""Generate synthetic Hebrew sample documents in fixtures/he/ for the local analyzer.

Every document carries the banner "מסמך סינתטי לבדיקה — אינו טופס תקף", uses only the seeded demo
identities of app/seed.py (מאיה לוי 000000001, נועם כהן 000000002, דנה רז 000000003) or invented
values, and invented issuers. Layouts are invented; they do not copy any real form.

Run: .venv/bin/python scripts/generate_he_fixtures.py   (needs requirements-dev.txt)
"""
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
import json
import random

import pypdfium2 as pdfium
from bidi import get_display
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'fixtures' / 'he'
FONT_DIR = Path('/usr/share/fonts/truetype/dejavu')
BANNER = 'מסמך סינתטי לבדיקה — אינו טופס תקף'
WIDTH, HEIGHT = A4
RIGHT = WIDTH - 45

MAYA = ('מאיה לוי', '000000001')
NOAM = ('נועם כהן', '000000002')
DANA = ('דנה רז', '000000003')
MIRROR = str.maketrans('()[]', ')(][')
UNKNOWN_ID = '000000018'   # valid check digit, matches no demo client

pdfmetrics.registerFont(TTFont('HeSans', str(FONT_DIR / 'DejaVuSans.ttf')))
pdfmetrics.registerFont(TTFont('HeSansBold', str(FONT_DIR / 'DejaVuSans-Bold.ttf')))


@dataclass
class Doc:
    key: str
    pages: list[list[str]]          # lines per page, logical order; first line is the title
    expected: dict
    storage: str = 'logical'         # 'logical' | 'visual' content-stream order
    variants: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- drawing

def _is_rtl(text: str) -> bool:
    hebrew = sum(1 for c in text if 'א' <= c <= 'ת')
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    return hebrew >= latin and hebrew > 0


def draw_line(pdf, text: str, y: float, font: str, size: float, storage: str):
    """Draw one line right-aligned. 'visual' writes the display string as one run; 'logical' writes
    glyph by glyph from right to left, so the content stream follows reading order."""
    visual = get_display(text, base_dir='R' if _is_rtl(text) else 'L')
    if _is_rtl(text):
        visual = visual.translate(MIRROR)   # python-bidi leaves brackets unmirrored
    pdf.setFont(font, size)
    if storage == 'visual':
        pdf.drawRightString(RIGHT, y, visual)
        return
    widths = [pdfmetrics.stringWidth(char, font, size) for char in visual]
    x = RIGHT - sum(widths)
    positions = []
    for char, width in zip(visual, widths):
        positions.append((x, char))
        x += width
    for x, char in reversed(positions):
        pdf.drawString(x, y, char)


def draw_banner(pdf, storage: str):
    pdf.setFillColorRGB(0.75, 0.1, 0.1)
    pdf.rect(30, HEIGHT - 70, WIDTH - 60, 40, fill=1, stroke=0)
    pdf.setFillColorRGB(1, 1, 1)
    draw_line(pdf, BANNER, HEIGHT - 57, 'HeSansBold', 17, storage)
    pdf.setFillColorRGB(0, 0, 0)


def write_pdf(doc: Doc) -> Path:
    path = OUT / f'{doc.key}.pdf'
    pdf = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    pdf.setTitle('Synthetic test document')
    for lines in doc.pages:
        draw_banner(pdf, doc.storage)
        draw_line(pdf, lines[0], HEIGHT - 120, 'HeSansBold', 16, doc.storage)
        y = HEIGHT - 165
        for line in lines[1:]:
            draw_line(pdf, line, y, 'HeSans', 12, doc.storage)
            y -= 26
        pdf.showPage()
    pdf.save()
    return path


# ---------------------------------------------------------------- image variants

def rasterize(pdf_path: Path, page: int = 0, dpi: int = 200) -> Image.Image:
    document = pdfium.PdfDocument(str(pdf_path))
    try:
        bitmap = document[page].render(scale=dpi / 72)
        return bitmap.to_pil().convert('RGB')
    finally:
        document.close()


def photographed(image: Image.Image, seed: int) -> Image.Image:
    """Slight rotation, warm paper tone, blur and sensor noise: a phone photo of a printout."""
    rng = random.Random(seed)
    tinted = Image.blend(image, Image.new('RGB', image.size, (236, 228, 210)), 0.18)
    rotated = tinted.rotate(2.4, resample=Image.BICUBIC, expand=True, fillcolor=(120, 110, 100))
    blurred = rotated.filter(ImageFilter.GaussianBlur(0.8))
    noise = Image.effect_noise(blurred.size, 18).convert('RGB')
    noisy = Image.blend(blurred, noise, 0.08)
    width, height = noisy.size
    crop = (rng.randint(5, 25), rng.randint(5, 25), width - rng.randint(5, 25), height - rng.randint(5, 25))
    return noisy.crop(crop)


def image_only_pdf(image: Image.Image, path: Path, invisible_text: list[str] | None = None):
    """A scanner-style PDF: one raster per page, optionally with an invisible text layer.

    The invisible layer is drawn left to right in typing order, the way some scanner software
    writes it; a reader that follows glyph positions gets every Hebrew line reversed.
    """
    pdf = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    buffer = BytesIO()
    image.save(buffer, format='JPEG', quality=80)
    buffer.seek(0)
    pdf.drawImage(ImageReader(buffer), 0, 0, WIDTH, HEIGHT)
    if invisible_text:
        text = pdf.beginText()
        text.setTextRenderMode(3)
        text.setFont('HeSans', 12)
        y = HEIGHT - 120
        for line in invisible_text:
            text.setTextOrigin(60, y)
            text.textOut(line)
            y -= 26
        pdf.drawText(text)
    pdf.showPage()
    pdf.save()


def save_jpeg(image: Image.Image, path: Path, quality: int = 85):
    image.save(path, format='JPEG', quality=quality, optimize=False)


def save_png(image: Image.Image, path: Path):
    image.convert('L').save(path, format='PNG', optimize=True)


# ---------------------------------------------------------------- documents

def documents() -> list[Doc]:
    maya_name, maya_id = MAYA
    noam_name, noam_id = NOAM
    dana_name, dana_id = DANA
    return [
        Doc('106-maya-2025', [
            ['טופס 106 — ריכוז נתוני שכר ומס לשנת המס 2025',
             'שם המעסיק: אור ים דוגמה בע"מ',
             'מספר תיק ניכויים: 945000012',
             f'שם העובד: {maya_name}',
             f'מספר זהות: {maya_id}',
             'תקופת עבודה: 01/2025 עד 12/2025',
             'חודשי עבודה: 12',
             'עמוד 1 מתוך 2'],
            ['טופס 106 — המשך',
             f'מספר זהות: {maya_id}',
             'פירוט ניכויים והפרשות לקופות',
             'הסכומים במסמך זה אינם נתונים אמיתיים',
             'עמוד 2 מתוך 2']],
            {'kind': '106', 'year': 2025, 'identifiers': [maya_id, '945000012'],
             'issuer': 'אור ים דוגמה בע"מ', 'declared_pages': 2},
            variants=['scan-jpeg']),
        # The seeded demo case expects its 106 from EMPLOYER-A (app/seed.py): this one files
        # automatically in the seeded test environment.
        Doc('106-maya-2025-employer-a', [
            ['טופס 106 — ריכוז נתוני שכר ומס לשנת המס 2025',
             'שם המעסיק: EMPLOYER-A סניף ירושלים',
             'מספר תיק ניכויים: 945000046',
             f'שם העובד: {maya_name}',
             f'מספר זהות: {maya_id}',
             'חודשי עבודה: 12',
             'עמוד 1 מתוך 1']],
            {'kind': '106', 'year': 2025, 'identifiers': [maya_id, '945000046'],
             'issuer': 'EMPLOYER-A סניף ירושלים', 'declared_pages': 1}),
        Doc('106-noam-2025-visual', [
            ['טופס 106 לשנת המס 2025',
             'שם המעסיק: מאפיית השכונה דוגמה',
             'מספר תיק ניכויים: 945000020',
             f'שם העובד: {noam_name}',
             f'מספר זהות: {noam_id}',
             'עמוד 1 מתוך 1']],
            {'kind': '106', 'year': 2025, 'identifiers': [noam_id, '945000020'],
             'issuer': 'מאפיית השכונה דוגמה', 'declared_pages': 1},
            storage='visual'),
        Doc('867-maya-2025', [
            ['אישור מס שנתי — טופס 867 לשנת המס 2025',
             'שם הבנק: בנק הדוגמה לישראל',
             f'שם בעל החשבון: {maya_name}',
             f'ת.ז: {maya_id}',
             'הכנסות מריבית על פיקדונות',
             'הכנסות מדיבידנד',
             'רווחי הון מניירות ערך',
             'מס שנוכה במקור']],
            {'kind': '867', 'year': 2025, 'identifiers': [maya_id], 'issuer': 'בנק הדוגמה לישראל'},
            variants=['scan-png']),
        Doc('867-joint-maya-noam-2025', [
            ['אישור מס שנתי — טופס 867 לשנת המס 2025',
             'שם הבנק: בנק הדוגמה לישראל',
             'חשבון משותף',
             f'בעל חשבון ראשון: {maya_name}, ת.ז {maya_id}',
             f'בעל חשבון שני: {noam_name}, ת.ז {noam_id}',
             'הכנסות מריבית ורווחי הון']],
            {'kind': '867', 'year': 2025, 'identifiers': [maya_id, noam_id], 'issuer': 'בנק הדוגמה לישראל'}),
        Doc('provident-dana-2025', [
            ['אישור שנתי על הפקדות לקופת גמל ולקרן השתלמות',
             'שם החברה המנהלת: גמל דוגמה בע"מ',
             f'שם העמית: {dana_name}',
             f'ת.ז: {dana_id}',
             'לשנת המס 2025',
             'הפקדות עצמאי לפי סעיף 47',
             'הפקדות לקרן השתלמות']],
            {'kind': 'provident', 'year': 2025, 'identifiers': [dana_id], 'issuer': 'גמל דוגמה בע"מ'},
            variants=['image-pdf']),
        Doc('pension-noam-2025', [
            ['אישור שנתי על קצבה לשנת 2025',
             'שם המשלם: פנסיה ותיקה דוגמה בע"מ',
             f'מקבל הקצבה: {noam_name}',
             f'מספר זהות: {noam_id}',
             'קצבה חודשית ברוטו',
             'מס הכנסה שנוכה מהקצבה']],
            {'kind': 'pension', 'year': 2025, 'identifiers': [noam_id], 'issuer': 'פנסיה ותיקה דוגמה בע"מ'}),
        Doc('btl-maternity-maya-2025', [
            ['המוסד לביטוח לאומי (דוגמה)',
             'אישור שנתי למס הכנסה — דמי לידה',
             'לשנת 2025',
             f'שם המבוטחת: {maya_name}',
             f'ת.ז. {maya_id}',
             'תקופת התשלום: 03/2025 עד 06/2025',
             'מס הכנסה שנוכה במקור']],
            {'kind': 'maternity', 'year': 2025, 'identifiers': [maya_id]},
            variants=['photo-jpeg']),
        Doc('btl-reserve-noam-2025', [
            ['המוסד לביטוח לאומי (דוגמה)',
             'אישור על תשלום תגמולי מילואים',
             'לשנת המס 2025',
             f'שם המשרת: {noam_name}',
             f'מספר זהות: {noam_id}',
             'ימי שירות מילואים: 40']],
            {'kind': 'reserve_duty', 'year': 2025, 'identifiers': [noam_id]}),
        Doc('life-insurance-dana-2025', [
            ['אישור שנתי על תשלומי פרמיה — ביטוח חיים ואובדן כושר עבודה',
             'שם המבטח: ביטוח דוגמה בע"מ',
             f'המבוטחת: {dana_name}',
             f'ת.ז: {dana_id}',
             'לשנת המס 2025',
             'לצורך זיכוי לפי סעיף 45א']],
            {'kind': 'life_insurance', 'year': 2025, 'identifiers': [dana_id], 'issuer': 'ביטוח דוגמה בע"מ'}),
        Doc('857-noam-2025', [
            ['טופס 857 — אישור שנתי על ניכוי מס הכנסה מתשלומים המחייבים ניכוי מס במקור',
             'שם המשלם: לקוח עסקי דוגמה בע"מ',
             'מספר תיק ניכויים של המשלם: 945000038',
             f'מקבל התשלום: {noam_name}',
             f'מספר זהות מקבל התשלום: {noam_id}',
             'לשנת המס 2025']],
            {'kind': '857', 'year': 2025, 'identifiers': ['945000038', noam_id], 'issuer': 'לקוח עסקי דוגמה בע"מ'}),
        Doc('receipt-noam-2025', [
            ['קבלה מספר 0147',
             'שם העוסק: סטודיו דוגמה',
             'תאריך: 14/03/2025',
             f'התקבל מאת: {noam_name}, ת.ז {noam_id}',
             'סכום: 500.00 ₪',
             'אמצעי תשלום: העברה בנקאית']],
            {'kind': 'receipt', 'year': 2025, 'identifiers': [noam_id], 'issuer': 'סטודיו דוגמה'}),
        Doc('tax-invoice-maya-2025', [
            ['חשבונית מס מספר 3021',
             'שם העוסק: ספק דוגמה בע"מ',
             'ח.פ 510000011',
             'תאריך: 02/05/2025',
             f'לכבוד: {maya_name}, ת.ז {maya_id}',
             'סה"כ לפני מע"מ: 1,000.00',
             'מע"מ 18%: 180.00']],
            {'kind': 'tax_invoice', 'year': 2025, 'identifiers': ['510000011', maya_id], 'issuer': 'ספק דוגמה בע"מ'}),
        Doc('arnona-noam-2025', [
            ['עיריית דוגמה — חשבון ארנונה',
             'תקופת החיוב: 01/2025 עד 02/2025',
             f'שם המחזיק: {noam_name}',
             f'ת.ז: {noam_id}',
             'מספר נכס: 4401',
             'שטח לחיוב: 85 מ"ר']],
            {'kind': 'arnona', 'year': 2025, 'identifiers': [noam_id]}),
        Doc('vehicle-license-dana', [
            ['מדינת ישראל — משרד התחבורה (דוגמה)',
             'רישיון רכב',
             'מספר רישוי: 12-345-67',
             f'בעל הרכב: {dana_name}',
             f'ת.ז: {dana_id}',
             'שנת ייצור: 2019',
             'תוקף הרישיון: 31/12/2026']],
            {'kind': 'vehicle_license', 'year': None, 'identifiers': [dana_id]}),
        Doc('car-insurance-ambiguous-dana', [
            ['פוליסת ביטוח רכב — דוגמה',
             'כיסויים: ביטוח חובה וביטוח מקיף',
             f'המבוטחת: {dana_name}',
             f'ת.ז: {dana_id}',
             'תקופת הביטוח: 2025']],
            {'kind': None, 'year': 2025, 'identifiers': [dana_id]}),
        Doc('106-unknown-person-2025', [
            ['טופס 106 לשנת המס 2025',
             'שם המעסיק: אור ים דוגמה בע"מ',
             'שם העובד: עובד לא מוכר (דוגמה)',
             f'מספר זהות: {UNKNOWN_ID}',
             'עמוד 1 מתוך 1']],
            {'kind': '106', 'year': 2025, 'identifiers': [UNKNOWN_ID], 'issuer': 'אור ים דוגמה בע"מ',
             'declared_pages': 1}),
        Doc('irrelevant-flyer', [
            ['מבצע חורף בחנות החשמל של השכונה',
             'מזגנים ומפזרי חום בהנחה של עד 30%',
             'רק 1,106.00 ₪ לתנור חימום',
             'חייגו עכשיו: 03-1060000',
             'משלוח חינם עד הבית',
             'נשמח לראותכם!']],
            {'kind': None, 'year': None, 'identifiers': []}),
    ]


def signature_image() -> Image.Image:
    """An email-signature image: name, studio, phone. Not a document of any kind."""
    path = OUT / '_signature.pdf'
    pdf = canvas.Canvas(str(path), pagesize=(420, 160), invariant=1)
    lines = ['מסמך סינתטי לבדיקה — אינו טופס תקף', 'בברכה,', 'דנה רז | סטודיו דוגמה', 'נייד: 050-0000003']
    y = 125
    for line in lines:
        visual = get_display(line, base_dir='R')
        pdf.setFont('HeSans', 15)
        pdf.drawRightString(400, y, visual)
        y -= 30
    pdf.showPage()
    pdf.save()
    image = rasterize(path, dpi=150)
    path.unlink()
    return image


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    expected = {}
    for doc in documents():
        pdf_path = write_pdf(doc)
        expected[pdf_path.name] = {**doc.expected, 'ocr': False, 'storage': doc.storage}
        scan_expectation = {**doc.expected, 'ocr': True}
        if 'declared_pages' in scan_expectation and len(doc.pages) > 1:
            scan_expectation['complete'] = False
        if 'scan-jpeg' in doc.variants:
            name = f'{doc.key}-scan.jpg'
            save_jpeg(rasterize(pdf_path), OUT / name)
            expected[name] = scan_expectation
        if 'scan-png' in doc.variants:
            name = f'{doc.key}-scan.png'
            save_png(rasterize(pdf_path), OUT / name)
            expected[name] = scan_expectation
        if 'image-pdf' in doc.variants:
            name = f'{doc.key}-scan.pdf'
            image_only_pdf(rasterize(pdf_path), OUT / name)
            expected[name] = scan_expectation
        if 'photo-jpeg' in doc.variants:
            name = f'{doc.key}-photo.jpg'
            save_jpeg(photographed(rasterize(pdf_path), seed=7), OUT / name, quality=78)
            expected[name] = scan_expectation
    # A scanner PDF whose invisible text layer reads reversed: exercises the reversed-line repair.
    base = next(doc for doc in documents() if doc.key == '106-maya-2025')
    layer_lines = [BANNER, *base.pages[0]]
    image_only_pdf(rasterize(OUT / '106-maya-2025.pdf'), OUT / '106-maya-2025-reversed-layer.pdf', layer_lines)
    expected['106-maya-2025-reversed-layer.pdf'] = {**base.expected, 'ocr': False, 'storage': 'reversed-layer',
                                                    'complete': False}
    signature = signature_image()
    save_png(signature, OUT / 'email-signature.png')
    expected['email-signature.png'] = {'kind': None, 'year': None, 'identifiers': [], 'ocr': True}
    (OUT / 'expected.json').write_text(json.dumps(expected, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Generated {len(expected)} synthetic Hebrew samples in {OUT.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
