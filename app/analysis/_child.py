"""Entry point of the isolated analysis process. Limits are applied before any document byte is read."""
import json
import sys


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


class _Settings:
    def __init__(self, request: dict):
        self.ocr = request['ocr']
        self.ocr_langs = request['langs']


def main():
    request = json.loads(sys.argv[2])
    _apply_limits(request)
    data = sys.stdin.buffer.read()
    if request.get('mode') == 'render':
        from .engine import render_page
        png = render_page(data, request['mime'], int(request['page']), int(request['max_px']))
        sys.stdout.buffer.write(png)
        sys.stdout.buffer.flush()
        return
    from .engine import analyze, to_payload
    result = analyze(data, request['mime'], request['filename'], _Settings(request))
    sys.stdout.buffer.write(json.dumps(to_payload(result), ensure_ascii=False).encode('utf-8'))
    sys.stdout.buffer.flush()
