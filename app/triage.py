"""Staff filing actions on one document (spec §7: assign, unassign, dismiss, reanalyze).

Every action is a compare-and-set on the document version, so two employees acting on
the same stale view get exactly one success and one `409 conflict`.
"""
import time

from fastapi import HTTPException
from sqlalchemy import select, update

from . import corrections
from .contacts import grant_enrolled_contacts
from .contracts import KINDS
from .explanations import TEXT as EXPLANATIONS, explain
from .db import Case, Client, Document, Intake, Job, Requirement, audit
from .filing import Facts, build_suggestion, is_restricted, issuer_compatible
from .identity import identity_against
from .pipeline import record_issuer_match, touch_case
from .senders import resolve_sender

FINAL_STATUSES = ('approved', 'superseded')
ASSIGNABLE = ('needs_matching', 'restricted', 'review', 'needs_completion', 'dismissed')
LINKED = ('review', 'needs_completion')
# Neutral and safe for the portal: never the staff reason.
DISMISSED_EXPLANATION = 'המשרד טיפל במסמך זה; אין צורך בפעולה נוספת'  # == explanations.TEXT['dismissed']


def fail(status, code, message):
    raise HTTPException(status, {'code': code, 'message': message})


def load_document(db, document_id) -> Document:
    doc = db.get(Document, document_id)
    if not doc:
        fail(404, 'not_found', 'המסמך לא נמצא')
    return doc


def arrival_case_id(db, doc):
    """The case a document was uploaded into (portal or case page), if any."""
    payloads = db.scalars(select(Intake.payload).where(Intake.document_id == doc.id, Intake.status == 'stored'))
    for payload in payloads:
        if payload and payload.get('case_id'):
            return payload['case_id']
    return None


def _claim_version(db, doc, version):
    """Compare-and-set on the document version; 409 when someone else changed it."""
    changed = db.execute(update(Document).where(Document.id == doc.id, Document.version == version)
                         .values(version=Document.version + 1))
    if not changed.rowcount:
        db.rollback()
        fail(409, 'conflict', 'עובדת אחרת עדכנה את המסמך; רעננו')
    db.refresh(doc)


def _drop_upload_hints(doc):
    """W8: a person moved or unfiled a document that went into the line or client chosen at upload.
    That choice is withdrawn, so a later re-reading does not file it there again."""
    meta = doc.meta or {}
    if any(key.startswith('hint_') for key in meta):
        doc.meta = {k: v for k, v in meta.items() if not k.startswith('hint_')}


def _free_requirement(db, doc):
    """Release the requirement this document holds, if it still holds it."""
    if not doc.requirement_id:
        return None
    req = db.get(Requirement, doc.requirement_id)
    if req and req.document_id == doc.id and req.status in ('received', 'needs_completion'):
        req.document_id = None
        req.status = 'missing'
        req.version += 1
        touch_case(db, req.case_id)
    doc.requirement_id = None
    return req


def _find_case(db, client, year, create):
    case = db.scalar(select(Case).where(Case.client_id == client.id, Case.year == year))
    if case:
        if case.closed:
            fail(409, 'case_closed', 'התיק לשנה זו סגור')
        return case, False
    if not create:
        fail(409, 'no_case', f'אין תיק לשנת {year}')
    case = Case(client_id=client.id, year=year)
    db.add(case)
    db.flush()
    grant_enrolled_contacts(db, case)
    return case, True


def _issuer_fits(expected, found):
    """For staff filing: an unknown document issuer does not rule a line out."""
    return not found or issuer_compatible(expected, found)


def _options(reqs):
    return [{'requirement_id': r.id, 'label': r.label, 'issuer': r.issuer, 'status': r.status,
             'case_id': r.case_id, 'occurrence': r.occurrence} for r in reqs]


CHOOSE_ONE = 'ברשימה יש פריט אחד מסוג זה, ממנפיק אחר או שכבר התקבל; בחרו אותו, או הוסיפו שורה חדשה'
CHOOSE_SEVERAL = 'ברשימה יש כמה פריטים מסוג זה ({count}); בחרו אחד מהם, או הוסיפו שורה חדשה'


def _choose(reqs):
    message = CHOOSE_ONE if len(reqs) == 1 else CHOOSE_SEVERAL.format(count=len(reqs))
    raise HTTPException(409, {'code': 'choose_requirement', 'message': message, 'options': _options(reqs)})


