import copy
from contextlib import contextmanager
import re
from dataclasses import dataclass, field, replace
import hashlib
import logging
import time
import unicodedata
from pathlib import Path
from sqlalchemy import func, select, update, or_, and_
from fastapi import HTTPException
from . import analysis
from .config import debug_tracebacks
from . import malware
from .analysis.types import LocalAnalysis, normalize
from .contracts import KINDS, ExtractedField, Proposal
from .db import Document, Intake, Job, PipelineRun, Requirement, Case, Grant, Packet, audit, uid
from .filing import AUTO_OWNER_BASES, Facts, build_suggestion, prefer_reader_owner, find_slot, is_restricted, issuer_compatible, known_identifiers, resolve_owner, scope_for
from .routing import Route, decide_route
from . import judge
from .senders import resolve_sender
from .explanations import explain
from .identity import identity_against
from .storage import inspect, save_original, read_original

def touch_case(db, case_id):
    db.execute(update(Case).where(Case.id==case_id).values(version=Case.version+1))
    db.execute(update(Packet).where(Packet.case_id==case_id, Packet.status.in_(['prepared','approved']))
               .values(status='stale'))

# Defaults for the v0.2 columns, from the delivering authority (spec §3 backfill rules).
CHANNEL_FOR_SOURCE = {'portal': 'portal', 'office': 'paper', 'whatsapp': 'whatsapp', 'email': 'email'}
ENTRY_FOR_SOURCE = {'portal': 'portal', 'office': 'manual', 'whatsapp': 'test', 'email': 'connector'}
META_PREVIEW_LIMIT = 500


def _clean_meta(meta):
    meta = dict(meta or {})
    if 'body_preview' in meta:
        meta['body_preview'] = str(meta['body_preview'])[:META_PREVIEW_LIMIT]
    return meta


def safe_filename(raw: str) -> str:
    """The last path component, without control or invisible formatting characters (bidi
    overrides could disguise `fdp.exe` as `exe.pdf`), trimmed to 180 characters."""
    name = Path((raw or '').replace('\\', '/')).name
    name = ''.join(ch for ch in name if unicodedata.category(ch) not in ('Cc', 'Cf'))
    name = name.strip().lstrip('.')
    return name[:180] or 'document'


BLOCKING_FILED = ('review', 'needs_completion', 'approved')
BLOCKING_UNFILED = ('queued', 'needs_matching', 'restricted')


def _office_copy(db, sha, case_id):
    """The earlier copy that makes a staff or connector upload "already received" (principle D):
    one in the same case; else one filed, under review or approved; else an unfiled office or
    connector copy. A client's own unapproved portal upload and any dismissed document never block."""
    if case_id:
        same_case = db.scalar(select(Document).where(Document.sha256 == sha, Document.case_id == case_id))
        if same_case:
            return same_case
    candidates = list(db.scalars(select(Document).where(Document.sha256 == sha).order_by(Document.created_at)))
    for doc in candidates:
        if doc.requirement_id and doc.status in BLOCKING_FILED and (doc.source != 'portal' or doc.status == 'approved'):
            return doc
    for doc in candidates:
        if doc.source != 'portal' and doc.status in BLOCKING_UNFILED + BLOCKING_FILED:
            return doc
    return None


STORAGE_FULL_MESSAGE = 'אין מספיק מקום פנוי בשרת, ולכן שום דבר לא נשמר. ניסיון חוזר לא יעזור: האחראי על המערכת צריך לפנות מקום בשרת'


def ensure_free_space(settings):
    """Refuse new originals below TIK_MIN_FREE_MB (V17): 507 instead of a half-written store."""
    import shutil
    free_mb = shutil.disk_usage(settings.data_dir).free // (1024 * 1024)
    if free_mb < settings.min_free_mb:
        # Pressing retry cannot free a disk (round 4 follow-up): not retriable.
        raise HTTPException(507, {'code': 'storage_full', 'retriable': False,
                                  'message': STORAGE_FULL_MESSAGE})


