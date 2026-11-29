"""Build the synthetic `.eml` samples in this folder.

    .venv/bin/python fixtures/email/build.py

Every sender is invented and uses the reserved `example.invalid` domain. Attachments are the
synthetic PDFs already in `fixtures/` (not modified), plus images and a Word file drawn here.
Boundaries, dates and Message-IDs are fixed so the output is the same on every run.
"""
from email import policy
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path
import random
import zipfile

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent
DATE = 'Sun, 29 Nov 2026 09:00:00 +0200'
OFFICE = 'intake@office.example.invalid'


def pdf(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def phone_photo() -> bytes:
    """A 1200x1600 'photo of a form': large enough to be kept, not a real document."""
    rng = random.Random(106)
    image = Image.new('RGB', (1200, 1600), (236, 232, 222))
    draw = ImageDraw.Draw(image)
    for _ in range(4000):
        x = rng.randrange(1200)
        y = rng.randrange(1600)
        shade = rng.randrange(180, 235)
        draw.point((x, y), fill=(shade, shade, shade))
    draw.rectangle((100, 120, 1100, 1480), outline=(40, 40, 40), width=4)
    draw.text((140, 160), 'SYNTHETIC TEST PHOTO - NOT A VALID FORM', fill=(10, 10, 10))
    for row in range(30):
        y = 260 + row * 40
        draw.line((140, y, 1060, y), fill=(90, 90, 90), width=2)
    out = BytesIO()
    image.save(out, 'JPEG', quality=85)
    return out.getvalue()


def signature_logo() -> bytes:
    image = Image.new('RGB', (160, 48), (255, 255, 255))
    ImageDraw.Draw(image).text((8, 16), 'LOGO', fill=(0, 80, 160))
    out = BytesIO()
    image.save(out, 'PNG')
    return out.getvalue()


def word_file() -> bytes:
    """A minimal .docx-shaped zip (only what is needed to be recognised as Word)."""
    out = BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for name, body in [('[Content_Types].xml', '<Types/>'),
                           ('word/document.xml', '<w:document>synthetic</w:document>')]:
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 29, 9, 0, 0))
            archive.writestr(info, body)
    return out.getvalue()


def message(subject: str, sender: str, message_id: str, body: str) -> EmailMessage:
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = sender
    msg['To'] = OFFICE
    msg['Subject'] = subject
    msg['Date'] = DATE
    msg['Message-ID'] = f'<{message_id}@example.invalid>'
    msg.set_content(body)
    return msg


def fix_boundaries(msg: EmailMessage, name: str):
    """Replace random MIME boundaries with stable ones."""
    for number, part in enumerate(msg.walk()):
        if part.is_multipart():
            part.set_boundary(f'=_tik_{name}_{number}')


def single_pdf():
    msg = message('Form 106 for 2025', 'Maya Levi (synthetic) <demo-maya@example.invalid>', 'single-pdf',
                  'Hello,\nAttached is my form 106.\nThanks')
    msg.add_attachment(pdf('106.pdf'), maintype='application', subtype='pdf', filename='106.pdf')
    return msg


def several_with_unsupported():
    msg = message('Documents for the annual report', 'Dana Raz (synthetic) <demo-dana@example.invalid>',
                  'several', 'Three files attached. The Word file is my notes.')
    msg.add_attachment(pdf('provident.pdf'), maintype='application', subtype='pdf', filename='provident.pdf')
    msg.add_attachment(pdf('receipt.pdf'), maintype='application', subtype='pdf', filename='receipt.pdf')
    msg.add_attachment(word_file(), maintype='application',
                       subtype='vnd.openxmlformats-officedocument.wordprocessingml.document', filename='notes.docx')
    return msg


def forwarded():
    original = message('Form 106 from employer B', 'Payroll (synthetic) <payroll@employer-b.example.invalid>',
                       'forwarded-original', 'Please find the 106 attached.')
    original.add_attachment(pdf('106-employer-b.pdf'), maintype='application', subtype='pdf',
                            filename='106-employer-b.pdf')
    msg = message('Fwd: Form 106 from employer B', 'Noam Cohen (synthetic) <demo-noam@example.invalid>',
                  'forwarded', 'Forwarding what my employer sent.')
    msg.add_attachment(original, filename='original.eml')
    return msg


def photo_and_logo():
    msg = message('Photo of my form', 'Unknown Sender (synthetic) <someone@example.invalid>', 'photo',
                  'Photo attached.\n-- \nSynthetic signature')
    html = ('<html><body><p>Photo attached.</p><img src="cid:photo@example.invalid">'
            '<p>--<br>Synthetic signature <img src="cid:logo@example.invalid"></p>'
            '<script>alert("never run")</script></body></html>')
    msg.add_alternative(html, subtype='html')
    html_part = msg.get_payload()[1]
    html_part.add_related(phone_photo(), maintype='image', subtype='jpeg', cid='<photo@example.invalid>',
                          filename='IMG_0001.jpg', disposition='inline')
    html_part.add_related(signature_logo(), maintype='image', subtype='png', cid='<logo@example.invalid>',
                          filename='logo.png', disposition='inline')
    return msg


def hebrew_names():
    msg = message('טופס 106 לשנת 2025 · דוגמה', 'מאיה לוי · דוגמה <demo-maya@example.invalid>', 'hebrew',
                  'שלום,\nמצורפת חשבונית המס.\nתודה')
    msg.add_attachment(pdf('tax-invoice.pdf'), maintype='application', subtype='pdf',
                       filename='חשבונית מס 2025.pdf')
    return msg


def no_attachments():
    return message('שאלה על הדוח השנתי', 'דנה רז · דוגמה <demo-dana@example.invalid>', 'no-attachments',
                   'שלום,\nמתי צריך לשלוח את המסמכים?\nתודה')


SAMPLES = {
    'single-pdf.eml': single_pdf,
    'several-with-unsupported.eml': several_with_unsupported,
    'forwarded.eml': forwarded,
    'photo-and-logo.eml': photo_and_logo,
    'hebrew-names.eml': hebrew_names,
    'no-attachments.eml': no_attachments,
}


def build(target: Path = HERE):
    for filename, make in SAMPLES.items():
        msg = make()
        fix_boundaries(msg, filename.split('.')[0].replace('-', '_'))
        (target / filename).write_bytes(msg.as_bytes(policy=policy.SMTP))


if __name__ == '__main__':
    build()
    print('\n'.join(sorted(SAMPLES)))
