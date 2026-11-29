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

def inspect(data, settings):
    if not data:
        raise HTTPException(422, 'הקובץ ריק')
    if len(data) > settings.max_bytes:
        megabytes = max(1, settings.max_bytes // (1024 * 1024))
        raise HTTPException(422, f'הקובץ גדול מ־{megabytes} MB')
    if data.startswith(b'%PDF-'):
        try:
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise ValueError('encrypted')
            count = len(reader.pages)
            if count < 1 or count > settings.max_pages:
                raise ValueError('page limit')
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
                        raise ValueError('active content')
                    for v in obj.values(): scan(v, depth+1)
                elif isinstance(obj, (list, tuple)):
                    for v in obj: scan(v, depth+1)
            scan(reader.trailer)
            return 'application/pdf', count
        except Exception:
            raise HTTPException(422, 'PDF פגום, מוגן, פעיל או עם יותר מ־50 עמודים; העלו עותק תקין')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            image = Image.open(BytesIO(data))
            if image.format not in ['JPEG','PNG']:
                raise ValueError('format')
            mime = 'image/jpeg' if image.format=='JPEG' else 'image/png'
            image.verify()
        return mime, 1
    except Exception:
        raise HTTPException(422, 'כרגע נתמכים PDF, JPG ו־PNG בלבד. תמונת HEIC יש להמיר או לצלם מחדש')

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