def _new_line(db, case, payload, owner, issuer):
    """A new line; a second line of the same kind, owner and issuer gets the next `occurrence`
    (two accounts at one bank) and shows it in its label: "אישור בנק 867 (2)"."""
    issuer = issuer or ''
    existing = db.scalars(select(Requirement.occurrence).where(
        Requirement.case_id == case.id, Requirement.kind == payload.kind,
        Requirement.owner_identifier == owner, Requirement.issuer == issuer))
    occurrence = max(list(existing) or [0]) + 1
    label = KINDS[payload.kind] if occurrence == 1 else f'{KINDS[payload.kind]} ({occurrence})'
    req = Requirement(case_id=case.id, kind=payload.kind, label=label, owner_identifier=owner,
                      issuer=issuer, occurrence=occurrence)
    db.add(req)
    db.flush()
    return req, True


def _pick_requirement(db, case, payload, owner, issuer, doc_id):
    """The requirement line to file into.

    With `requirement_id`, that line (even when its issuer differs; the caller records it).
    Otherwise a single free line whose issuer fits; several, or only lines of another issuer:
    `409 choose_requirement` with the options, unless `new_line` asks for a new line.
    """
    if payload.requirement_id:
        req = db.get(Requirement, payload.requirement_id)
        if not req or req.case_id != case.id:
            fail(409, 'not_assignable', 'הפריט שנבחר אינו שייך לתיק זה')
        if req.kind != payload.kind:
            fail(409, 'not_assignable', 'סוג המסמך אינו תואם לפריט שנבחר')
        return req, False
    query = select(Requirement).where(Requirement.case_id == case.id, Requirement.kind == payload.kind,
                                      Requirement.owner_identifier == owner).order_by(Requirement.issuer, Requirement.id)
    same_kind = list(db.scalars(query))
    held = [r for r in same_kind if r.document_id == doc_id]
    if held:
        return held[0], False
    if payload.new_line:
        return _new_line(db, case, payload, owner, issuer)
    open_lines = [r for r in same_kind if r.status != 'not_required']
    fitting = [r for r in same_kind if _issuer_fits(r.issuer, issuer)]
    free = [r for r in fitting if not r.document_id and r.status != 'not_required']
    if len(free) == 1:
        return free[0], False
    if len(free) > 1:
        _choose(open_lines)
    if len(fitting) < len(same_kind) and open_lines:
        _choose(open_lines)           # only lines expecting another issuer (or taken ones)
    if fitting:
        return fitting[0], False      # taken or waived: reported by the caller
    if not payload.create_requirement:
        fail(409, 'not_assignable', 'המסמך אינו ברשימת החומרים של התיק')
    return _new_line(db, case, payload, owner, issuer)


def _record_correction(doc, payload, owner, issuer, actor):
    """Keep the observed proposal; add the staff values when they differ from it."""
    proposal = dict(doc.proposal or {})
    if not proposal:
        return
    staff_values = {'kind': payload.kind, 'year': payload.year, 'owner_identifier': owner, 'issuer': issuer or None}
    differs = any(proposal.get(k) != v for k, v in staff_values.items() if k != 'issuer' or v)
    if differs:
        proposal['staff_correction'] = staff_values | {'by': actor, 'at': time.time()}
        doc.proposal = proposal


def document_people(doc) -> list[str]:
    """Personal ID numbers the document itself contains (stored analysis summary)."""
    hits = (doc.analysis or {}).get('identifiers') or []
    return list(dict.fromkeys(h['value'] for h in hits if h.get('context') == 'person_id' and h.get('value')))


MIN_REASON = 5


def check_identity(db, doc, req, override_reason, actor):
    """Filing or approving under a line whose owner the document does not name needs an explicit,
    audited override (principle A: labelled or not, typed or scanned). No evidence, no block."""
    people = identity_against(db, doc.analysis, req.owner_identifier, doc.proposal, strict=True)
    if not people:
        return
    if not override_reason or len(override_reason.strip()) < MIN_REASON:
        raise HTTPException(409, {'code': 'identity_mismatch',
                                  'message': 'במסמך מופיעה ת״ז אחרת מזו של בעל השורה. כדי להמשיך יש לכתוב סיבה',
                                  'identifiers': people})
    override = {'reason': override_reason.strip(), 'by': actor, 'at': time.time(),
                'requirement_id': req.id, 'identifiers': people}
    doc.analysis = {**(doc.analysis or {}), 'identity_override': override}
    audit(db, actor, 'identity_override', doc.id, identifiers=people, owner_identifier=req.owner_identifier,
          requirement_id=req.id, reason=override['reason'])


