"""Wet-test measurements (spec v0.3 section 6): the summary, the drill-down list, the CSV export
and the anonymised learning report.

Everything here reads `pipeline_runs` and `corrections` (codes, numbers, booleans) and, for the
document list, a document's id, arrival time and channel. Nothing reads document text, names,
issuers, ID numbers, file names or staff notes. The learning report goes further and carries
no document ids either: only counts and rates per catalog kind, check and category.
"""
import csv
import io
import json
import math
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

from sqlalchemy import func, select

from .contracts import KINDS
from .corrections import CATEGORIES, worst
from .db import Correction, Document, PipelineRun
from .pipeline import READER_NOT_SENT

# Reader outcomes where nothing was sent (pipeline.READER_NOT_SENT: paused, skipped_*); no
# outcome at all means the gate did not allow a call.
READER_NOT_CALLED = {'', 'none'} | set(READER_NOT_SENT)
WRONG = {'wrong_kind', 'wrong_year', 'wrong_owner', 'wrong_line', 'should_not_file', 'other'}
FILTERS = ('failed', 'held', 'corrected', 'reader_used')


# --- time window ------------------------------------------------------------------------------

def _within(column, low, high):
    clauses = []
    if low is not None:
        clauses.append(column >= low)
    if high is not None:
        clauses.append(column < high)
    return clauses


def _runs(db, low=None, high=None):
    return list(db.scalars(select(PipelineRun).where(*_within(PipelineRun.started_at, low, high))
                           .order_by(PipelineRun.started_at, PipelineRun.attempt, PipelineRun.id)))


def _corrections(db, low=None, high=None):
    return list(db.scalars(select(Correction).where(*_within(Correction.at, low, high))
                           .order_by(Correction.at, Correction.id)))


def _latest(runs):
    """The last run of each document (runs are in time order)."""
    latest = {}
    for run in runs:
        latest[run.document_id] = run
    return latest


# --- small helpers ----------------------------------------------------------------------------

def _failed(run) -> bool:
    return bool(run.error_stage or run.error_type)


def _held(run) -> bool:
    return not run.filed and not _failed(run)


def _reader_called(run) -> bool:
    return (run.reader_outcome or '') not in READER_NOT_CALLED


def _duration_ms(run):
    if run.finished_at is not None and run.started_at is not None and run.finished_at >= run.started_at:
        return (run.finished_at - run.started_at) * 1000
    stages = run.stage_ms if isinstance(run.stage_ms, dict) else {}
    values = [v for v in stages.values() if isinstance(v, (int, float))]
    return float(sum(values)) if values else None


def _percentile(values, share):
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(share * len(ordered)))
    return round(ordered[rank - 1])


def _checks(run):
    checks = run.judge_checks if isinstance(run.judge_checks, list) else []
    return [c for c in checks if isinstance(c, dict) and c.get('code')]


def _ranked(counter, key='code'):
    return [{key: k, 'count': v} for k, v in sorted(counter.items(), key=lambda item: (-item[1], str(item[0])))]


def _judged(run) -> bool:
    from .judge import HOLD_CODES
    return bool(run.filed) or run.decision_code in set(HOLD_CODES.values()) | {'model_disagrees'}


def _partner_documents(corrections) -> int:
    return len({row.document_id for row in corrections if getattr(row, 'partner_suspected', False)})


def _per_document(corrections):
    """document id -> (worst category, the kind staff chose last)."""
    grouped = defaultdict(list)
    for row in corrections:
        grouped[row.document_id].append(row)
    out = {}
    for document_id, rows in grouped.items():
        kind = next((r.kind_staff for r in reversed(rows) if r.kind_staff), None)
        out[document_id] = (worst(r.category for r in rows), kind)
    return out


# --- when can `fallback` be switched on for a kind -------------------------------------------

# Evidence needed before a kind is a `fallback` candidate: with no caught difference in n checked
# calls, the "rule of three" puts the miss rate below 3/n with about 95% confidence; 30 calls
# keep that bound at 10%. A single caught difference or staff correction disqualifies the kind.
FALLBACK_MIN_CALLS = 30


def _sufficient(run):
    """`local.sufficient` as the pipeline recorded it: True, False, or None (fixture hit, or a
    row written before v0.3 recorded it)."""
    local = run.local if isinstance(run.local, dict) else {}
    value = local.get('sufficient')
    return value if isinstance(value, bool) else None


