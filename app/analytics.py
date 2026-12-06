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
    verdicts = Counter(r.judge_verdict for r in latest.values() if r.judge_verdict)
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
                   'avoided': sum(1 for r in runs if r.route_reason == 'local_sufficient')},
        'judge': {'pass': verdicts.get('pass', 0), 'hold': verdicts.get('hold', 0),
                  'by_check': [{'code': code, 'failed': n} for code, n in
                               sorted(failed_checks.items(), key=lambda item: (-item[1], item[0]))]},
        'corrections': {'total': len(corrections), 'documents': len(per_doc),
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
               'kind_local', 'kind_reader', 'kind_staff', 'wrong_stages']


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
               'wrong_stages': ' '.join(c.wrong_stages or [])}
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


def learning_report(db) -> dict:
    """The anonymised report: counts and rates only. No document ids, names, ID numbers, issuers,
    file names, text or notes."""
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
    }


def report_markdown(report: dict) -> str:
    t = report['totals']
    lines = ['# Tik wet test: learning report', '',
             f"Generated {report['generated_at']}. Anonymised: counts and rates only; no document ids, "
             'names, ID numbers, issuers, file names, text or staff notes.', '',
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
        lines.append(f"| {row['kind']} | {row['documents']} | {row['missed_or_wrong']} | {row['miss_rate']} |")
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