def ingest(db, settings, *, data, filename, source, key, case_id, contact_id, actor,
           channel=None, entry=None, sender='', meta=None):
    existing_event = db.scalar(select(Intake).where(Intake.key==key))
    if existing_event:
        if existing_event.document_id:
            existing = db.get(Document, existing_event.document_id)
            expected_context={'case_id':case_id,'contact_id':contact_id,'sha256':hashlib.sha256(data).hexdigest()}
            if existing_event.payload != expected_context:
                raise HTTPException(409, 'מזהה ההעלאה כבר שימש לקובץ אחר')
            return existing, True
        raise HTTPException(409, 'אירוע זה כבר בטיפול')
    # Every channel passes here. The scan runs before our own parsers read the untrusted bytes:
    # a detection (or, outside test, a scanner that cannot answer) raises before the original is
    # parsed, stored or any row is written.
    malware.scan(data, settings)
    mime, pages = inspect(data, settings)
    ensure_free_space(settings)
    sha = save_original(data, settings)
    context={'case_id':case_id,'contact_id':contact_id,'sha256':sha}
    # Portal: deduplicate only within the authorised case, so a client learns nothing about other
    # clients' files. Every other source is staff or a connector: the same bytes stored anywhere
    # are a duplicate (V5), and staff are told where.
    if source == 'portal':
        same = db.scalar(select(Document).where(Document.sha256==sha, Document.case_id==case_id,
                        Document.contact_id==contact_id if case_id is None else True))
    else:
        same = _office_copy(db, sha, case_id)
    if not same and case_id is None and contact_id:
        allowed = select(Grant.case_id).where(Grant.contact_id==contact_id)
        matches = list(db.scalars(select(Document).where(Document.sha256==sha,Document.case_id.in_(allowed))))
        if len(matches)==1: same=matches[0]
    if same:
        db.add(Intake(key=key,document_id=same.id,source=source,status='duplicate',payload=context,
                      sender=sender or '',message_id=str((meta or {}).get('message_id',''))[:300]))
        audit(db, actor, 'duplicate_received', same.id, source=source)
        db.commit()
        return same, True
    name = safe_filename(filename)
    doc = Document(id=uid(),case_id=case_id,contact_id=contact_id,filename=name,sha256=sha,
                   mime=mime,byte_count=len(data),pages=pages,source=source,
                   channel=channel or CHANNEL_FOR_SOURCE.get(source, ''),
                   entry=entry or ENTRY_FOR_SOURCE.get(source, 'direct'),
                   sender=sender or '', meta=_clean_meta(meta))
    db.add(doc)
    db.flush()
    db.add(Intake(key=key,document_id=doc.id,source=source,status='stored',payload=context,
                  sender=sender or '',message_id=str((meta or {}).get('message_id',''))[:300]))
    db.add(Job(document_id=doc.id))
    if case_id: touch_case(db, case_id)
    audit(db, actor, 'document_stored', doc.id, source=source, pages=pages, channel=doc.channel, entry=doc.entry)
    db.commit()
    return doc, False



# ---------------------------------------------------------------- processing (spec §6.3)

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
LEASE_SECONDS = 180
# Only an identifier labelled as a personal ID (ת.ז, מספר זהות) with a valid check digit may
# suggest a new client: a bare 9-digit number (a policy or account number) must not.
PERSON_CONTEXTS = ('person_id',)


@dataclass
class Outcome:
    """Everything the processing step decided for one document, before it is written."""
    proposal: Proposal | None = None
    provider: str = 'none'
    owner_basis: str = 'none'
    owner_blocked: bool = False
    kind_blocked: bool = False      # the kind came only from the external model
    facts: Facts = field(default_factory=Facts)
    # Automatic filing is decided from the local reading alone: its proposal, its owner basis and
    # its facts. `proposal` (and `shown_facts`) may add the external reader's values for staff.
    filing: Proposal | None = None
    filing_basis: str = 'none'
    shown_facts: Facts | None = None
    disagreements: list = field(default_factory=list)   # [(what, local value, reader value)]
    # v0.3: the judge's deterministic checks, the fallback decision, the verdict, usage for the run row.
    local_checks: list = field(default_factory=list)
    sufficient: bool = False
    judgement: object = None
    run_local: dict = field(default_factory=dict)
    reader_model: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    analysis: dict = field(default_factory=dict)
    route: Route = field(default_factory=lambda: Route(False, 'not_evaluated'))
    external_called: bool = False


def default_analyzer(settings):
    """`analyze_isolated` in a child process for staging; inline for tests."""
    if settings.analysis_isolation == 'process':
        return analysis.analyze_isolated
    return analysis.analyze


def _claim(factory, now):
    """Claim one due job with a compare-and-set lease. Returns (job_id, doc_id) or None."""
    with factory() as db:
        eligible = or_(Job.status=='pending', and_(Job.status=='processing',Job.lease_until<now))
        exhausted=list(db.scalars(select(Job).where(eligible,Job.attempts>=MAX_ATTEMPTS).limit(20)))
        for item in exhausted:
            item.status='failed';item.error='Retry budget exhausted; original retained.'
            original=db.get(Document,item.document_id)
            original.status='needs_matching';explain(original,'retries_exhausted')
            # The attempts that ran out never reached their own run row (the worker stopped
            # mid-way): record the outcome so the document is not missing from the measurements.
            db.add(PipelineRun(document_id=original.id, attempt=item.attempts or MAX_ATTEMPTS, started_at=now,
                               finished_at=now, stage_ms={}, channel=original.channel or '', local={},
                               tokens_in=0, tokens_out=0, judge_checks=[], decision_code='retries_exhausted',
                               filed=False, error_stage='retries', error_type='RetriesExhausted'))
        if exhausted: db.commit()
        job = db.scalar(select(Job).where(eligible,Job.attempts<MAX_ATTEMPTS).limit(1))
        if not job: return None
        taken = db.execute(update(Job).where(Job.id==job.id,eligible).values(
                    status='processing',lease_until=now+LEASE_SECONDS,attempts=Job.attempts+1))
        if taken.rowcount != 1:
            db.rollback()
            return None
        db.commit()
        return job.id, job.document_id


MODEL_ID = re.compile(r'[^A-Za-z0-9._:-]')


