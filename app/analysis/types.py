"""Shared types for local document analysis. Do not edit without updating docs/plan/V0_2_SPEC.md."""
from dataclasses import dataclass, field, asdict
import re
import unicodedata

ENGINE_VERSION = '0.2.0'

_MARKS = re.compile('[֑-ׇ‎‏‪-‮⁦-⁩]')
_PUNCT = str.maketrans({'״': '"', '”': '"', '“': '"', '׳': "'", '’': "'", '‘': "'",
                        '־': '-', '–': '-', '—': '-'})


def normalize(text: str) -> str:
    """Lower-case, strip niqqud and direction marks, unify quotes and dashes, collapse whitespace."""
    text = unicodedata.normalize('NFKC', text or '')
    text = _MARKS.sub('', text).translate(_PUNCT).lower()
    return re.sub(r'\s+', ' ', text).strip()


@dataclass
class PageText:
    number: int            # 1-based
    text: str              # logical-order text; '' when the page could not be read
    source: str            # 'pdf_text' | 'ocr' | 'none'


@dataclass
class IdentifierHit:
    value: str             # 9 digits, zero-padded
    page: int
    context: str           # 'person_id' | 'deductions_file' | 'company' | 'unknown'
    checksum_valid: bool
    snippet: str = ''      # at most 80 characters around the hit


@dataclass
class FieldHit:
    label: str
    value: str | None
    page: int
    evidence: str          # at most 200 characters
    source_code: str | None = None


@dataclass
class LocalAnalysis:
    engine: str = 'local'
    engine_version: str = ENGINE_VERSION
    pages: list[PageText] = field(default_factory=list)   # in memory only; never persisted
    kind: str | None = None                               # a key of contracts.KINDS, or None
    kind_score: float = 0.0                               # 0..1
    kind_evidence: list[str] = field(default_factory=list)
    year: int | None = None
    year_evidence: str = ''
    identifiers: list[IdentifierHit] = field(default_factory=list)
    issuer: str | None = None
    fields: list[FieldHit] = field(default_factory=list)
    declared_pages: int | None = None                     # from "page X of Y" markers
    ocr_used: bool = False
    warnings: list[str] = field(default_factory=list)

    def readable_pages(self) -> list[int]:
        return [p.number for p in self.pages if p.text.strip()]

    def contains(self, phrase: str) -> bool:
        needle = normalize(phrase)
        return bool(needle) and any(needle in normalize(p.text) for p in self.pages)

    def summary(self) -> dict:
        """JSON-safe facts for storage. Page text is deliberately left out."""
        return {
            'engine': self.engine, 'engine_version': self.engine_version,
            'kind': self.kind, 'kind_score': round(self.kind_score, 3),
            'kind_evidence': self.kind_evidence[:6],
            'year': self.year, 'year_evidence': self.year_evidence[:120],
            'identifiers': [asdict(i) for i in self.identifiers[:20]],
            'issuer': self.issuer, 'declared_pages': self.declared_pages,
            'readable_pages': self.readable_pages(), 'ocr_used': self.ocr_used,
            'text_sources': sorted({p.source for p in self.pages}),
            'warnings': self.warnings[:10],
        }
