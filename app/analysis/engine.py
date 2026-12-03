"""Local analysis engine: bytes in, facts out. No database, no network, no page text in logs."""
from dataclasses import asdict, dataclass
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import facts, reading, rules
from .types import FieldHit, IdentifierHit, LocalAnalysis, PageText

DEFAULT_LANGS = 'heb+eng'
PACKAGE_ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass
class IsolationLimits:
    """Bounds for `analyze_isolated`. Tests may replace `LIMITS`; deployments use the defaults."""
    wall_seconds: float = 150.0
    cpu_seconds: int = 150
    memory_bytes: int = 2 * 1024 ** 3
    file_bytes: int = 64 * 1024 ** 2
    output_bytes: int = 32 * 1024 ** 2


LIMITS = IsolationLimits()


@dataclass
class _Options:
    ocr: str
    langs: str


def _options(settings) -> _Options:
    ocr = getattr(settings, 'ocr', None) or 'auto'
    langs = getattr(settings, 'ocr_langs', None) or DEFAULT_LANGS
    if ocr not in ('auto', 'off'):
        ocr = 'auto'
    return _Options(ocr=ocr, langs=langs)


# ---------------------------------------------------------------- reading pages

class _OcrBudget:
    """Counts OCR'd pages and seconds for one document."""

    def __init__(self, options: _Options, warnings: list[str]):
        self.options = options
        self.warnings = warnings
        self.pages_done = 0
        self.started = time.monotonic()
        self.skipped: list[int] = []
        self.used = False
        self.available = options.ocr == 'auto' and reading.tesseract_path() is not None
        if options.ocr == 'off':
            self.reason = 'OCR is switched off'
        elif not self.available:
            self.reason = 'OCR unavailable: tesseract is not installed'
        else:
            self.reason = ''

    def remaining_seconds(self) -> float:
        return reading.OCR_TOTAL_SECONDS - (time.monotonic() - self.started)

    def allows_another_page(self) -> bool:
        return (self.available and self.pages_done < reading.MAX_OCR_PAGES
                and self.remaining_seconds() > 2)

    def read(self, image, page_number: int) -> PageText:
        if not self.available:
            self._note(self.reason)
            return PageText(page_number, '', 'none')
        if not self.allows_another_page():
            self.skipped.append(page_number)
            return PageText(page_number, '', 'none')
        self.pages_done += 1
        timeout = min(reading.OCR_PAGE_TIMEOUT, self.remaining_seconds())
        try:
            text = reading.ocr_image(image, self.options.langs, timeout)
        except subprocess.TimeoutExpired:
            self._note(f'OCR timed out on page {page_number}')
            return PageText(page_number, '', 'none')
        except (RuntimeError, ValueError, OSError) as error:
            self._note(f'OCR failed on page {page_number}: {type(error).__name__}')
            return PageText(page_number, '', 'none')
        self.used = True
        return PageText(page_number, text, 'ocr' if text.strip() else 'none')

    def finish(self):
        if self.skipped:
            self._note(f'OCR limit reached; pages not read: {_ranges(self.skipped)}')

    def _note(self, message: str):
        if message and message not in self.warnings:
            self.warnings.append(message)


def _ranges(numbers: list[int]) -> str:
    if len(numbers) <= 3:
        return ', '.join(str(n) for n in numbers)
    return f'{numbers[0]}-{numbers[-1]}'


def _read_pdf(data: bytes, budget: _OcrBudget, warnings: list[str]) -> list[PageText]:
    document = reading.open_pdf(data)
    try:
        total = len(document)
        if total < 1:
            raise reading.ReadError('pdf has no pages')
        if total > reading.MAX_TEXT_PAGES:
            warnings.append(f'document has {total} pages; only the first {reading.MAX_TEXT_PAGES} were read')
        pages = []
        for index in range(min(total, reading.MAX_TEXT_PAGES)):
            page = document[index]
            try:
                pages.append(_read_pdf_page(page, index + 1, budget, warnings))
            finally:
                page.close()
        return pages
    finally:
        document.close()