# Stage names in `pipeline_runs.stage_ms` and `error_stage` ('start' before the first stage,
# 'record' while the row itself is written; the retry sweep uses 'retries').
RUN_STAGES = ('start', 'read_original', 'analyze', 'checks', 'route', 'reader', 'apply', 'record', 'retries')
# `pipeline_runs.reader_outcome`: the reader's error codes plus what `_call_external` records.
# NOT_SENT: outcomes where nothing left the server (no tokens, no call).
READER_OUTCOMES_OWN = ('ok', 'error', 'merge_failed', 'paused')
READER_NOT_SENT = ('paused', 'skipped_size', 'skipped_pages', 'skipped_type', 'skipped_encrypted')


class RunRecorder:
    """Collects one `pipeline_runs` row (v0.3 §4) while a document is processed: the stage in
    progress, each stage's milliseconds and, at the end, codes, numbers and booleans only."""

    def __init__(self, document_id, attempt=1):
        self.document_id = document_id
        self.attempt = attempt
        self.started_at = time.time()
        self.stage_ms = {}
        self.current = 'start'

    @contextmanager
    def stage(self, name):
        self.current = name
        started = time.monotonic()
        try:
            yield
        finally:
            self.stage_ms[name] = round((time.monotonic() - started) * 1000, 1)

    def row(self, doc=None, outcome=None, *, filed=False, decision_code=None, error=None) -> PipelineRun:
        external = ((outcome.analysis if outcome else {}) or {}).get('external') or {}
        judgement = outcome.judgement if outcome is not None else None
        model = outcome.reader_model if outcome is not None and external else None
        return PipelineRun(
            document_id=self.document_id, attempt=self.attempt, started_at=self.started_at,
            finished_at=time.time(), stage_ms=dict(self.stage_ms),
            channel=(doc.channel or '') if doc is not None else '',
            local=dict(outcome.run_local) if outcome is not None else {},
            route_allowed=outcome.route.external if outcome is not None and outcome.route.reason != 'not_evaluated' else None,
            route_reason=outcome.route.reason if outcome is not None and outcome.route.reason != 'not_evaluated' else None,
            reader_outcome=external.get('outcome'),
            reader_model=MODEL_ID.sub('', model)[:80] if model else None,
            tokens_in=int(outcome.tokens_in) if outcome is not None else 0,
            tokens_out=int(outcome.tokens_out) if outcome is not None else 0,
            judge_verdict=judgement.verdict if judgement is not None else None,
            judge_checks=judgement.as_list() if judgement is not None else [],
            decision_code=decision_code, filed=bool(filed),
            requirement_id=(doc.requirement_id if filed and doc is not None else None),
            error_stage=self.current if error is not None else None,
            error_type=type(error).__name__ if error is not None else None)


def process_job(factory, settings, extractor, analyzer=None, external=None):
    """Process one queued document. Returns False when there was nothing to do.

    Any exception leaves the original stored and the document in `needs_matching`. Every attempt,
    failed or not, leaves one `pipeline_runs` row.
    """
    claimed = _claim(factory, time.time())
    if not claimed:
        return False
    job_id, doc_id = claimed
    run = RunRecorder(doc_id)
    outcome = None
    channel_doc = None
    try:
        with factory() as db:
            # Per document, across jobs and reanalysis (W12).
            run.attempt = 1 + (db.scalar(select(func.count()).select_from(PipelineRun)
                                         .where(PipelineRun.document_id == doc_id)) or 0)
            doc = db.get(Document, doc_id)
            channel_doc = doc
            with run.stage('read_original'):
                data = read_original(doc, settings)
            outcome = _evaluate(db, settings, doc, data, extractor, analyzer, external, run)
            with run.stage('apply'):
                filed = _apply(db, settings, doc, outcome)
            run.current = 'record'
            db.add(run.row(doc, outcome, filed=filed, decision_code='filed' if filed else doc.explanation_code))
            db.get(Job, job_id).status = 'done'
            audit(db, 'worker', 'document_processed', doc.id, status=doc.status,
                  provider=outcome.provider,
                  engine=outcome.analysis.get('engine', 'none'),
                  engine_version=outcome.analysis.get('engine_version'),
                  route=outcome.route.as_dict(), owner_basis=outcome.owner_basis,
                  external_called=outcome.external_called)
            db.commit()
        return True
    except Exception as exc:
        # Never log document contents: the exception type is enough to find the cause.
        logger.warning('Processing failed for document %s (%s); original retained', doc_id, type(exc).__name__)
        logger.debug('Processing failure detail', exc_info=debug_tracebacks())
        with factory() as db:
            job = db.get(Job,job_id)
            job.status='failed'
            job.error='Processing failed; original retained. Review manually.'
            doc = db.get(Document,doc_id)
            doc.status='needs_matching'
            explain(doc, 'processing_failed')
            doc.version += 1
            db.add(run.row(doc if channel_doc is not None else None, outcome,
                           decision_code='processing_failed', error=exc))
            db.commit()
        return True