def _check_other_owner(db, doc, case, client, req, req_created, payload, actor):
    """Principle B: a NEW line for someone other than the case's client needs a reason."""
    if not req_created or req.owner_identifier in (client.identifier, client.partner_identifier):
        return      # the client's own line, or the partner's on a couple's file
    reason = (payload.other_owner_reason or '').strip()
    if len(reason) < MIN_REASON:
        db.rollback()
        fail(409, 'other_owner', 'השורה החדשה תהיה על שם אדם אחר מבעל התיק. כדי להמשיך יש לכתוב סיבה')
    audit(db, actor, 'other_owner_line', doc.id, case_id=case.id, requirement_id=req.id,
          owner_identifier=req.owner_identifier, reason=reason)


def _check_move(db, doc, case, payload, actor):
    """Principle D: staff may move a portal upload to another case, with a recorded reason."""
    arrival = arrival_case_id(db, doc) if doc.source == 'portal' else None
    if not arrival or arrival == case.id:
        return None
    reason = (payload.move_reason or '').strip()
    if len(reason) < MIN_REASON:
        fail(409, 'move_needs_reason',
             'המסמך הגיע מהלקוח לתיק אחר. כדי להעביר אותו לתיק זה יש לכתוב סיבה')
    return arrival, reason


def assign(db, document_id, payload, actor):
    doc = load_document(db, document_id)
    if doc.status not in ASSIGNABLE:
        fail(409, 'not_assignable', 'לא ניתן לשייך את המסמך במצבו הנוכחי')
    if payload.kind not in KINDS:
        fail(422, 'unknown_kind', 'סוג מסמך לא מוכר')
    client = db.get(Client, payload.client_id)
    if not client:
        fail(404, 'not_found', 'הלקוח לא נמצא')
    if doc.version != payload.version:
        fail(409, 'conflict', 'עובדת אחרת עדכנה את המסמך; רעננו')
    before = corrections.snapshot(db, doc)
    # Judged before any new line exists: a line created now for that number makes it "known".
    suspected = corrections.partner_suspected(db, doc, client)
    case, case_created = _find_case(db, client, payload.year, payload.create_case)
    move = _check_move(db, doc, case, payload, actor)
    owner = payload.owner_identifier or client.identifier
    proposal = doc.proposal or {}
    issuer = payload.issuer or proposal.get('issuer') or (doc.analysis or {}).get('issuer') or ''
    req, req_created = _pick_requirement(db, case, payload, owner, issuer, doc.id)
    if req.status == 'not_required':
        fail(409, 'not_assignable', 'הפריט סומן כלא נדרש')
    check_identity(db, doc, req, payload.override_reason, actor)
    _check_other_owner(db, doc, case, client, req, req_created, payload, actor)
    replaced = None
    if req.document_id and req.document_id != doc.id:
        if not payload.replace:
            fail(409, 'slot_taken', 'כבר התקבל מסמך לפריט זה. אפשר להחליף אותו או להוסיף שורה חדשה')
        replaced = db.get(Document, req.document_id)
    _claim_version(db, doc, payload.version)
    previous_case = doc.case_id
    if doc.requirement_id and doc.requirement_id != req.id:
        _free_requirement(db, doc)
    replaced_view = None
    if replaced is not None and replaced.status == 'approved':
        # An approved document stays until the correction is approved (review supersedes it).
        replaced_view = {'document_id': replaced.id, 'status': 'approved'}
    else:
        if replaced is not None:
            replaced.status = 'superseded'
            replaced.version += 1
            doc.supersedes = replaced.id
            audit(db, actor, 'document_superseded', replaced.id, by=doc.id)
            replaced_view = {'document_id': replaced.id, 'status': 'superseded'}
        holder = (Requirement.document_id.is_(None)) | (Requirement.document_id == doc.id)
        if replaced is not None:
            holder = holder | (Requirement.document_id == replaced.id)
        taken = db.execute(update(Requirement).where(
            Requirement.id == req.id, Requirement.version == req.version, holder)
            .values(document_id=doc.id, status='received', version=Requirement.version + 1))
        if not taken.rowcount:
            db.rollback()
            fail(409, 'conflict', 'הפריט ברשימה השתנה; רעננו')
    # A chosen line with another issuer is a staff correction of the issuer.
    _record_correction(doc, payload, owner, req.issuer or issuer, actor)
    record_issuer_match(doc, req, 'staff')
    if req_created:
        # N4: remembered so that undoing this filing can remove a line nobody else uses.
        doc.analysis = {**(doc.analysis or {}), 'created_line': {'requirement_id': req.id, 'label': req.label}}
    if move is not None:
        audit(db, actor, 'document_moved', doc.id, from_case=move[0], to_case=case.id, reason=move[1])
        doc.meta = {**(doc.meta or {}), 'moved_from_case': move[0]}
    doc.case_id = case.id
    doc.requirement_id = req.id
    doc.status = 'review'
    doc.assigned_by = actor
    doc.suggestion = {}
    doc.explanation = ''
    touch_case(db, case.id)
    if previous_case and previous_case != case.id:
        touch_case(db, previous_case)
    doc.explanation_code = ''
    moved = before.prior_requirement_id is not None and before.prior_requirement_id != req.id
    if moved:
        _drop_upload_hints(doc)
    corrections.record(db, doc, before, 'move' if moved else 'assign', actor, kind=payload.kind,
                       year=payload.year, owner=owner, requirement_id=req.id,
                       partner_suspected=suspected)
    audit(db, actor, 'document_assigned', doc.id, case_id=case.id, requirement_id=req.id,
          kind=payload.kind, year=payload.year, created_case=case_created, created_requirement=req_created,
          replaced=replaced.id if replaced is not None else None)
    db.commit()
    db.refresh(req)
    return doc, case, req, {'case': case_created, 'requirement': req_created}, replaced_view


