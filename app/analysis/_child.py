"""Entry point of the isolated analysis process. Limits are applied before any document byte is read.

Exit codes the parent understands (engine._exit_reason):
  0              the result (JSON, or PNG in render mode) is on stdout
  EXIT_MEMORY    MemoryError: the address-space limit was reached
  EXIT_STARTUP   the child could not prepare itself (bad request, libraries would not load)
  EXIT_ERROR     any other unexpected error
A signal (CPU or file-size limit, abort, kill) shows up as a negative return code instead.
"""
import json
import os
import sys

EXIT_MEMORY = 3
EXIT_STARTUP = 4
EXIT_ERROR = 5


def _apply_limits(request: dict):
    try:
        import resource
    except ImportError:  # not POSIX: only the parent's wall-clock timeout applies
        return
    cpu = int(request['cpu_seconds'])
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 5))
    memory = int(request['memory_bytes'])
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    file_bytes = int(request['file_bytes'])
    resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _preload():
    """Load the libraries now, under the limits, so a failure here is a start-up failure and not a
    misleading "could not be opened" for the document."""
    import pypdfium2  # noqa: F401
    import pypdfium2.raw  # noqa: F401
    from PIL import Image  # noqa: F401
    from . import engine  # noqa: F401


class _Settings:
    def __init__(self, request: dict):
        self.ocr = request['ocr']
        self.ocr_langs = request['langs']


def _run(request: dict, data: bytes) -> bytes:
    from . import engine
    if request.get('mode') == 'render':
        return engine.render_page(data, request['mime'], int(request['page']), int(request['max_px']))
    result = engine.run_analysis(data, request['mime'], request['filename'], _Settings(request),
                                 propagate_memory_errors=True)
    return json.dumps(engine.to_payload(result), ensure_ascii=False).encode('utf-8')


def main():
    # os._exit: after a MemoryError, printing a traceback or running clean-up may fail again.
    try:
        request = json.loads(sys.argv[2])
        _apply_limits(request)
        _preload()
    except MemoryError:
        os._exit(EXIT_MEMORY)
    except BaseException:
        os._exit(EXIT_STARTUP)
    try:
        data = sys.stdin.buffer.read()
        output = _run(request, data)
        sys.stdout.buffer.write(output)
        sys.stdout.buffer.flush()
    except MemoryError:
        os._exit(EXIT_MEMORY)
    except BaseException:
        os._exit(EXIT_ERROR)
