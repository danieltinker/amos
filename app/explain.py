"""`python -m app.manage explain-document <id or prefix>` / `--last N`: what the system did with a
document, as codes only, safe to paste to the developer.

It prints only what is already stored, and only codes, numbers and booleans: the document's
status and explanation code, the local reading's summary (kind, year, counts of identifiers per
label context, never their values), every `pipeline_runs` row and every `corrections` row. Never a
name, ID number, issuer, file name, sender or any document text. Warnings are the analyzer's own
English codes, further limited to a safe character set.
"""
import json
import re

from sqlalchemy import select

SAFE = re.compile(r'[^a-z0-9 _:;.,()/+%=-]')
RUN_FIELDS = ('attempt', 'started_at', 'channel', 'local', 'route_allowed', 'route_reason', 'reader_outcome',
              'reader_model', 'tokens_in', 'tokens_out', 'judge_verdict', 'judge_checks', 'decision_code', 'filed',
              'error_stage', 'error_type', 'stage_ms')
CORRECTION_FIELDS = ('action', 'at', 'category', 'prior', 'kind_equal', 'year_equal', 'owner_equal', 'line_equal',
                     'kind_local', 'kind_reader', 'kind_staff')
CATALOG_CODE = re.compile(r'^[a-z0-9_]{1,40}$')


def _safe(text, limit=120) -> str:
    return SAFE.sub('', str(text).lower())[:limit]


def _code(value):
    """A catalog or decision code passes unchanged; anything else is not printed."""
    return value if value is None or isinstance(value, (bool, int, float)) or CATALOG_CODE.match(str(value)) else '?'


def _when(timestamp):
    import time
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(timestamp)) if timestamp else '-'


def summary(db, doc) -> dict:
    """The document's own stored facts, reduced to codes and counts."""
    from .identity import evidence
    analysis = doc.analysis or {}
    contexts = {}
    valid = 0
    for hit in analysis.get('identifiers') or []:
        contexts[_code(hit.get('context'))] = contexts.get(_code(hit.get('context')), 0) + 1
        valid += 1 if hit.get('checksum_valid') else 0
    return {
        'document': doc.id, 'status': _code(doc.status), 'explanation_code': _code(doc.explanation_code or None),
        'channel': _code(doc.channel or None), 'source': _code(doc.source or None), 'pages': doc.pages,
        'mime': _safe(doc.mime, 40), 'requirement_filed': bool(doc.requirement_id),
        'person_id_found': bool(evidence(db, analysis, doc.proposal)),
        'local': {'engine': _code(analysis.get('engine')), 'kind': _code(analysis.get('kind')),
                  'kind_score': analysis.get('kind_score'), 'year_found': bool(analysis.get('year')),
                  'identifiers_by_label': contexts, 'identifiers_valid_check_digit': valid,
                  'issuer_found': bool(analysis.get('issuer')), 'ocr_used': analysis.get('ocr_used'),
                  'readable_pages': analysis.get('readable_pages'),
                  'text_sources': [_code(s) for s in analysis.get('text_sources') or []],
                  'warnings': [_safe(w) for w in analysis.get('warnings') or []]},
        'route': {k: _code(v) for k, v in (analysis.get('route') or {}).items()},
        'external': {k: _code((analysis.get('external') or {}).get(k)) for k in ('called', 'ok', 'outcome')}
        if analysis.get('external') else None,
    }


def _run(row) -> dict:
    out = {}
    for name in RUN_FIELDS:
        value = getattr(row, name)
        if name == 'started_at':
            value = _when(value)
        elif name == 'local':
            value = {k: _code(v) for k, v in (value or {}).items()}
        elif name == 'judge_checks':
            value = [{k: _code(v) for k, v in check.items()} for check in value or []]
        elif name == 'stage_ms':
            value = {_code(k): v for k, v in (value or {}).items()}
        elif name == 'reader_model':
            value = _safe(value, 80) if value else None
        else:
            value = _code(value)
        out[name] = value
    return out


def _correction(row) -> dict:
    return {name: (_when(getattr(row, name)) if name == 'at' else _code(getattr(row, name)))
            for name in CORRECTION_FIELDS}


def explain(db, doc) -> dict:
    from .db import Correction, PipelineRun
    runs = db.scalars(select(PipelineRun).where(PipelineRun.document_id == doc.id).order_by(PipelineRun.started_at))
    corrections = db.scalars(select(Correction).where(Correction.document_id == doc.id).order_by(Correction.at))
    return summary(db, doc) | {'runs': [_run(r) for r in runs], 'corrections': [_correction(c) for c in corrections]}


def run(settings, document=None, last=None, out=print) -> int:
    from .db import Document, database
    _, factory = database(settings, migrate=False)
    with factory() as db:
        if last:
            docs = list(db.scalars(select(Document).order_by(Document.created_at.desc()).limit(max(1, int(last)))))
        else:
            prefix = (document or '').strip().lower()
            if not re.fullmatch(r'[0-9a-z_-]{4,64}', prefix):
                out('Give a document id, or at least its first 4 characters (letters and digits), or --last N.')
                return 2
            docs = list(db.scalars(select(Document).where(Document.id.startswith(prefix)).limit(6)))
            if len(docs) > 5:
                out('More than 5 documents start with that; give more characters.')
                return 2
        if not docs:
            out('No such document.')
            return 1
        for doc in docs:
            out(json.dumps(explain(db, doc), ensure_ascii=False, indent=1))
    return 0
