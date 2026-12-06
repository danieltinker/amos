"""The checked-in production bundle never carries the development mock (v0.3 screens included)."""
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / 'dist'

MOCK_MARKERS = (
    'tik-mock-db',          # the mock server's storage key
    'tik-mock-notes-v3',    # v0.3 mock staff notes
    'tik-mock-learning',    # v0.3 mock analytics switch
    'note-seed-',           # v0.3 seeded mock notes
    'synthetic sample',     # the mock transport's fake blob
)


def test_production_bundle_has_no_mock():
    bundle = (DIST / 'app.js').read_text(encoding='utf-8')
    for marker in MOCK_MARKERS:
        assert marker not in bundle, marker


def test_production_bundle_calls_the_v03_endpoints():
    bundle = (DIST / 'app.js').read_text(encoding='utf-8')
    for path in ('/analytics/summary', '/analytics/documents', '/analytics/export.csv', '/notes'):
        assert path in bundle, path