def _evaluate(db, settings, doc, data, extractor, analyzer, external, run=None) -> Outcome:
    """Steps 2–4 of §6.3: fixture lookup, local analysis, owner, judge's local checks, gate,
    external call."""
    run = run or RunRecorder(doc.id)
    outcome = Outcome()
    scope = scope_for(db, doc)
    fixture = extractor.extract(doc.sha256, data, doc.mime) if extractor else None
    if fixture is not None:
        outcome.proposal = fixture
        outcome.provider = 'fixture'
        outcome.owner_basis = 'fixture' if fixture.owner_identifier else 'none'
        outcome.facts = Facts(kind=fixture.kind, year=fixture.year, issuer=fixture.issuer,
                              identifiers=[fixture.owner_identifier] if fixture.owner_identifier else [])
        outcome.route = Route(False, 'fixture')
        outcome.analysis = {'engine': 'fixture', 'engine_version': None}
        outcome.filing, outcome.filing_basis = fixture, outcome.owner_basis
        outcome.run_local = {'kind': fixture.kind, 'year': fixture.year, 'owner_found': bool(fixture.owner_identifier),
                             'owner_candidates': 1 if fixture.owner_identifier else 0, 'basis': outcome.owner_basis,
                             'ocr_used': False, 'pages': doc.pages, 'text_chars': 0, 'quality': None,
                             'sufficient': None}
        return outcome

    with run.stage('analyze'):
        local = _run_analyzer(analyzer or default_analyzer(settings), data, doc, settings)
    outcome.facts = _facts_from_local(local)
    owner, found = resolve_owner(db, scope, outcome.facts.identifiers)
    if owner:
        outcome.owner_basis = 'identifier_in_document'
    if local.kind:
        outcome.proposal = _local_proposal(doc, local, owner)
        outcome.provider = 'local'
    outcome.analysis = local.summary()
    outcome.filing, outcome.filing_basis = outcome.proposal, outcome.owner_basis
    with run.stage('checks'):
        # From the local result and the database only: they may feed the gate (spec §2).
        outcome.local_checks = judge.local_checks(db, doc, local, owner, found)
        outcome.sufficient = judge.sufficient(local, owner, outcome.local_checks)
        # W17: an owner number with no readable label is not enough on its own (the reader is asked).
        if outcome.sufficient and judge.owner_context(local, owner).detail_code == 'unlabelled':
            outcome.sufficient = False
    outcome.run_local = _run_local(doc, local, owner, found, outcome.owner_basis) | {'sufficient': outcome.sufficient}
    with run.stage('route'):
        outcome.route = decide_route(doc, local, settings, sufficient=outcome.sufficient)
    if outcome.route.external and external is not None:
        with run.stage('reader'):
            _call_external(outcome, external, doc, data, local, owner, db, scope, settings)
    return outcome


def _run_local(doc, local, owner, found, basis) -> dict:
    """The local reading for the run row: codes, numbers and booleans only."""
    return {'kind': local.kind, 'year': local.year, 'owner_found': bool(owner), 'owner_candidates': len(found),
            'basis': basis, 'ocr_used': bool(local.ocr_used), 'pages': doc.pages,
            'text_chars': sum(len(p.text or '') for p in local.pages), 'quality': judge.quality(doc, local)}


def _run_analyzer(analyzer, data, doc, settings) -> LocalAnalysis:
    try:
        result = analyzer(data, doc.mime, doc.filename, settings)
    except Exception as exc:
        logger.warning('Local analysis failed for document %s (%s)', doc.id, type(exc).__name__)
        return LocalAnalysis(engine='none', warnings=['local analysis failed'])
    return result if result is not None else LocalAnalysis(engine='none')


def _facts_from_local(local) -> Facts:
    identifiers = [hit.value for hit in local.identifiers]
    valid = [hit.value for hit in local.identifiers if hit.checksum_valid and hit.context in PERSON_CONTEXTS]
    text = ' '.join(normalize(page.text) for page in local.pages)
    return Facts(kind=local.kind, year=local.year, issuer=local.issuer,
                 identifiers=list(dict.fromkeys(identifiers)), valid_identifiers=list(dict.fromkeys(valid)),
                 text=text)


def _local_complete(doc, local) -> bool:
    readable = set(local.readable_pages())
    if readable != set(range(1, doc.pages + 1)):
        return False
    return local.declared_pages is None or local.declared_pages == doc.pages


def _local_fields(doc, local):
    fields = []
    for hit in local.fields:
        if hit.page < 1 or hit.page > doc.pages:
            continue
        fields.append(ExtractedField(label=hit.label[:200], source_code=hit.source_code, value=hit.value,
                                     page=hit.page, evidence=hit.evidence[:500]))
    return fields


def _local_proposal(doc, local, owner) -> Proposal:
    return Proposal(kind=local.kind, year=local.year, owner_identifier=owner, issuer=local.issuer,
                    pages_covered=sorted(p for p in local.readable_pages() if 1 <= p <= doc.pages),
                    complete=_local_complete(doc, local), fields=_local_fields(doc, local),
                    provider='local', warnings=list(local.warnings[:10]))


EXTERNAL_FAILED = 'external reading failed'
EXTERNAL_SKIPPED = 'external reading skipped: {code}'
EXTERNAL_PAUSED = 'external reading paused'
def _external_note(outcome, warning):
    outcome.analysis.setdefault('warnings', [])
    outcome.analysis['warnings'] = list(outcome.analysis['warnings']) + [warning]