def _read_pdf_page(page, number: int, budget: _OcrBudget, warnings: list[str]) -> PageText:
    try:
        text, reversed_lines = reading.pdf_page_text(page)
    except MemoryError:
        raise
    except Exception:  # a damaged content stream must not stop the other pages
        warnings.append(f'text layer of page {number} could not be read')
        text, reversed_lines = '', 0
    if reversed_lines:
        warnings.append(f'page {number}: {reversed_lines} reversed Hebrew lines converted')
    if reading.text_layer_is_usable(text):
        return PageText(number, text, 'pdf_text')
    if budget.available:
        try:
            image = reading.render_pdf_page(page, reading.RENDER_LONG_SIDE, reading.RENDER_PIXEL_CAP)
        except MemoryError:
            raise
        except Exception:
            warnings.append(f'page {number} could not be rendered')
            return PageText(number, text, 'pdf_text' if text.strip() else 'none')
        result = budget.read(image, number)
        if result.text.strip():
            return result
    else:
        budget.read(None, number)
    return PageText(number, text, 'pdf_text' if text.strip() else 'none')


def _read_image(data: bytes, budget: _OcrBudget) -> list[PageText]:
    image = reading.open_image(data)
    return [budget.read(image, 1)]


def read_pages(data: bytes, mime: str, options: _Options, warnings: list[str]) -> tuple[list[PageText], bool]:
    budget = _OcrBudget(options, warnings)
    kind = reading.sniff_mime(data, mime)
    if mime and kind != mime and mime in (reading.PDF_MIME, *reading.IMAGE_MIMES):
        warnings.append(f'declared type {mime} does not match the content ({kind or "unknown"})')
    if kind == reading.PDF_MIME:
        pages = _read_pdf(data, budget, warnings)
    elif kind in reading.IMAGE_MIMES:
        pages = _read_image(data, budget)
    else:
        raise reading.ReadError('unsupported file type')
    budget.finish()
    return pages, budget.used


# ---------------------------------------------------------------- public functions

def analyze(data: bytes, mime: str, filename: str = '', settings=None) -> LocalAnalysis:
    """Read the document and report kind, year, identifiers, issuer, fields and page markers.

    Never raises: a hostile or broken file gives a result whose warnings say why.
    """
    return run_analysis(data, mime, filename, settings, propagate_memory_errors=False)


def run_analysis(data: bytes, mime: str, filename: str, settings, *,
                 propagate_memory_errors: bool) -> LocalAnalysis:
    """`analyze` with a choice about MemoryError.

    Inline, running out of memory is reported like any other failure. In the isolated child it is
    re-raised, so the child can exit with its memory-limit code and the parent reports one stable
    warning instead of a result that looks like a damaged file.
    """
    options = _options(settings)
    result = LocalAnalysis()
    warnings = result.warnings
    if not data:
        warnings.append('empty file')
        return result
    try:
        pages, ocr_used = read_pages(data, mime, options, warnings)
        result.pages = pages
        result.ocr_used = ocr_used
        _fill_facts(result, filename)
    except reading.ReadError as error:
        return LocalAnalysis(warnings=[*warnings, str(error)])
    except MemoryError:
        if propagate_memory_errors:
            raise
        return LocalAnalysis(warnings=[*warnings, 'analysis failed: MemoryError'])
    except Exception as error:  # never let a hostile file raise into the pipeline
        return LocalAnalysis(warnings=[*warnings, f'analysis failed: {type(error).__name__}'])
    return result