def fallback_evidence(runs, per_doc) -> list[dict]:
    """Per local kind, for calls made while the local reading was already `sufficient` (the calls
    `fallback` would not make): how many only confirmed the local reading (the tokens a switch to
    `fallback` would save) against how many caught a difference, plus documents staff corrected
    after such a confirmation (both readings wrong). Codes and counts only."""
    kinds = defaultdict(Counter)
    confirmed_docs = defaultdict(set)
    for run in runs:
        if not _reader_called(run):
            continue
        k = _kind((run.local if isinstance(run.local, dict) else {}).get('kind'))
        sufficient = _sufficient(run)
        if sufficient is None:
            kinds[k]['unknown'] += 1
            continue
        if not sufficient:
            kinds[k]['needed'] += 1
            continue
        tokens = (run.tokens_in or 0) + (run.tokens_out or 0)
        kinds[k]['sufficient_calls'] += 1
        kinds[k]['sufficient_tokens'] += tokens
        if run.reader_outcome != 'ok':
            kinds[k]['no_answer'] += 1
            continue
        agree = next((c.get('ok') for c in _checks(run) if c['code'] == 'reader_agrees'), None)
        if agree is False or run.decision_code in ('model_disagrees', 'model_kind', 'model_owner'):
            kinds[k]['caught_difference'] += 1
        else:
            kinds[k]['confirmed'] += 1
            kinds[k]['confirmed_tokens'] += tokens
            confirmed_docs[k].add(run.document_id)
    out = []
    for k, c in kinds.items():
        staff_wrong = sum(1 for d in confirmed_docs[k] if per_doc.get(d, (None, None))[0] in WRONG)
        checked = c['confirmed'] + c['caught_difference']
        clean = c['caught_difference'] == 0 and staff_wrong == 0
        out.append({'kind': k, 'label': KINDS.get(k, ''),
                    'sufficient_calls': c['sufficient_calls'], 'confirmed': c['confirmed'],
                    'caught_difference': c['caught_difference'], 'no_answer': c['no_answer'],
                    'staff_wrong_after_confirm': staff_wrong,
                    'confirmed_tokens': c['confirmed_tokens'], 'sufficient_tokens': c['sufficient_tokens'],
                    'needed_calls': c['needed'], 'unknown_calls': c['unknown'],
                    'miss_rate_upper_bound': round(3 / checked, 3) if clean and checked else None,
                    'fallback_candidate': bool(clean and k not in ('none', 'other') and checked >= FALLBACK_MIN_CALLS)})
    out.sort(key=lambda item: (-item['sufficient_calls'], -item['needed_calls'], item['kind']))
    return out


# --- summary ----------------------------------------------------------------------------------

def summary(db, low=None, high=None) -> dict:
    """`low` and `high` are Unix seconds; the window is [low, high), either end open when None."""
    runs = _runs(db, low, high)
    latest = _latest(runs)
    corrections = _corrections(db, low, high)
    document_count = db.scalar(select(func.count(Document.id)).where(*_within(Document.created_at, low, high)))
    # Documents with no run row at all: received before v0.3 (an upgraded database) or still queued.
    not_measured = db.scalar(select(func.count(Document.id)).where(
        *_within(Document.created_at, low, high),
        ~select(PipelineRun.id).where(PipelineRun.document_id == Document.id).exists()))

    by_decision = Counter((r.decision_code or 'none') for r in latest.values())
    by_error = Counter((r.error_stage or 'unknown', r.error_type or 'unknown') for r in runs if _failed(r))
    called = [r for r in runs if _reader_called(r)]
    # W16: a verdict counts only where a filing was proposed: it was filed (with a hold recorded
    # when enforcement was off) or stopped by a judge hold. A flyer's sealed `hold` is not a hold.
    verdicts = Counter(r.judge_verdict for r in latest.values() if r.judge_verdict and _judged(r))
    failed_checks = Counter()
    for run in latest.values():
        for check in _checks(run):
            # ok is None when a check did not apply (no owner, no declared page count...): not a failure.
            failed_checks[check['code']] += 1 if check.get('ok') is False else 0
    per_doc = _per_document(corrections)
    by_kind = defaultdict(lambda: [0, 0])
    for category, kind in per_doc.values():
        if kind:
            by_kind[kind][0] += 1
            by_kind[kind][1] += 1 if category in WRONG else 0
    durations = [d for d in (_duration_ms(r) for r in runs) if d is not None]
    return {
        'documents': document_count,
        'not_measured': not_measured,
        'auto_filed': sum(1 for r in latest.values() if r.filed),
        'held': sum(1 for r in latest.values() if _held(r)),
        'failed': sum(1 for r in latest.values() if _failed(r)),
        'by_decision': _ranked(by_decision),
        'by_error': [{'stage': s, 'type': t, 'count': n}
                     for (s, t), n in sorted(by_error.items(), key=lambda item: (-item[1], item[0]))],
        'reader': {'calls': len(called),
                   'by_outcome': _ranked(Counter(r.reader_outcome for r in runs if r.reader_outcome), 'outcome'),
                   'tokens_in': sum(r.tokens_in or 0 for r in runs),
                   'tokens_out': sum(r.tokens_out or 0 for r in runs),
                   'avoided': sum(1 for r in runs if r.route_reason == 'local_sufficient'),
                   'fallback_by_kind': fallback_evidence(runs, per_doc),
                   'fallback_min_calls': FALLBACK_MIN_CALLS},
        'judge': {'pass': verdicts.get('pass', 0), 'hold': verdicts.get('hold', 0),
                  'by_check': [{'code': code, 'failed': n} for code, n in
                               sorted(failed_checks.items(), key=lambda item: (-item[1], item[0]))]},
        'corrections': {'total': len(corrections), 'documents': len(per_doc),
                        'partner_suspected': _partner_documents(corrections),
                        'by_category': _ranked(Counter(cat for cat, _ in per_doc.values()), 'category'),
                        'by_kind': [{'kind': k, 'total': v[0], 'wrong': v[1]}
                                    for k, v in sorted(by_kind.items(), key=lambda item: (-item[1][1], item[0]))]},
        'timings': {'p50_ms': _percentile(durations, 0.5), 'p95_ms': _percentile(durations, 0.95)},
    }