def _record_external(db, settings, doc, external, *, outcome_code, result=None, error=None):
    from . import reader_state
    usage = result.usage if result is not None else (error.usage if error is not None else None)
    reader_state.record_call(
        db.get_bind(), settings, object_id=doc.id, actor='worker',
        model=(result.model if result is not None else getattr(external, 'model', None)),
        outcome=outcome_code,
        request_id=(result.request_id if result is not None else getattr(error, 'request_id', None)),
        status=getattr(error, 'status', None),
        input_tokens=usage.input_tokens if usage else 0, output_tokens=usage.output_tokens if usage else 0,
        seconds=result.seconds if result is not None else None,
        pauses=bool(getattr(error, 'pauses', False)), sent=getattr(error, 'sent', True))


def _call_external(outcome, external, doc, data, local, owner, db, scope, settings):
    """Only reached after `decide_route` allowed it. On any failure the local result stands, the
    document gets a short note for staff and the call is recorded (outcome, request id, tokens)."""
    from . import reader_state
    from .claude_reader import ReaderError
    model = getattr(external, 'model', None)
    outcome.reader_model = model
    pause = reader_state.paused(db, settings)
    if pause:
        # A rejected key or an exhausted balance: nothing is sent until the pause ends.
        outcome.analysis['external'] = {'called': False, 'ok': False, 'outcome': 'paused',
                                        'provider': 'claude', 'model': model}
        _external_note(outcome, EXTERNAL_PAUSED)
        return
    try:
        result = external.read(data, doc.mime, pages=doc.pages)
    except ReaderError as error:
        outcome.external_called = error.sent
        logger.warning('External reading of document %s: %s (HTTP %s, request %s)', doc.id, error.code,
                       error.status, error.request_id)
        outcome.analysis['external'] = {'called': error.sent, 'ok': False, 'outcome': error.code,
                                        'provider': 'claude', 'model': model, 'request_id': error.request_id}
        _external_note(outcome, EXTERNAL_SKIPPED.format(code=error.code) if not error.sent else EXTERNAL_FAILED)
        outcome.tokens_in, outcome.tokens_out = error.usage.input_tokens, error.usage.output_tokens
        if error.sent or error.usage.input_tokens:
            _record_external(db, settings, doc, external, outcome_code=error.code, error=error)
        return
    except Exception as exc:
        outcome.external_called = True
        logger.warning('External reading of document %s failed (%s)', doc.id, type(exc).__name__)
        outcome.analysis['external'] = {'called': True, 'ok': False, 'outcome': 'error',
                                        'provider': 'claude', 'model': model}
        _external_note(outcome, EXTERNAL_FAILED)
        _record_external(db, settings, doc, external, outcome_code='error')
        return
    outcome.external_called = True
    outcome.tokens_in, outcome.tokens_out = result.usage.input_tokens, result.usage.output_tokens
    _record_external(db, settings, doc, external, outcome_code='ok', result=result)
    # Never worse off than the local reading: if anything goes wrong while the reply is merged,
    # the local outcome is put back untouched and the document carries the failure note.
    before = copy.deepcopy({name: getattr(outcome, name) for name in MERGED_FIELDS})
    try:
        _merge_external(outcome, result, doc, local, owner, db, scope)
    except Exception as exc:
        for name, value in before.items():
            setattr(outcome, name, value)
        logger.warning('Merging the external reading of document %s failed (%s); local result kept',
                       doc.id, type(exc).__name__)
        outcome.analysis['external'] = {'called': True, 'ok': False, 'outcome': 'merge_failed',
                                        'provider': 'claude', 'model': result.model,
                                        'request_id': result.request_id}
        _external_note(outcome, EXTERNAL_FAILED)


MERGED_FIELDS = ('proposal', 'provider', 'owner_basis', 'owner_blocked', 'kind_blocked', 'facts',
                 'shown_facts', 'disagreements', 'analysis')
DISAGREEMENT_REASONS = {
    'kind': 'הקריאה הנוספת זיהתה סוג מסמך אחר ({reader}) מזה שזוהה בשרת ({local}); צריך לבדוק.',
    'year': 'הקריאה הנוספת מצאה שנת מס אחרת ({reader}) מזו שנמצאה בשרת ({local}); צריך לבדוק.',
    'owner': 'הקריאה הנוספת מצאה ת״ז אחרת ({reader}) מזו שנמצאה בשרת ({local}); צריך לבדוק.',
    'owner_role': 'הקריאה הנוספת קראה את המספר {local} כ{reader}, ולא כמספר של מי שהמסמך הונפק לו; צריך לבדוק.',
}
ROLE_TEXT = {'deductions_file': 'תיק ניכויים', 'employer_or_business': 'מספר של מעסיק או עוסק',
             'policy_or_account': 'מספר פוליסה או חשבון', 'other': 'מספר אחר'}