def unassign(db, document_id, version, actor, remove_created_line=False):
    doc = load_document(db, document_id)
    if doc.status not in LINKED or not doc.requirement_id:
        fail(409, 'not_assignable', 'המסמך אינו משויך לפריט ברשימה')
    before = corrections.snapshot(db, doc)
    _claim_version(db, doc, version)
    old_case = doc.case_id
    freed = _free_requirement(db, doc)
    if remove_created_line:
        _remove_created_line(db, doc, freed, actor)
    doc.case_id = arrival_case_id(db, doc)
    doc.status = 'needs_matching'
    doc.assigned_by = ''
    _drop_upload_hints(doc)
    explain(doc, 'unassigned')
    if old_case:
        touch_case(db, old_case)
    corrections.record(db, doc, before, 'unassign', actor)
    audit(db, actor, 'document_unassigned', doc.id, case_id=old_case)
    db.commit()
    return doc


def created_line_of(db, doc):
    """The line a staff filing of this document created, while that line holds nothing else."""
    created = (doc.analysis or {}).get('created_line')
    if not created:
        return None
    req = db.get(Requirement, created.get('requirement_id'))
    if req is None or (req.document_id and req.document_id != doc.id):
        return None
    others = db.scalar(select(Document.id).where(Document.requirement_id == req.id, Document.id != doc.id))
    if others:
        return None
    return {'requirement_id': req.id, 'label': req.label}


def _remove_created_line(db, doc, freed, actor):
    line = created_line_of(db, doc)
    if line is None:
        fail(409, 'line_in_use', 'השורה שנוספה בשיוך משמשת מסמך אחר ולכן לא הוסרה')
    req = db.get(Requirement, line['requirement_id'])
    db.flush()
    db.delete(req)
    doc.analysis = {k: v for k, v in (doc.analysis or {}).items() if k != 'created_line'}
    audit(db, actor, 'requirement_removed', req.case_id, requirement_id=req.id, kind=req.kind,
          reason='created by a filing that was undone')


def dismiss(db, document_id, version, reason, actor):
    doc = load_document(db, document_id)
    if doc.status in FINAL_STATUSES or doc.status in ('dismissed', 'queued'):
        fail(409, 'not_assignable', 'לא ניתן לסמן את המסמך כלא רלוונטי במצבו הנוכחי')
    before = corrections.snapshot(db, doc)
    _claim_version(db, doc, version)
    _free_requirement(db, doc)
    doc.status = 'dismissed'
    # The reason is staff-only (it may name people); `explanation` is shown in the portal too.
    doc.meta = {**(doc.meta or {}), 'dismiss_reason': reason}
    explain(doc, 'dismissed')
    if doc.case_id:
        touch_case(db, doc.case_id)
    corrections.record(db, doc, before, 'dismiss', actor)
    audit(db, actor, 'document_dismissed', doc.id, reason=reason)
    db.commit()
    return doc