# --- drill-down -------------------------------------------------------------------------------

def documents(db, which, limit=50, cursor=None) -> dict:
    """Rows for one filter, newest document first. `cursor` is the offset given by the last page."""
    runs = _runs(db)
    latest = _latest(runs)
    per_doc = _per_document(_corrections(db))
    reader_docs = {r.document_id for r in runs if _reader_called(r)}
    if which == 'failed':
        ids = {d for d, r in latest.items() if _failed(r)}
    elif which == 'held':
        ids = {d for d, r in latest.items() if _held(r)}
    elif which == 'corrected':
        ids = {d for d, (category, _) in per_doc.items() if category != 'none'}
    else:
        ids = reader_docs
    rows = []
    if ids:
        docs = db.execute(select(Document.id, Document.created_at, Document.channel)
                          .where(Document.id.in_(ids))).all()
        for document_id, created_at, channel in sorted(docs, key=lambda d: (-(d[1] or 0), d[0])):
            run = latest.get(document_id)
            rows.append({'document_id': document_id, 'received_at': created_at, 'channel': channel or '',
                         'decision_code': run.decision_code if run else None,
                         'judge_verdict': (run.judge_verdict or None) if run else None,
                         'reader_outcome': (run.reader_outcome or None) if run else None,
                         'category': per_doc.get(document_id, (None, None))[0]})
    offset = int(cursor or 0)
    page = rows[offset:offset + limit]
    following = offset + limit
    return {'items': page, 'total': len(rows), 'next_cursor': str(following) if following < len(rows) else None}


# --- CSV --------------------------------------------------------------------------------------

CSV_COLUMNS = ['record', 'document_id', 'at', 'attempt', 'channel', 'route_allowed', 'route_reason',
               'reader_outcome', 'reader_model', 'tokens_in', 'tokens_out', 'judge_verdict', 'failed_checks',
               'decision_code', 'filed', 'error_stage', 'error_type', 'duration_ms', 'local_kind',
               'action', 'prior', 'category', 'kind_equal', 'year_equal', 'owner_equal', 'line_equal',
               'kind_local', 'kind_reader', 'kind_staff', 'wrong_stages', 'partner_suspected']