def _merge_external(outcome, result, doc, local, owner, db, scope):
    """The merge rules (docs/DOCUMENT_ANALYSIS.md, "Reading with Claude").

    Automatic filing is decided from the local reading alone (`outcome.filing`, untouched here).
    The reader's reply can only (a) improve what staff see: the shown proposal, the suggestion and
    its reasons (marked as coming from the additional reading), the printed fields and the notes;
    and (b) block: a disagreement with a local kind, year or owner stops automatic filing, and its
    ID numbers count as evidence against a filing (app/identity.py `identity_against`).
    """
    reading = result.reading
    outcome.analysis['external'] = {
        'called': True, 'ok': True, 'outcome': 'ok', 'provider': 'claude', 'model': result.model,
        'request_id': result.request_id, 'kind': reading.kind, 'year': reading.year,
        'identifiers': [i.model_dump() for i in reading.identifiers],
        'pages_read': reading.pages_read, 'complete': reading.complete,
        'image_downscaled': result.image_downscaled}
    # The model check is the judge's (app/judge.py); the merge only records what it found.
    outcome.disagreements = judge.model_disagreements(local.kind, local.year, owner, reading)
    warnings = [f'external {what} disagrees with local analysis; local kept' for what, _, _ in outcome.disagreements]
    from_reader = {what for what, mine, theirs in (('kind', local.kind, reading.kind), ('year', local.year, reading.year),
                                                    ('owner', owner, reading.owner_identifier)) if theirs and not mine}
    if 'kind' in from_reader:
        outcome.kind_blocked = True
    shown_owner = owner
    if 'owner' in from_reader:
        shown_owner = reading.owner_identifier
        outcome.owner_basis = 'model'
        outcome.owner_blocked = True
    if reading.issuer and not local.issuer:
        from_reader.add('issuer')
    kind = local.kind or reading.kind
    year = local.year or reading.year
    fields = [f for f in reading.fields if 1 <= f.page <= doc.pages and not f.target_code]
    outcome.shown_facts = replace(outcome.facts, kind=kind, year=year, issuer=local.issuer or reading.issuer,
                                  identifiers=list(outcome.facts.identifiers),
                                  from_reader=frozenset(from_reader),
                                  reader_owner=reading.owner_identifier if 'owner' in from_reader else None)
    if kind is None:
        # Neither reading knows what this is: the document stays exactly as the local reading left
        # it (`unrecognised`); the reply is kept in analysis.external and as marked reasons only.
        outcome.owner_basis = outcome.filing_basis
        outcome.owner_blocked = False
        return
    outcome.proposal = Proposal(kind=kind, year=year, owner_identifier=shown_owner,
                                issuer=local.issuer or reading.issuer,
                                pages_covered=sorted(p for p in local.readable_pages() if 1 <= p <= doc.pages),
                                complete=_local_complete(doc, local), fields=fields, provider='claude',
                                warnings=list(local.warnings[:10]) + reading.warnings[:5] + warnings)
    outcome.provider = 'claude'


def _disagreement_reasons(outcome) -> list[str]:
    return [DISAGREEMENT_REASONS[what].format(local=_shown(what, mine), reader=_shown(what, theirs))
            for what, mine, theirs in outcome.disagreements]


def _shown(what, value):
    if what == 'kind':
        return KINDS.get(value, value)
    if what == 'owner_role' and value in ROLE_TEXT:
        return ROLE_TEXT[value]
    return value


def _apply(db, settings, doc, outcome: Outcome):
    """Step 5: file automatically, or leave a suggestion. Sets status, explanation and its code.

    Every filing decision below reads `outcome.filing` (the local reading alone) and the local
    facts; the external reader's values only reach what staff see, or stop the filing."""
    proposal = outcome.proposal
    filing = outcome.filing
    facts = outcome.facts
    shown = outcome.shown_facts or facts
    scope = scope_for(db, doc)
    doc.proposal = proposal.model_dump() if proposal else {}
    doc.analysis = {**outcome.analysis, 'route': outcome.route.as_dict(), 'owner_basis': outcome.owner_basis}
    doc.suggestion = {}
    kind = proposal.kind if proposal else None
    restricted = is_restricted(doc, kind, settings) or (
        filing is not proposal and is_restricted(doc, filing.kind if filing else None, settings))
    hint = hinted_requirement(db, doc)
    merged = (outcome.analysis.get('external') or {}).get('outcome') == 'ok'
    outcome.judgement = judge.judge(outcome.local_checks, outcome.disagreements, external_merged=merged)
    code = None
    filed = False
    if proposal is None and hint is None:
        code = 'unrecognised'
    elif restricted:
        code = 'whatsapp_restricted'
    elif outcome.judgement.verdict == judge.HOLD:
        code = outcome.judgement.hold_code   # e.g. model_disagrees: a person should look
    elif hint is not None:
        code = _judge_chosen_line(settings, outcome, hint, facts)
        if code is None:
            filed, code = _file_into_hint(db, doc, filing, facts, hint)
    elif not scope.automatic:
        code = 'sender_not_authorised'
    elif filing is None:
        code = _model_owner_code(outcome) or ('model_kind' if outcome.kind_blocked else None)
    elif outcome.filing_basis not in AUTO_OWNER_BASES:
        code = _model_owner_code(outcome)   # None: decided from the suggestion (several, unknown...)
    elif not filing.year:
        code = 'year_unknown'
    elif _identity_conflict(db, doc, filing):
        code = 'identity_conflict'
    else:
        code = _judge_before_filing(db, settings, doc, outcome, filing, scope, facts)
        if code is None:
            filed, code = _file_automatically(db, doc, filing, scope, facts)
    judge.seal(outcome.judgement)
    doc.analysis = {**doc.analysis, 'judge': {'verdict': outcome.judgement.verdict,
                                              'checks': outcome.judgement.as_list()}}
    if filed:
        doc.status = 'review'
        doc.assigned_by = doc.assigned_by or 'auto'
        doc.explanation = ''
        doc.explanation_code = ''
        if doc.assigned_by == 'auto':
            doc.analysis = {**doc.analysis, 'filed_reasons': filed_reasons(facts, filing)}
    else:
        doc.status = 'restricted' if restricted else 'needs_matching'
        sender_clients = resolve_sender(db, doc.sender).client_ids if doc.sender else []
        suggestion, code = _suggest(db, doc, outcome, shown, sender_clients, code)
        if hint is not None and code in judge.HOLD_CODES.values():
            # The judge held a line chosen at upload: that line stays the one-click suggestion (W2).
            suggestion = _chosen_line_suggestion(db, hint, shown, suggestion)
        doc.suggestion = suggestion
        if code == 'year_unknown' and any(str(w).startswith('several tax years')
                                          for w in (outcome.analysis.get('warnings') or [])):
            code = 'several_years'      # W15: the form prints more than one year
        explain(doc, code)
    doc.version += 1
    return filed


