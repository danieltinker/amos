from pathlib import Path
from io import BytesIO
import hashlib
import os
import tempfile
import warnings
from fastapi import HTTPException
from pypdf import PdfReader
from PIL import Image

Image.MAX_IMAGE_PIXELS = 24_000_000

class FileRefused(HTTPException):
    """A file we will not store: 422 with `{code, message, retriable}` (V13). None of these
    causes goes away by sending the same file again, so `retriable` is false."""

    def __init__(self, code: str, message: str, retriable: bool = False):
        super().__init__(422, {'code': code, 'message': message, 'retriable': retriable})


# What a file that is not PDF/JPEG/PNG actually is, from its first bytes.
SIGNATURES = [
    (b'PK\x03\x04', 'קובץ Word, Excel או ZIP'),
    (b'\xd0\xcf\x11\xe0', 'קובץ Office ישן (doc / xls)'),
    (b'GIF8', 'תמונת GIF'),
    (b'BM', 'תמונת BMP'),
    (b'II*\x00', 'תמונת TIFF'),
    (b'MM\x00*', 'תמונת TIFF'),
    (b'Rar!', 'קובץ RAR'),
    (b'7z\xbc\xaf', 'קובץ 7z'),
    (b'{\\rtf', 'מסמך RTF'),
]
SUPPORTED = 'נתמכים קובצי PDF, JPG ו־PNG בלבד'
ARCHIVES = ('קובץ RAR', 'קובץ 7z')


def detected_type(data: bytes) -> str | None:
    head = data[:16]
    if head[4:8] == b'ftyp' and head[8:12] in (b'heic', b'heix', b'mif1', b'msf1', b'hevc'):
        return 'תמונת HEIC (אייפון)'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'תמונת WEBP'
    for signature, name in SIGNATURES:
        if head.startswith(signature):
            return name
    return None


def _unsupported(data):
    found = detected_type(data)
    if found and 'HEIC' in found:
        return FileRefused('unsupported_type', f'זוהי {found}. {SUPPORTED}: אפשר להמיר אותה ל־JPG או לצלם שוב')
    if found:
        # Hebrew agreement: "זוהי תמונת…" (feminine), "זהו קובץ/מסמך…" (masculine).
        feminine = found.startswith('תמונת')
        pronoun, it = ('זוהי', 'אותה') if feminine else ('זהו', 'אותו')
        if found in ARCHIVES:
            advice = 'יש לחלץ ממנו את הקבצים ולהוסיף אותם בנפרד'
        elif 'ZIP' in found:
            advice = 'אפשר לשמור אותו כ־PDF, ואם זה קובץ ZIP – לחלץ ממנו את הקבצים'
        else:
            advice = f'אפשר לשמור {it} כ־PDF'
        return FileRefused('unsupported_type', f'{pronoun} {found}. {SUPPORTED}: {advice}')
    return FileRefused('unsupported_type', f'סוג הקובץ אינו נתמך. {SUPPORTED}')


def _check_pdf(data, settings):
    try:
        reader = PdfReader(BytesIO(data), strict=True)
    except Exception:
        raise FileRefused('corrupt_pdf', 'קובץ ה־PDF פגום ולא נפתח. בקשו עותק תקין')
    try:
        encrypted = reader.is_encrypted
    except Exception:
        raise FileRefused('corrupt_pdf', 'קובץ ה־PDF פגום ולא נפתח. בקשו עותק תקין')
    if encrypted:
        raise FileRefused('encrypted_pdf', 'קובץ ה־PDF מוגן בסיסמה. בקשו עותק ללא סיסמה')
    try:
        count = len(reader.pages)
    except Exception:
        raise FileRefused('corrupt_pdf', 'קובץ ה־PDF פגום ולא נפתח. בקשו עותק תקין')
    if count < 1:
        raise FileRefused('corrupt_pdf', 'בקובץ ה־PDF אין עמודים')
    if count > settings.max_pages:
        raise FileRefused('too_many_pages', f'בקובץ {count} עמודים; אפשר עד {settings.max_pages}. פצלו אותו לכמה קבצים')
    seen = set()

    def scan(obj, depth=0):
        if depth > 40:
            raise ValueError('structure limit')
        if hasattr(obj, 'get_object'):
            obj = obj.get_object()
        marker = id(obj)
        if marker in seen:
            return
        seen.add(marker)
        if len(seen) > 50000:
            raise ValueError('structure limit')
        if isinstance(obj, dict):
            if any(k in obj for k in ['/JavaScript','/JS','/AA','/OpenAction','/EmbeddedFiles','/Launch','/XFA']):
                raise PermissionError('active content')
            for v in obj.values(): scan(v, depth+1)
        elif isinstance(obj, (list, tuple)):
            for v in obj: scan(v, depth+1)
    try:
        scan(reader.trailer)
    except PermissionError:
        raise FileRefused('active_content', 'קובץ ה־PDF מכיל תוכן פעיל (קוד או קבצים מוטמעים). בקשו עותק רגיל או הדפסה ל־PDF')
    except Exception:
        raise FileRefused('corrupt_pdf', 'מבנה קובץ ה־PDF פגום או מורכב מדי. בקשו עותק תקין')
    return 'application/pdf', count


def inspect(data, settings):
    """(mime, pages) for a file we accept, or FileRefused naming the real cause."""
    if not data:
        raise FileRefused('empty', 'הקובץ ריק')
    if len(data) > settings.max_bytes:
        megabytes = max(1, settings.max_bytes // (1024 * 1024))
        raise FileRefused('too_large', f'הקובץ גדול מ־{megabytes} MB')
    if data.startswith(b'%PDF-'):
        return _check_pdf(data, settings)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            image = Image.open(BytesIO(data))
            if image.format not in ['JPEG','PNG']:
                raise _unsupported(data)
            mime = 'image/jpeg' if image.format=='JPEG' else 'image/png'
            image.verify()
        return mime, 1
    except FileRefused:
        raise
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise FileRefused('too_many_pixels', 'התמונה גדולה מדי בפיקסלים. צלמו או סרקו שוב ברזולוציה נמוכה יותר')
    except Exception:
        raise _unsupported(data)

def save_original(data, settings):
    digest = hashlib.sha256(data).hexdigest()
    destination = settings.data_dir / 'objects' / digest
    if not destination.exists():
        fd, tmp = tempfile.mkstemp(dir=destination.parent)
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, destination)
            # Keep the containing directory entry durable on POSIX.
            directory_fd = os.open(destination.parent, os.O_RDONLY)
            try: os.fsync(directory_fd)
            finally: os.close(directory_fd)
        finally:
            if Path(tmp).exists(): Path(tmp).unlink()
    return digest

def read_original(document, settings):
    path = settings.data_dir / 'objects' / document.sha256
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != document.sha256:
        raise RuntimeError('Object integrity check failed')
    return data