def _cell(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    text = str(value)
    # No spreadsheet formulas, whatever a code turns out to contain.
    return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


def export_csv(db) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for run in _runs(db):
        local = run.local if isinstance(run.local, dict) else {}
        row = {'record': 'run', 'document_id': run.document_id, 'at': run.started_at, 'attempt': run.attempt,
               'channel': run.channel, 'route_allowed': run.route_allowed, 'route_reason': run.route_reason,
               'reader_outcome': run.reader_outcome, 'reader_model': run.reader_model,
               'tokens_in': run.tokens_in, 'tokens_out': run.tokens_out, 'judge_verdict': run.judge_verdict,
               'failed_checks': ' '.join(c['code'] for c in _checks(run) if c.get('ok') is False),
               'decision_code': run.decision_code, 'filed': run.filed, 'error_stage': run.error_stage,
               'error_type': run.error_type, 'duration_ms': _duration_ms(run),
               'local_kind': local.get('kind') if local.get('kind') in KINDS else None}
        writer.writerow([_cell(row.get(c)) for c in CSV_COLUMNS])
    for c in _corrections(db):
        row = {'record': 'correction', 'document_id': c.document_id, 'at': c.at, 'action': c.action,
               'prior': c.prior, 'category': c.category, 'kind_equal': c.kind_equal, 'year_equal': c.year_equal,
               'owner_equal': c.owner_equal, 'line_equal': c.line_equal, 'kind_local': c.kind_local,
               'kind_reader': c.kind_reader, 'kind_staff': c.kind_staff,
               'wrong_stages': ' '.join(c.wrong_stages or []), 'partner_suspected': c.partner_suspected}
        writer.writerow([_cell(row.get(col)) for col in CSV_COLUMNS])
    return out.getvalue()


# --- learning report --------------------------------------------------------------------------

def _kind(value):
    """Only catalog kind codes leave the server in the report; anything else is 'other'."""
    if value is None or value == '':
        return 'none'
    return value if value in KINDS else 'other'


def _rate(part, whole):
    return round(part / whole, 3) if whole else None


SMALL = '<3'


def _small(value):
    """A per-kind count of 1 or 2 becomes "<3": in a small office one document of a rare kind
    (a maternity or reserve-duty certificate) can point to one person (verification 6, W9)."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 3:
        return SMALL
    return value


def _suppress_row(row, counts, rates=(), dicts=()):
    """Replace small counts in one per-kind row. A rate is dropped (None) when its row's counts
    were suppressed, because the rate would give the count back."""
    out = dict(row)
    touched = False
    for key in counts:
        if key in out:
            new = _small(out[key])
            touched = touched or new != out[key]
            out[key] = new
    for key in dicts:
        if isinstance(out.get(key), dict):
            out[key] = {k: _small(v) for k, v in out[key].items()}
    for key in rates:
        if key in out and touched:
            out[key] = None
    return out


def _hide_tokens(row, keys, calls):
    out = dict(row)
    few = not isinstance(calls.get(row.get('kind'), 0), int) or calls.get(row.get('kind'), 0) < 3
    for key in keys:
        if isinstance(out.get(key), int):
            out[key] = SMALL if few else int(round(out[key], -3))
    return out


def suppress_small_cells(report: dict) -> dict:
    """The report as it may leave the server: every per-kind count below 3 written as "<3".
    Totals, per-check and per-category counts (not tied to a kind) stay exact."""
    r = dict(report)
    r['per_kind'] = [_suppress_row(x, ('documents', 'auto_filed', 'held', 'failed', 'corrected', 'wrong'),
                                   ('auto_rate', 'wrong_rate'), ('waited_because',)) for x in r['per_kind']]
    r['kind_confusion'] = [_suppress_row(x, ('count',)) for x in r['kind_confusion']]
    r['local_misses'] = [_suppress_row(x, ('count',)) for x in r['local_misses']]
    r['highest_miss_rate_kinds'] = [_suppress_row(x, ('documents', 'missed_or_wrong'), ('miss_rate',))
                                    for x in r['highest_miss_rate_kinds']]
    r['rules_to_write'] = [_suppress_row(x, ('local_missed', 'staff_wrong', 'reader_confirmed', 'score'), (),
                                         ('wrong_stages', 'waited_because')) for x in r['rules_to_write']]
    r['reader'] = {**r['reader'], 'by_kind': [_suppress_row(x, ('calls', 'confirmed', 'changed'))
                                              for x in r['reader']['by_kind']]}
    r['reader_only_confirmed'] = {**r['reader_only_confirmed'],
                                  'by_kind': [_suppress_row(x, ('calls',)) for x in r['reader_only_confirmed']['by_kind']]}
    r['fallback_readiness'] = {**r['fallback_readiness'], 'by_kind': [
        _suppress_row(x, ('sufficient_calls', 'confirmed', 'caught_difference', 'no_answer',
                          'staff_wrong_after_confirm', 'needed_calls', 'unknown_calls'), ('miss_rate_upper_bound',))
        for x in r['fallback_readiness']['by_kind']]}
    # W18: a per-kind token total can reveal one call; shown only from 3 calls, rounded to 1,000.
    calls = {x['kind']: x.get('calls', 0) for x in report['reader']['by_kind']}
    hide = lambda rows, keys: [_hide_tokens(x, keys, calls) for x in rows]  # noqa: E731
    r['reader'] = {**r['reader'], 'by_kind': hide(r['reader']['by_kind'], ('tokens',))}
    r['rules_to_write'] = hide(r['rules_to_write'], ('reader_tokens',))
    r['fallback_readiness'] = {**r['fallback_readiness'], 'by_kind': hide(
        r['fallback_readiness']['by_kind'], ('sufficient_tokens', 'confirmed_tokens'))}
    r['small_cells'] = ('per-kind counts below 3 are written as "<3"; rates of such rows are left out; '
                        'per-kind token totals are shown only from 3 reader calls, rounded to 1,000')
    return r


def learning_report(db) -> dict:
    """The anonymised report as it leaves the server: counts and rates only, per-kind counts below
    3 written as "<3". No document ids, names, ID numbers, issuers, file names, text or notes."""
    return suppress_small_cells(learning_report_exact(db))


def learning_report_exact(db) -> dict:
    """The same report with exact counts, for use on the server only."""
    runs = _runs(db)
    latest = _latest(runs)
    corrections = _corrections(db)
    per_doc = _per_document(corrections)

    kinds = defaultdict(lambda: Counter())
    waited = defaultdict(Counter)
    for document_id, run in latest.items():
        local = run.local if isinstance(run.local, dict) else {}
        k = _kind(local.get('kind'))
        if _held(run) and run.decision_code:
            waited[k][str(run.decision_code)[:40]] += 1
        kinds[k]['documents'] += 1
        kinds[k]['auto_filed'] += 1 if run.filed else 0
        kinds[k]['held'] += 1 if _held(run) else 0
        kinds[k]['failed'] += 1 if _failed(run) else 0
        category = per_doc.get(document_id, (None, None))[0]
        if category is not None:
            kinds[k]['corrected'] += 1
            kinds[k]['wrong'] += 1 if category in WRONG else 0
    per_kind = [{'kind': k, 'documents': c['documents'], 'auto_filed': c['auto_filed'], 'held': c['held'],
                 'failed': c['failed'], 'corrected': c['corrected'], 'wrong': c['wrong'],
                 'auto_rate': _rate(c['auto_filed'], c['documents']), 'wrong_rate': _rate(c['wrong'], c['documents']),
                 'waited_because': dict(waited[k].most_common(3))}
                for k, c in sorted(kinds.items(), key=lambda item: (-item[1]['documents'], item[0]))]

    checks = defaultdict(lambda: [0, 0])
    for run in latest.values():
        for check in _checks(run):
            code = str(check['code'])[:60]
            if check.get('ok') is None:
                continue                # did not apply to this document
            checks[code][0] += 1
            checks[code][1] += 1 if check.get('ok') is False else 0
    per_check = [{'code': code, 'evaluated': n, 'failed': f, 'fail_rate': _rate(f, n)}
                 for code, (n, f) in sorted(checks.items(), key=lambda item: (-item[1][1], item[0]))]

    confusion = Counter()
    for row in corrections:
        if row.kind_staff:
            confusion[(_kind(row.kind_local), _kind(row.kind_reader), _kind(row.kind_staff))] += 1
    stages = defaultdict(Counter)
    for row in corrections:
        if row.category == 'none':
            continue
        for stage in (row.wrong_stages or ['unknown']):
            stages[row.category][str(stage)[:30]] += 1

    # Reader calls that only confirmed the local reading: tokens a rule could save. A call
    # "only confirmed" when it answered, the judge's model check agreed (`reader_agrees` ok; rows
    # without that check fall back to: the local kind, year and owner were all found), and the
    # decision was not one the reply caused (model_*).
    confirm = Counter()
    reader_kinds = Counter()
    asked_because = Counter()          # the failed deterministic check that let the call happen
    confirmed_because = Counter()
    reader_per_kind = defaultdict(Counter)
    disagreement_codes = {'model_disagrees', 'model_kind', 'model_owner'}
    for run in runs:
        local = run.local if isinstance(run.local, dict) else {}
        k = _kind(local.get('kind'))
        failed_checks = [str(c['code'])[:60] for c in _checks(run) if c.get('ok') is False and c['code'] != 'reader_agrees']
        if _reader_called(run):
            reader_per_kind[k]['calls'] += 1
            reader_per_kind[k]['tokens'] += (run.tokens_in or 0) + (run.tokens_out or 0)
            for code in failed_checks or ['none']:
                asked_because[code] += 1
        if not _reader_called(run) or run.reader_outcome != 'ok':
            continue
        agree = next((c.get('ok') for c in _checks(run) if c['code'] == 'reader_agrees'), None)
        if agree is None:
            agree = bool(local.get('kind')) and bool(local.get('year')) and bool(local.get('owner_found'))
        changed = run.decision_code in disagreement_codes
        if agree and not changed:
            confirm['calls'] += 1
            confirm['tokens_in'] += run.tokens_in or 0
            confirm['tokens_out'] += run.tokens_out or 0
            reader_kinds[k] += 1
            reader_per_kind[k]['confirmed'] += 1
            for code in failed_checks or ['none']:
                confirmed_because[code] += 1
        else:
            reader_per_kind[k]['changed'] += 1
    calls_ok = sum(1 for r in runs if _reader_called(r) and r.reader_outcome == 'ok')

    # What the local reader missed, as staff filed it: the staff kind against the local kind.
    local_misses = Counter()
    for row in corrections:
        if row.kind_staff and _kind(row.kind_staff) != _kind(row.kind_local):
            local_misses[(_kind(row.kind_staff), _kind(row.kind_local))] += 1

    # Where a new deterministic rule would help most, per catalog kind: documents the local
    # reading missed or got wrong (staff corrections), plus reader calls that only confirmed it.
    rule = defaultdict(Counter)
    for (staff_kind, _), n in local_misses.items():
        rule[staff_kind]['local_missed'] += n
    for category, kind in per_doc.values():
        if kind and category in WRONG:
            rule[_kind(kind)]['staff_wrong'] += 1
    for document_id, run in latest.items():
        category = per_doc.get(document_id, (None, None))[0]
        local = run.local if isinstance(run.local, dict) else {}
        if category in WRONG and not per_doc[document_id][1]:
            rule[_kind(local.get('kind'))]['staff_wrong'] += 1
    wrong_stage_per_kind = defaultdict(Counter)
    for row in corrections:
        if row.category in WRONG:
            for stage in (row.wrong_stages or ['unknown']):
                wrong_stage_per_kind[_kind(row.kind_staff or row.kind_local)][str(stage)[:30]] += 1
    for k, c in reader_per_kind.items():
        rule[k]['reader_confirmed'] += c['confirmed']
        rule[k]['reader_tokens'] += c['tokens']
    rules_to_write = [{'kind': k, 'label': KINDS.get(k, ''), 'local_missed': c['local_missed'],
                       'staff_wrong': c['staff_wrong'], 'reader_confirmed': c['reader_confirmed'],
                       'reader_tokens': c['reader_tokens'],
                       'wrong_stages': dict(sorted(wrong_stage_per_kind[k].items())),
                       'waited_because': dict(waited[k].most_common(3)),
                       'score': c['local_missed'] + c['staff_wrong'] + c['reader_confirmed']}
                      for k, c in rule.items() if k != 'none'
                      and (c['local_missed'] or c['staff_wrong'] or c['reader_confirmed'])]
    rules_to_write.sort(key=lambda item: (-item['score'], -item['reader_tokens'], item['kind']))

    staff_kinds = defaultdict(lambda: [0, 0])
    for category, kind in per_doc.values():
        if kind:
            staff_kinds[_kind(kind)][0] += 1
            staff_kinds[_kind(kind)][1] += 1 if category in WRONG or category == 'missed' else 0
    misses = [{'kind': k, 'label': KINDS.get(k, ''), 'documents': n, 'missed_or_wrong': m, 'miss_rate': _rate(m, n)}
              for k, (n, m) in staff_kinds.items()]
    misses.sort(key=lambda item: (-(item['miss_rate'] or 0), -item['documents'], item['kind']))

    return {
        'generated_at': datetime.fromtimestamp(time.time(), timezone.utc).strftime('%Y-%m-%dT%H:%MZ'),
        'totals': {'documents': len(latest), 'runs': len(runs),
                   'auto_filed': sum(1 for r in latest.values() if r.filed),
                   'held': sum(1 for r in latest.values() if _held(r)),
                   'failed': sum(1 for r in latest.values() if _failed(r)),
                   'corrections': len(corrections), 'corrected_documents': len(per_doc)},
        'per_kind': per_kind,
        'per_check': per_check,
        'corrections_by_category': {c: sum(1 for cat, _ in per_doc.values() if cat == c) for c in CATEGORIES},
        # Filed by staff under a client with no partner entered, the document's person ID unknown:
        # probably a partner not yet entered on a couple's file (documents).
        'partner_not_entered': _partner_documents(corrections),
        'kind_confusion': [{'local': a, 'reader': b, 'staff': c, 'count': n}
                           for (a, b, c), n in sorted(confusion.items(), key=lambda item: (-item[1], item[0]))],
        'wrong_stage_by_category': {cat: dict(sorted(c.items())) for cat, c in sorted(stages.items())},
        'reader_only_confirmed': {'calls': confirm['calls'], 'of_successful_calls': calls_ok,
                                  'tokens_in': confirm['tokens_in'], 'tokens_out': confirm['tokens_out'],
                                  'by_kind': [{'kind': k, 'calls': n} for k, n in reader_kinds.most_common()]},
        'highest_miss_rate_kinds': misses[:10],
        'reader': {'calls': sum(1 for r in runs if _reader_called(r)),
                   'not_sent': sum(1 for r in runs if (r.reader_outcome or '') in READER_NOT_SENT),
                   'avoided_local_sufficient': sum(1 for r in runs if r.route_reason == 'local_sufficient'),
                   'by_route_reason': dict(sorted(Counter(str(r.route_reason)[:40] for r in runs
                                                          if r.route_reason).items())),
                   'by_outcome': dict(sorted(Counter(str(r.reader_outcome)[:40] for r in runs
                                                     if r.reader_outcome).items())),
                   'tokens_in': sum(r.tokens_in or 0 for r in runs),
                   'tokens_out': sum(r.tokens_out or 0 for r in runs),
                   'asked_because_check': dict(asked_because.most_common()),
                   'confirmed_because_check': dict(confirmed_because.most_common()),
                   'by_kind': [{'kind': k, 'calls': c['calls'], 'confirmed': c['confirmed'], 'changed': c['changed'],
                                'tokens': c['tokens']}
                               for k, c in sorted(reader_per_kind.items(), key=lambda item: (-item[1]['calls'], item[0]))]},
        'local_misses': [{'staff_kind': a, 'local_kind': b, 'count': n}
                         for (a, b), n in sorted(local_misses.items(), key=lambda item: (-item[1], item[0]))],
        'rules_to_write': rules_to_write[:10],
        'fallback_readiness': {'min_calls': FALLBACK_MIN_CALLS, 'by_kind': fallback_evidence(runs, per_doc)},
    }


def report_markdown(report: dict) -> str:
    t = report['totals']
    lines = ['# Tik wet test: learning report', '',
             f"Generated {report['generated_at']}. Anonymised: counts and rates only; no document ids, "
             'names, ID numbers, issuers, file names, text or staff notes. Per-kind counts below 3 are '
             'written as "<3" and the rates of those rows are left out ("-").', '',
             '## Totals', '',
             f"- Documents: {t['documents']} ({t['runs']} processing runs)",
             f"- Filed automatically: {t['auto_filed']}; waiting for staff: {t['held']}; failed: {t['failed']}",
             f"- Staff corrections: {t['corrections']} on {t['corrected_documents']} documents", '',
             '## Where to write the next rule', '',
             'Kinds ranked by: documents the local reading missed or got wrong (staff corrections) plus '
             'reader calls that only confirmed the local reading. Start at the top: write the rule in '
             '`app/analysis/`, prove it on a new synthetic sample in `fixtures/he/`, deploy, compare the '
             'next report.', '',
             'A wrong stage of `local` or `not_found` is the analyzer\'s (a reading rule); `owner` is the ID '
             'match or the client list; `filing` is the line choice; `reader` is the external reader.', '',
             '| kind | local missed | staff corrected (wrong) | which stage was wrong | reader only confirmed | '
             'reader tokens | why its documents waited |',
             '| --- | --- | --- | --- | --- | --- | --- |']
    def pairs(d):
        return ', '.join(f'{k} {v}' for k, v in d.items()) or '-'
    for row in report['rules_to_write']:
        lines.append(f"| {row['kind']} | {row['local_missed']} | {row['staff_wrong']} | {pairs(row['wrong_stages'])} | "
                     f"{row['reader_confirmed']} | {row['reader_tokens']} | {pairs(row['waited_because'])} |")
    if not report['rules_to_write']:
        lines.append('| - | 0 | 0 | - | 0 | 0 | - |')
    fr = report['fallback_readiness']
    lines += ['', '## When can `fallback` be switched on for a kind', '',
              'Calls made while the local reading was already sufficient (`local.sufficient`): in `fallback` '
              'they would not be made. "Only confirmed" calls are the tokens a switch would save; a caught '
              'difference is a filing `fallback` would have let through. A kind is a candidate only with no '
              f"caught difference, no staff correction after a confirmation, and at least {fr['min_calls']} "
              'checked calls (then the miss rate is below the bound shown, about 95% confidence). Switching is '
              'a deployment decision for the whole reader (`TIK_EXTERNAL_MODE`), not per kind yet.', '',
              '| kind | calls while sufficient | only confirmed | caught a difference | no answer | '
              'staff corrected after confirm | tokens saved by fallback | miss rate below | candidate | '
              'calls fallback also makes |',
              '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for row in fr['by_kind']:
        bound = row['miss_rate_upper_bound'] if row['miss_rate_upper_bound'] is not None else '-'
        lines.append(f"| {row['kind']} | {row['sufficient_calls']} | {row['confirmed']} | {row['caught_difference']} | "
                     f"{row['no_answer']} | {row['staff_wrong_after_confirm']} | {row['confirmed_tokens']} | {bound} | "
                     f"{'yes' if row['fallback_candidate'] else 'no'} | {row['needed_calls']} |")
    if not fr['by_kind']:
        lines.append('| - | 0 | 0 | 0 | 0 | 0 | 0 | - | no | 0 |')
    rd = report['reader']
    lines += ['', '## The external reader', '',
              f"- Calls: {rd['calls']}; not sent (paused or skipped before sending): {rd['not_sent']}; "
              f"not needed, the local reading was enough: {rd['avoided_local_sufficient']}",
              f"- Tokens in {rd['tokens_in']}, out {rd['tokens_out']}",
              '- Route reasons: ' + (', '.join(f'{k} {v}' for k, v in rd['by_route_reason'].items()) or '-'),
              '- Outcomes: ' + (', '.join(f'{k} {v}' for k, v in rd['by_outcome'].items()) or '-'),
              '- Asked because this local check failed: '
              + (', '.join(f'{k} {v}' for k, v in rd['asked_because_check'].items()) or '-'),
              '- ...and then only confirmed the local reading: '
              + (', '.join(f'{k} {v}' for k, v in rd['confirmed_because_check'].items()) or '-'), '',
              '| kind (local) | calls | only confirmed | changed or held | tokens |', '| --- | --- | --- | --- | --- |']
    for row in rd['by_kind']:
        lines.append(f"| {row['kind']} | {row['calls']} | {row['confirmed']} | {row['changed']} | {row['tokens']} |")
    lines += ['', '## What the local reading missed (kind staff chose, kind the server read)', '',
              '| staff kind | local kind | count |', '| --- | --- | --- |']
    for row in report['local_misses']:
        lines.append(f"| {row['staff_kind']} | {row['local_kind']} | {row['count']} |")
    lines += ['',
             '## Per kind (local reading)', '',
             '| kind | documents | auto-filed | held | failed | corrected | wrong | wrong rate | waited because |',
             '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for k in report['per_kind']:
        lines.append(f"| {k['kind']} | {k['documents']} | {k['auto_filed']} | {k['held']} | {k['failed']} | "
                     f"{k['corrected']} | {k['wrong']} | {k['wrong_rate'] if k['wrong_rate'] is not None else '-'} | "
                     f"{pairs(k['waited_because'])} |")
    lines += ['', '## Judge checks', '', '| check | evaluated | failed | fail rate |', '| --- | --- | --- | --- |']
    for c in report['per_check']:
        lines.append(f"| {c['code']} | {c['evaluated']} | {c['failed']} | {c['fail_rate']} |")
    lines += ['', '## Corrections by category (worst per document)', '']
    for category, n in report['corrections_by_category'].items():
        lines.append(f'- {category}: {n}')
    lines += ['', f"Probably a partner not yet entered on the client's file: {report.get('partner_not_entered', 0)} documents."]
    lines += ['', '## Which stage was wrong', '']
    for category, stages in report['wrong_stage_by_category'].items():
        lines.append(f"- {category}: " + ', '.join(f'{s} {n}' for s, n in stages.items()))
    lines += ['', '## Kind confusion (local, reader, staff)', '', '| local | reader | staff | count |',
              '| --- | --- | --- | --- |']
    for row in report['kind_confusion']:
        lines.append(f"| {row['local']} | {row['reader']} | {row['staff']} | {row['count']} |")
    r = report['reader_only_confirmed']
    lines += ['', '## Reader calls that only confirmed the local reading', '',
              f"{r['calls']} of {r['of_successful_calls']} successful calls; tokens in {r['tokens_in']}, "
              f"out {r['tokens_out']}. These are candidates for a deterministic rule.", '']
    for row in r['by_kind']:
        lines.append(f"- {row['kind']}: {row['calls']}")
    lines += ['', '## Kinds with the highest miss rate (as staff filed them)', '',
              '| kind | documents | missed or wrong | rate |', '| --- | --- | --- | --- |']
    for row in report['highest_miss_rate_kinds']:
        lines.append(f"| {row['kind']} | {row['documents']} | {row['missed_or_wrong']} | "
                     f"{row['miss_rate'] if row['miss_rate'] is not None else '-'} |")
    return '\n'.join(lines) + '\n'


def write_report(db, out_path) -> tuple[str, str]:
    """Write `<out>.json` and `<out>.md` (or learning-report.* inside a directory)."""
    from pathlib import Path
    out = Path(out_path)
    if out.is_dir() or str(out_path).endswith(('/', '\\')):
        out.mkdir(parents=True, exist_ok=True)
        base = out / 'learning-report'
    else:
        base = out.with_suffix('') if out.suffix in ('.json', '.md') else out
        base.parent.mkdir(parents=True, exist_ok=True)
    report = learning_report(db)
    json_path, md_path = base.with_name(base.name + '.json'), base.with_name(base.name + '.md')
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    md_path.write_text(report_markdown(report), encoding='utf-8')
    return str(json_path), str(md_path)