def _suggest(db, doc, outcome, shown, sender_clients, code):
    """The suggestion and the explanation code. With an external reading the suggestion may show
    its values (marked); if building that fails, the suggestion from the local facts stands."""
    local = build_suggestion(db, doc, outcome.facts, sender_clients)
    if shown is outcome.facts:
        return local, code or _code_from_suggestion(local, outcome.facts)
    try:
        suggestion = build_suggestion(db, doc, shown, sender_clients)
        code = code or _code_from_suggestion(suggestion, shown)
        if shown.reader_owner:
            suggestion = prefer_reader_owner(db, doc, suggestion, shown, sender_clients)
            prefilled = bool(suggestion) and suggestion.get('owner_identifier') == shown.reader_owner
            if code == 'model_owner' and not prefilled:
                # S7: the pre-fill was refused, so the suggestion is the local one; so is the reason.
                code = ('model_kind' if outcome.kind_blocked else None) or _code_from_suggestion(suggestion, shown)
        if outcome.disagreements and suggestion:
            suggestion['reasons'] = _disagreement_reasons(outcome) + list(suggestion.get('reasons') or [])
        return suggestion, code
    except Exception as exc:
        logger.warning('Suggestion from the external reading failed for document %s (%s); local kept',
                       doc.id, type(exc).__name__)
        return local, code or _code_from_suggestion(local, outcome.facts)


def _model_owner_code(outcome):
    """`model_owner` when the reader proposed an owner the local reading did not find at all.
    When the local reading found that number among several, the true reason is the local one
    (for example `several_candidates`): the reader does not choose between them."""
    shown = outcome.shown_facts
    if not outcome.owner_blocked or (shown and shown.reader_owner in outcome.facts.identifiers):
        return None
    return 'model_owner'


def filed_reasons(facts, proposal) -> list[str]:
    """Why the document was filed automatically, kept after filing (V6)."""
    reasons = []
    if proposal.owner_identifier:
        reasons.append(f'ת״ז {proposal.owner_identifier} מופיעה במסמך')
    if proposal.kind:
        reasons.append(f'זוהה כ{KINDS.get(proposal.kind, proposal.kind)}')
    if proposal.year:
        reasons.append(f'שנת המס {proposal.year} מופיעה במסמך')
    if proposal.issuer:
        reasons.append(f'המנפיק: {proposal.issuer}')
    return reasons


def _code_from_suggestion(suggestion, facts) -> str:
    """The true reason when nobody could be named with certainty."""
    action = (suggestion or {}).get('action')
    if suggestion.get('identity_conflict'):
        return 'identity_conflict'
    if action == 'choose_client':
        if len(suggestion.get('candidates') or []) > 1:
            return 'several_candidates'
        hinted = {h['client_id'] for h in suggestion.get('hints') or []}
        if len(hinted) > 1:
            return 'only_hints'
        return 'weak_hint' if hinted or suggestion.get('candidates') else 'owner_unknown'
    if action == 'new_client':
        return 'owner_unknown'
    if action == 'add_requirement':
        return 'other_issuer' if suggestion.get('other_issuer') else 'not_on_list'
    if action == 'open_case':
        return 'no_case'
    if action == 'slot_taken':
        return 'slot_taken'
    if action == 'assign':
        if not facts.year:
            return 'year_unknown'
        return 'several_lines' if suggestion.get('several_lines') else 'pages_unreadable'
    return 'owner_unknown'


def hinted_requirement(db, doc):
    """The requirement line staff chose when uploading (V14), if it still exists in an open case."""
    requirement_id = (doc.meta or {}).get('hint_requirement_id')
    if not requirement_id:
        return None
    req = db.get(Requirement, requirement_id)
    if req is None:
        return None
    case = db.get(Case, req.case_id)
    return req if case and not case.closed else None


