from dataclasses import dataclass, field
import hashlib
import logging
import time
import unicodedata
from pathlib import Path
from sqlalchemy import select, update, or_, and_
from fastapi import HTTPException
from . import analysis
from .config import debug_tracebacks
from . import malware
from .analysis.types import LocalAnalysis, normalize
from .contracts import KINDS, ExtractedField, Proposal
from .db import Document, Intake, Job, Requirement, Case, Grant, Packet, audit, uid
from .filing import AUTO_OWNER_BASES, Facts, build_suggestion, find_slot, is_restricted, issuer_compatible, known_identifiers, resolve_owner, scope_for
from .routing import Route, decide_route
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


def process_job(factory, settings, extractor, analyzer=None, external=None):
    """Process one queued document. Returns False when there was nothing to do.

    Any exception leaves the original stored and the document in `needs_matching`.
    """
    claimed = _claim(factory, time.time())
    if not claimed:
        return False
    job_id, doc_id = claimed
    try:
        with factory() as db:
            doc = db.get(Document, doc_id)
            data = read_original(doc, settings)
            outcome = _evaluate(db, settings, doc, data, extractor, analyzer, external)
            _apply(db, settings, doc, outcome)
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
            db.commit()
        return True


def _evaluate(db, settings, doc, data, extractor, analyzer, external) -> Outcome:
    """Steps 2–4 of §6.3: fixture lookup, local analysis, owner, gate, external call."""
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
        return outcome

    local = _run_analyzer(analyzer or default_analyzer(settings), data, doc, settings)
    outcome.facts = _facts_from_local(local)
    owner, found = resolve_owner(db, scope, outcome.facts.identifiers)
    if owner:
        outcome.owner_basis = 'identifier_in_document'
    if local.kind:
        outcome.proposal = _local_proposal(doc, local, owner)
        outcome.provider = 'local'
    outcome.analysis = local.summary()
    outcome.route = decide_route(doc, local, settings)
    if outcome.route.external and external is not None:
        _call_external(outcome, external, doc, data, local, owner, db, scope, settings)
    return outcome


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
NUMBER_TOKEN = '(?<![0-9]){}(?![0-9])'


def _local_has_number(local, number) -> bool:
    """The local reading found this number in the document: as an identifier hit, or as a whole
    number in its own text (never inside a longer number)."""
    if any(hit.value == number for hit in local.identifiers):
        return True
    import re
    pattern = re.compile(NUMBER_TOKEN.format(re.escape(number)))
    return any(pattern.search(page.text or '') for page in local.pages)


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
    _record_external(db, settings, doc, external, outcome_code='ok', result=result)
    _merge_external(outcome, result, doc, local, owner, db, scope)


