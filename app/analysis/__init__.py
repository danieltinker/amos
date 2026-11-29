"""Local document analysis. `analyze` never sends bytes anywhere."""
from .types import LocalAnalysis, PageText, IdentifierHit, FieldHit, normalize, ENGINE_VERSION


def analyze(data: bytes, mime: str, filename: str = '', settings=None) -> LocalAnalysis:
    try:
        from .engine import analyze as run
    except ImportError:  # engine package not installed in this checkout
        return LocalAnalysis(engine='none', warnings=['analysis engine is not installed'])
    return run(data, mime, filename, settings)


def analyze_isolated(data: bytes, mime: str, filename: str = '', settings=None) -> LocalAnalysis:
    try:
        from .engine import analyze_isolated as run
    except ImportError:
        return analyze(data, mime, filename, settings)
    return run(data, mime, filename, settings)


def render_page(data: bytes, mime: str, page: int = 1, max_px: int = 1600) -> bytes:
    """PNG bytes of one page. Raises ImportError when the engine is not installed."""
    from .engine import render_page as run
    return run(data, mime, page, max_px)