def reanalyze(db, document_id, version, actor):
    doc = load_document(db, document_id)
    if doc.status in FINAL_STATUSES or doc.status == 'queued':
        fail(409, 'not_assignable', 'לא ניתן לקרוא מחדש את המסמך במצבו הנוכחי')
    _claim_version(db, doc, version)
    old_case = doc.case_id
    _free_requirement(db, doc)
    doc.case_id = arrival_case_id(db, doc)
    doc.status = 'queued'
    doc.proposal = {}
    doc.analysis = {}
    doc.suggestion = {}
    doc.assigned_by = ''
    doc.explanation = ''
    doc.explanation_code = ''
    job = db.scalar(select(Job).where(Job.document_id == doc.id))
    if job is None:
        db.add(Job(document_id=doc.id))
    else:
        job.status = 'pending'
        job.attempts = 0
        job.lease_until = 0
        job.error = ''
    for case_id in {old_case, doc.case_id} - {None}:
        touch_case(db, case_id)
    audit(db, actor, 'document_reanalysis_requested', doc.id)
    db.commit()
    return doc


def _stored_facts(doc):
    """Facts for a fresh suggestion, from the stored proposal and analysis summary (no re-reading)."""
    proposal = doc.proposal or {}
    summary = doc.analysis or {}
    hits = summary.get('identifiers') or []
    identifiers = [h['value'] for h in hits if h.get('value')]
    valid = [h['value'] for h in hits if h.get('checksum_valid') and h.get('context') == 'person_id']
    owner = proposal.get('owner_identifier')
    if owner and owner not in identifiers:
        identifiers.append(owner)
    return Facts(kind=proposal.get('kind') or summary.get('kind'), year=proposal.get('year') or summary.get('year'),
                 issuer=proposal.get('issuer') or summary.get('issuer'), identifiers=identifiers,
                 valid_identifiers=valid)


def restore(db, document_id, version, actor, settings):
    """Undo "not relevant": back to the queue with its suggestion (rebuilt when it had none)."""
    doc = load_document(db, document_id)
    if doc.status != 'dismissed':
        fail(409, 'not_assignable', 'רק מסמך שסומן כלא רלוונטי אפשר להחזיר')
    _claim_version(db, doc, version)
    old_case = doc.case_id
    doc.case_id = arrival_case_id(db, doc)
    doc.requirement_id = None
    doc.assigned_by = ''
    kind = (doc.proposal or {}).get('kind')
    # The WhatsApp restriction still applies to restored WhatsApp material.
    doc.status = 'restricted' if is_restricted(doc, kind, settings) else 'needs_matching'
    explain(doc, 'restored')
    doc.meta = {k: v for k, v in (doc.meta or {}).items() if k != 'dismiss_reason'}
    if not doc.suggestion:
        sender_clients = resolve_sender(db, doc.sender).client_ids if doc.sender else []
        doc.suggestion = build_suggestion(db, doc, _stored_facts(doc), sender_clients)
    for case_id in {old_case, doc.case_id} - {None}:
        touch_case(db, case_id)
    audit(db, actor, 'document_restored', doc.id)
    db.commit()
    return doc


def reopen(db, document_id, version, reason, actor):
    """V4: an approved document goes back to review; its line back to `received`. Both the
    approval and the reopening stay in the audit."""
    doc = load_document(db, document_id)
    if doc.status != 'approved':
        fail(409, 'not_approved', 'רק מסמך שאושר אפשר לפתוח מחדש')
    if doc.version != version:
        fail(409, 'conflict', 'עובדת אחרת עדכנה את המסמך; רעננו')
    _claim_version(db, doc, version)
    req = db.get(Requirement, doc.requirement_id) if doc.requirement_id else None
    if req is not None and req.document_id == doc.id:
        req.status = 'received'
        req.version += 1
    doc.status = 'review'
    proposal = dict(doc.proposal or {})
    proposal['reopened'] = {'by': actor, 'at': time.time(), 'reason': reason,
                            'approved_by': proposal.pop('reviewed_by', None),
                            'approved_at': proposal.pop('reviewed_at', None)}
    doc.proposal = proposal
    explain(doc, 'reopened')
    if doc.case_id:
        touch_case(db, doc.case_id)     # prepared packets of the case become stale
    audit(db, actor, 'document_reopened', doc.id, requirement_id=doc.requirement_id, reason=reason)
    db.commit()
    return doc