def _fill_facts(result: LocalAnalysis, filename: str):
    texts = [page.text for page in result.pages]
    if not any(text.strip() for text in texts):
        result.warnings.append('no readable text')
    kind = rules.classify(texts)
    result.kind = kind.kind
    result.kind_score = kind.score
    result.kind_evidence = kind.evidence[:6] if kind.kind else []
    result.warnings.extend(kind.warnings)
    year = facts.find_year(texts, filename)
    result.year = year.year
    result.year_evidence = year.evidence[:120]
    result.warnings.extend(year.warnings)
    result.identifiers = facts.find_identifiers(texts)
    result.issuer = facts.find_issuer(texts)
    result.fields = facts.find_fields(texts)
    declared, page_warnings = facts.find_declared_pages(texts)
    result.declared_pages = declared
    result.warnings.extend(page_warnings)
    if declared is not None and declared != len(result.pages):
        result.warnings.append(f'document says {declared} pages; file has {len(result.pages)}')


def render_page(data: bytes, mime: str, page: int = 1, max_px: int = 1600) -> bytes:
    """PNG bytes of one page, longest side at most max_px. Raises ValueError for a bad page."""
    max_px = max(64, min(int(max_px), 4000))
    kind = reading.sniff_mime(data, mime)
    if kind in reading.IMAGE_MIMES:
        if page != 1:
            raise ValueError('an image has one page')
        image = reading.open_image(data)
        return reading.to_png(reading.fit_within(image, max_px))
    if kind != reading.PDF_MIME:
        raise ValueError('unsupported file type')
    document = reading.open_pdf(data)
    try:
        if page < 1 or page > len(document):
            raise ValueError('page out of range')
        pdf_page = document[page - 1]
        try:
            image = reading.render_pdf_page(pdf_page, max_px, max_px * max_px)
        finally:
            pdf_page.close()
        return reading.to_png(reading.fit_within(image, max_px))
    finally:
        document.close()


# ---------------------------------------------------------------- isolation

def to_payload(result: LocalAnalysis) -> dict:
    """Full in-memory result for the parent process (includes page text; never stored)."""
    return asdict(result)


def from_payload(payload: dict) -> LocalAnalysis:
    result = LocalAnalysis(**{key: value for key, value in payload.items()
                              if key not in ('pages', 'identifiers', 'fields')})
    result.pages = [PageText(**page) for page in payload.get('pages', [])]
    result.identifiers = [IdentifierHit(**hit) for hit in payload.get('identifiers', [])]
    result.fields = [FieldHit(**hit) for hit in payload.get('fields', [])]
    return result


def _child_environment() -> dict:
    """A minimal environment: the child never sees API keys or other secrets."""
    environment = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'C.UTF-8',
                   'OMP_THREAD_LIMIT': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
    if os.environ.get('TESSDATA_PREFIX'):
        environment['TESSDATA_PREFIX'] = os.environ['TESSDATA_PREFIX']
    return environment


# Every way the isolated child can fail gives a result with no facts and exactly one warning,
# f'{ISOLATION_FAILURE}: {reason}', where reason is one of ISOLATION_REASONS. app/warnings_he.py
# maps the prefix to the "could not read the document" note for staff.
ISOLATION_FAILURE = 'analysis process failed'
ISOLATION_REASONS = (
    'timeout',           # wall-clock limit reached; the child was killed
    'cpu_limit',         # RLIMIT_CPU reached (SIGXCPU)
    'memory_limit',      # MemoryError inside the child (RLIMIT_AS reached)
    'file_limit',        # RLIMIT_FSIZE reached (SIGXFSZ; CPython ignores it, so a Python
                         # child reports EFBIG as an error and ends as exit_error)
    'killed',            # SIGKILL from outside, for example the kernel's out-of-memory killer
    'crashed',           # any other signal: abort, segmentation fault, bus error
    'start_failed',      # the process could not be started, or the child could not load its libraries
    'exit_error',        # any other non-zero exit
    'bad_output',        # exit 0 but the output is not the expected result
    'output_too_large',  # more output than IsolationLimits.output_bytes
)


def isolation_failure(reason: str) -> LocalAnalysis:
    """The result for a failed isolated run: no facts, one stable warning."""
    if reason not in ISOLATION_REASONS:
        reason = 'exit_error'
    return LocalAnalysis(warnings=[f'{ISOLATION_FAILURE}: {reason}'])


