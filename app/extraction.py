"""Bounded extraction. No model tools and no writes from a model response."""
import json
from pathlib import Path
from .contracts import Proposal
# The external reader lives in app/claude_reader.py; re-exported here for existing imports.
from .claude_reader import ANTHROPIC_URL, ClaudeExtractor, ExternalResult, ReaderError  # noqa: F401

class FixtureExtractor:
    """Exact fixture hash lookup, visibly labelled; never pretends to OCR arbitrary files."""
    def __init__(self, root):
        path = Path(root) / 'fixtures' / 'manifest.json'
        self.items = json.loads(path.read_text()) if path.exists() else {}

    def extract(self, sha256, data, mime):
        item = next((x for x in self.items.values() if x['sha256']==sha256), None)
        return Proposal.model_validate(item['proposal']) if item else None

class NullExtractor:
    """Outside the test environment there are no fixtures: always 'not recognised'."""
    items = {}

    def extract(self, sha256, data, mime):
        return None


def extractor_for(settings, root):
    """Exact-hash fixtures exist only in the test environment (spec §0)."""
    if settings.is_test:
        return FixtureExtractor(root)
    return NullExtractor()


def external_from_settings(settings, transport=None):
    """The Claude adapter, or None unless every gate setting is present (spec §6.2 rule 1).

    Channel and classification rules are applied per document by `routing.decide_route`
    before this adapter is ever called.
    """
    if settings.external_extractor != 'claude':
        return None
    if not settings.anthropic_api_key or not settings.claude_model:
        return None
    if settings.provider_privacy_approved != 'yes':
        return None
    if not settings.external_channels:
        return None
    return ClaudeExtractor(settings.anthropic_api_key, settings.claude_model, privacy_approved=True,
                           transport=transport, timeout=settings.claude_timeout_seconds,
                           max_pages=settings.claude_max_pages)