def _file_into_hint(db, doc, proposal, facts, req):
    """Staff chose this line at upload. After the identity check, it is preferred."""
    # W22: the upload choice is a person's choice: the same strict check as a click (both people of
    # a couple's file, or a third person, named on a single-owner form never file this way).
    if identity_against(db, doc.analysis, req.owner_identifier, doc.proposal, strict=True):
        return False, 'identity_conflict'
    if proposal is not None and proposal.kind and proposal.kind != req.kind:
        return False, 'not_on_list'
    if req.status == 'not_required':
        return False, 'not_on_list'
    if req.document_id and req.document_id != doc.id:
        return False, 'slot_taken'
    if not _take_line(db, doc, req):
        return False, 'line_changed'
    doc.assigned_by = (doc.meta or {}).get('hint_by') or 'auto'
    record_issuer_match(doc, req, 'staff')
    return True, ''


def record_issuer_match(doc, req, basis):
    """How the issuer of this line was matched when the document was filed into it: 'exact',
    'in_text' (the line's issuer appears in the document's own text) or 'staff' (a person chose the
    line). Approval honours it for this requirement only (app/api/documents.py `_contradicts`)."""
    doc.analysis = {**(doc.analysis or {}), 'issuer_match': {'requirement_id': req.id, 'basis': basis}}



def _take_line(db, doc, req) -> bool:
    # Compare-and-set prevents two concurrent documents taking the same slot.
    updated = db.execute(update(Requirement).where(Requirement.id==req.id,
        Requirement.version==req.version,Requirement.document_id.is_(None))
        .values(document_id=doc.id,status='received',version=Requirement.version+1))
    if not updated.rowcount:
        return False
    doc.case_id, doc.requirement_id = req.case_id, req.id
    touch_case(db, req.case_id)
    return True


def _append_reader_check(settings, outcome):
    """`verify` + enforcement: no usable second reading (failed, timed out, rejected, paused, merge
    failed, or no reader running) holds a filing the gate allowed to be checked."""
    check = judge.reader_check(settings, outcome.route, outcome.analysis.get('external'))
    if check is not None:
        outcome.judgement.checks.append(check)


def _judge_chosen_line(settings, outcome, req, facts):
    """A line chosen at upload is a person's choice, not a reason to file a document that fails a
    check (W2). The issuer check runs against that line; the owner-in-scope check does not apply
    (the line settles the owner). With TIK_JUDGE_ENFORCE=yes the first failure holds."""
    checks = outcome.judgement.checks
    for i, check in enumerate(checks):
        if check.code == 'owner_in_scope':
            checks[i] = judge.Check('owner_in_scope', None, 'line_chosen_at_upload')
    checks.append(judge.issuer_check(req, facts.issuer, facts.text))
    _append_reader_check(settings, outcome)
    if not getattr(settings, 'judge_enforce', False):
        return None
    failed = judge.first_failure(checks)
    if failed is None:
        return None
    outcome.judgement.verdict = judge.HOLD
    outcome.judgement.hold_code = judge.HOLD_CODES[failed.code]
    return outcome.judgement.hold_code


def _chosen_line_suggestion(db, req, facts, fallback):
    from .filing import HINT_TEXT, _fact_reasons, _suggestion
    case = db.get(Case, req.case_id)
    if case is None:
        return fallback
    reasons = [HINT_TEXT['staff_hint']] + [r for r in _fact_reasons(facts) if r]
    placed = {'action': 'assign', 'client_id': case.client_id, 'case_id': req.case_id, 'requirement_id': req.id}
    return _suggestion(placed, 'low', facts, req.owner_identifier, reasons,
                       candidates=(fallback or {}).get('candidates'), hints=(fallback or {}).get('hints'))


def _judge_before_filing(db, settings, doc, outcome, filing, scope, facts):
    """Where the local rule is about to file: the issuer check against the line it would take,
    then, with TIK_JUDGE_ENFORCE=yes, a hold on the first failed deterministic check. Returns the
    hold's explanation code, or None to go ahead. Reads only the local reading and the database."""
    req, _ = find_slot(db, doc, filing, scope.case_ids, facts.text)
    if req is not None:
        outcome.judgement.checks.append(judge.issuer_check(req, facts.issuer, facts.text))
        _append_reader_check(settings, outcome)
    if req is None or not getattr(settings, 'judge_enforce', False):
        return None
    failed = judge.first_failure(outcome.judgement.checks)
    if failed is None:
        return None
    outcome.judgement.verdict = judge.HOLD
    outcome.judgement.hold_code = judge.HOLD_CODES[failed.code]
    return outcome.judgement.hold_code


def _identity_conflict(db, doc, proposal) -> bool:
    """Automatic filing never overrides: the external reader's ID numbers speaking against the
    owner stop it (the local evidence already chose the owner)."""
    return bool(proposal.owner_identifier) and bool(
        identity_against(db, doc.analysis, proposal.owner_identifier, doc.proposal))


def _file_automatically(db, doc, proposal, scope, facts):
    req, code = find_slot(db, doc, proposal, scope.case_ids, facts.text)
    if not req:
        return False, code
    if not _take_line(db, doc, req):
        return False, 'line_changed'
    exact = issuer_compatible(req.issuer, proposal.issuer)
    record_issuer_match(doc, req, 'exact' if exact else 'in_text')
    return True, ''
