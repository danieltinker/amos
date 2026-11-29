"""Container liveness probe: exit 0 when GET /api/health answers 200 on this container's own port.

Standard library only, so the image needs no curl. Liveness is deliberately shallow: a broken database
should show up as `GET /api/ready` returning 503 and in the logs, not as Docker restarting the web
process in a loop.
"""
import os
import sys
import urllib.request

port = os.getenv('PORT', '8000')
try:
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=4) as response:
        sys.exit(0 if response.status == 200 else 1)
except Exception:
    sys.exit(1)