def _signal_reason(number: int) -> str:
    if number == signal.SIGXCPU:
        return 'cpu_limit'
    if number == signal.SIGXFSZ:
        return 'file_limit'
    if number == signal.SIGKILL:
        return 'killed'
    return 'crashed'


def _exit_reason(returncode: int) -> str:
    from . import _child
    if returncode < 0:
        return _signal_reason(-returncode)
    if returncode == _child.EXIT_MEMORY:
        return 'memory_limit'
    if returncode == _child.EXIT_STARTUP:
        return 'start_failed'
    return 'exit_error'


def _child_command(request: dict) -> list[str]:
    """The command line of the isolated child. Tests replace this to run stub children."""
    return [sys.executable, '-I', '-c',
            'import sys; sys.path.insert(0, sys.argv[1]); '
            'from app.analysis._child import main; main()',
            str(PACKAGE_ROOT), json.dumps(request)]


def _run_child(request: dict, data: bytes, wall_seconds: float) -> tuple[str | None, bytes]:
    """Run the child. Returns (failure reason or None, stdout)."""
    limits = LIMITS
    try:
        completed = subprocess.run(_child_command(request), input=data, capture_output=True,
                                   timeout=wall_seconds, env=_child_environment(),
                                   cwd=str(PACKAGE_ROOT), check=False)
    except subprocess.TimeoutExpired:
        return 'timeout', b''
    except OSError:
        return 'start_failed', b''
    if completed.returncode != 0:
        return _exit_reason(completed.returncode), b''
    if len(completed.stdout) > limits.output_bytes:
        return 'output_too_large', b''
    return None, completed.stdout


def analyze_isolated(data: bytes, mime: str, filename: str = '', settings=None) -> LocalAnalysis:
    """Run `analyze` in a child process with wall-clock, CPU, memory and file-size limits."""
    options = _options(settings)
    limits = LIMITS
    request = {'mime': mime or '', 'filename': (filename or '')[:200], 'ocr': options.ocr,
               'langs': options.langs, 'cpu_seconds': limits.cpu_seconds,
               'memory_bytes': limits.memory_bytes, 'file_bytes': limits.file_bytes}
    reason, output = _run_child(request, data, limits.wall_seconds)
    if reason:
        return isolation_failure(reason)
    try:
        payload = json.loads(output)
        if not isinstance(payload, dict):
            raise TypeError('not an object')
        return from_payload(payload)
    except (ValueError, TypeError, KeyError, AttributeError):
        return isolation_failure('bad_output')


# ---------------------------------------------------------------- isolated page preview

RENDER_WALL_SECONDS = 30.0


class PreviewFailed(Exception):
    """The isolated renderer gave no image. `timed_out` tells a time limit from a failure."""

    def __init__(self, reason: str, timed_out: bool = False):
        super().__init__(reason)
        self.timed_out = timed_out


def render_page_isolated(data: bytes, mime: str, page: int = 1, max_px: int = 1600,
                         wall_seconds: float = RENDER_WALL_SECONDS) -> bytes:
    """`render_page` in a child process with the same CPU, memory and file limits as analysis,
    and a wall-clock timeout. Raises PreviewFailed (reason: one of ISOLATION_REASONS) instead of
    returning a partial image."""
    limits = LIMITS
    request = {'mode': 'render', 'mime': mime or '', 'page': int(page), 'max_px': int(max_px),
               'cpu_seconds': min(limits.cpu_seconds, int(wall_seconds) + 5),
               'memory_bytes': limits.memory_bytes, 'file_bytes': limits.file_bytes}
    reason, output = _run_child(request, data, wall_seconds)
    if reason:
        raise PreviewFailed(reason, timed_out=reason == 'timeout')
    if not output.startswith(b'\x89PNG'):
        raise PreviewFailed('bad_output')
    return output