def _merge_external(outcome, result, doc, local, owner, db, scope):
    """The merge rules (docs/DOCUMENT_ANALYSIS.md, "Reading with Claude"):

    1. The local kind and year win; a kind found only by the model never files automatically.
    2. A model-proposed owner files automatically only when the local reading found the same
       number in the document and it is a known owner in scope; otherwise it blocks filing.
    3. Completeness and readable pages always come from the local reading.
    4. The model's ID numbers are stored as evidence that can only speak *against* a filing
       (app/identity.py `identity_against`); they never add candidates or file anything.
    5. Printed fields are kept as observations (never a target code).
    """
    reading = result.reading
    outcome.analysis['external'] = {
        'called': True, 'ok': True, 'outcome': 'ok', 'provider': 'claude', 'model': result.model,
        'request_id': result.request_id, 'kind': reading.kind, 'year': reading.year,
        'identifiers': [i.model_dump() for i in reading.identifiers],
        'pages_read': reading.pages_read, 'complete': reading.complete,
        'image_downscaled': result.image_downscaled}
    warnings = []
    kind = local.kind or reading.kind
    if not local.kind and reading.kind:
        # A kind only the model supplied never files automatically (it can be steered by the text).
        outcome.kind_blocked = True
    if local.kind and reading.kind and reading.kind != local.kind:
        warnings.append('external kind disagrees with local analysis; local kept')
    year = local.year or reading.year
    if local.year and reading.year and reading.year != local.year:
        warnings.append('external year disagrees with local analysis; local kept')
    final_owner = owner
    if not owner and reading.owner_identifier:
        final_owner = reading.owner_identifier
        known = known_identifiers(db, scope.case_ids, [final_owner])
        if known and _local_has_number(local, final_owner):
            outcome.owner_basis = 'identifier_in_document'
        else:
            # A model-proposed owner that the local reading did not find blocks automatic filing.
            outcome.owner_basis = 'model'
            outcome.owner_blocked = True
    elif owner and reading.owner_identifier and reading.owner_identifier != owner:
        warnings.append('external owner disagrees with the identifier in the document; local kept')
    fields = [f for f in reading.fields if 1 <= f.page <= doc.pages and not f.target_code]
    outcome.proposal = Proposal(kind=kind, year=year, owner_identifier=final_owner,
                                issuer=local.issuer or reading.issuer,
                                pages_covered=sorted(p for p in local.readable_pages() if 1 <= p <= doc.pages),
                                complete=_local_complete(doc, local), fields=fields, provider='claude',
                                warnings=list(local.warnings[:10]) + reading.warnings[:5] + warnings)
    outcome.provider = 'claude'
    outcome.facts.kind = kind
    outcome.facts.year = year
    if final_owner and final_owner not in outcome.facts.identifiers and not outcome.owner_blocked:
        outcome.facts.identifiers.append(final_owner)


def _apply(db, settings, doc, outcome: Outcome):
    """Step 5: file automatically, or leave a suggestion. Sets status, explanation and its code."""
    proposal = outcome.proposal
    scope = scope_for(db, doc)
    doc.proposal = proposal.model_dump() if proposal else {}
    doc.analysis = {**outcome.analysis, 'route': outcome.route.as_dict(), 'owner_basis': outcome.owner_basis}
    doc.suggestion = {}
    kind = proposal.kind if proposal else None
    restricted = is_restricted(doc, kind, settings)
    hint = hinted_requirement(db, doc)
    code = None
    filed = False
    if proposal is None and hint is None:
        code = 'unrecognised'
    elif restricted:
        code = 'whatsapp_restricted'
    elif hint is not None:
        filed, code = _file_into_hint(db, doc, proposal, outcome.facts, hint)
    elif not scope.automatic:
        code = 'sender_not_authorised'
    elif outcome.owner_blocked:
        code = 'model_owner'
    elif outcome.kind_blocked:
        code = 'model_kind'
    elif outcome.owner_basis not in AUTO_OWNER_BASES:
        code = None   # decided from the suggestion below (owner unknown / several / weak hint)
    elif not proposal.year:
        code = 'year_unknown'
    elif _identity_conflict(db, doc, proposal):
        code = 'identity_conflict'
    else:
        filed, code = _file_automatically(db, doc, proposal, scope, outcome.facts)
    if filed:
        doc.status = 'review'
        doc.assigned_by = doc.assigned_by or 'auto'
        doc.explanation = ''
        doc.explanation_code = ''
        if doc.assigned_by == 'auto':
            doc.analysis = {**doc.analysis, 'filed_reasons': filed_reasons(outcome.facts, proposal)}
    else:
        doc.status = 'restricted' if restricted else 'needs_matching'
        sender_clients = resolve_sender(db, doc.sender).client_ids if doc.sender else []
        doc.suggestion = build_suggestion(db, doc, outcome.facts, sender_clients)
        explain(doc, code or _code_from_suggestion(doc.suggestion, outcome.facts))
    doc.version += 1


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
    if identity_against(db, doc.analysis, req.owner_identifier, doc.proposal):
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
