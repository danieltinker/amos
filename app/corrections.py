"""Staff corrections: what a person did to a document compared with what the system proposed
(spec v0.3 section 5).

Every staff action that files, moves, reassigns, removes (unassigns), marks not relevant or
approves a document writes one `corrections` row. The row holds codes and booleans only: per
field (`kind`, `year`, `owner`, `line`) whether the person's choice equals the proposal (`None`
when the system proposed nothing for that field), a `category`, and catalog kind codes for the
confusion between the local reading, the external reader and staff. For the owner only equality
is stored, never the number.

The system's proposal is frozen at the first staff action in `analysis['system_proposal']`, so a
document that staff file and later move or approve is still compared with what the system said,
not with what the first person chose. A re-reading clears `analysis` and so starts afresh.
"""
from dataclasses import dataclass, field

from sqlalchemy import select

from .db import Case, Client, Correction, PipelineRun

CATEGORIES = ('none', 'wrong_kind', 'wrong_year', 'wrong_owner', 'wrong_line', 'missed',
              'should_not_file', 'other')
ACTIONS = ('assign', 'move', 'unassign', 'dismiss', 'approve', 'request_completion')
# Most significant first: used when one document has several corrections.
SEVERITY = ('should_not_file', 'wrong_owner', 'wrong_kind', 'wrong_year', 'wrong_line', 'other', 'missed', 'none')
FILED_STATUSES = ('review', 'needs_completion', 'approved')


@dataclass
class Snapshot:
    """The document as the person found it, taken before the action changes anything."""
    document_id: str
    prior: str                          # auto | staff | none
    prior_requirement_id: str | None
    proposed: dict = field(default_factory=dict)   # kind, year, owner, line
    kind_local: str | None = None
    kind_reader: str | None = None
    year_local: int | None = None
    year_reader: int | None = None


def _proposed_from_system(db, doc) -> dict:
    """What the system proposed: the stored proposal, then the suggestion, then an automatic filing."""
    proposal = doc.proposal or {}
    suggestion = doc.suggestion or {}
    owner = proposal.get('owner_identifier') or suggestion.get('owner_identifier')
    if not owner and suggestion.get('client_id'):
        client = db.get(Client, suggestion['client_id'])
        owner = client.identifier if client else None
    line = suggestion.get('requirement_id')
    if doc.assigned_by == 'auto' and doc.requirement_id and doc.status in FILED_STATUSES:
        line = doc.requirement_id
    return {'kind': proposal.get('kind') or suggestion.get('kind'),
            'year': proposal.get('year') or suggestion.get('year'),
            'owner': owner, 'line': line}


def snapshot(db, doc) -> Snapshot:
    analysis = doc.analysis or {}
    filed = bool(doc.requirement_id) and doc.status in FILED_STATUSES
    if not filed:
        prior = 'none'
    elif doc.assigned_by == 'auto':
        prior = 'auto'
    else:
        prior = 'staff'
    frozen = analysis.get('system_proposal')
    proposed = dict(frozen) if isinstance(frozen, dict) else _proposed_from_system(db, doc)
    external = analysis.get('external') or {}
    reader_ok = bool(external.get('ok'))
    engine_kind = analysis.get('kind')
    if analysis.get('engine') == 'fixture':
        engine_kind = (doc.proposal or {}).get('kind')
    return Snapshot(document_id=doc.id, prior=prior, prior_requirement_id=doc.requirement_id if filed else None,
                    proposed=proposed, kind_local=engine_kind,
                    kind_reader=external.get('kind') if reader_ok else None,
                    year_local=analysis.get('year') if analysis.get('engine') != 'fixture'
                    else (doc.proposal or {}).get('year'),
                    year_reader=external.get('year') if reader_ok else None)


def _equal(proposed, chosen):
    if proposed in (None, '') or chosen in (None, ''):
        return None
    return str(proposed) == str(chosen)


def categorize(action, prior, equal: dict) -> str:
    if prior == 'auto' and action in ('move', 'unassign', 'dismiss'):
        return 'should_not_file'
    if action == 'unassign':
        return 'none'               # a person undid a person's filing
    if action == 'dismiss':
        # The system thought it belonged somewhere; a person said it is not relevant.
        return 'other' if equal.get('had_target') else 'none'
    for key, category in (('owner', 'wrong_owner'), ('kind', 'wrong_kind'), ('year', 'wrong_year'),
                          ('line', 'wrong_line')):
        if equal.get(key) is False:
            return category
    if equal.get('owner') is None and equal.get('line') is None:
        return 'missed'
    return 'none'


def _wrong_stages(snap, category, equal, kind, year) -> list[str]:
    stages = []
    if (snap.kind_local and kind and snap.kind_local != kind) or (
            snap.year_local and year and str(snap.year_local) != str(year)):
        stages.append('local')
    if (snap.kind_reader and kind and snap.kind_reader != kind) or (
            snap.year_reader and year and str(snap.year_reader) != str(year)):
        stages.append('reader')
    if equal.get('owner') is False:
        stages.append('owner')
    if category == 'should_not_file' or equal.get('line') is False:
        stages.append('filing')
    if category == 'missed':
        stages.append('not_found')
    return stages


def latest_run_id(db, document_id):
    return db.scalar(select(PipelineRun.id).where(PipelineRun.document_id == document_id)
                     .order_by(PipelineRun.started_at.desc(), PipelineRun.attempt.desc()).limit(1))


def record(db, doc, snap: Snapshot, action, actor, *, kind=None, year=None, owner=None, requirement_id=None,
           partner_suspected=False):
    """Add one correction row (the caller commits). `kind`, `year`, `owner` and `requirement_id`
    are what the person chose; all None for an action that chooses nothing (unassign, dismiss)."""
    proposed = snap.proposed
    chooses = action in ('assign', 'move', 'approve', 'request_completion')
    equal = {'kind': _equal(proposed.get('kind'), kind) if chooses else None,
             'year': _equal(proposed.get('year'), year) if chooses else None,
             'owner': _equal(proposed.get('owner'), owner) if chooses else None,
             'line': _equal(proposed.get('line'), requirement_id) if chooses else None,
             'had_target': bool(proposed.get('owner') or proposed.get('line'))}
    category = categorize(action, snap.prior, equal)
    row = Correction(document_id=doc.id, run_id=latest_run_id(db, doc.id), actor_id=actor, action=action,
                     kind_equal=equal['kind'], year_equal=equal['year'], owner_equal=equal['owner'],
                     line_equal=equal['line'], category=category, prior=snap.prior,
                     kind_local=snap.kind_local, kind_reader=snap.kind_reader,
                     kind_staff=kind if chooses else None,
                     wrong_stages=_wrong_stages(snap, category, equal, kind if chooses else None,
                                                year if chooses else None),
                     partner_suspected=bool(partner_suspected))
    db.add(row)
    # Freeze the system's proposal so later actions compare with it, not with a person's choice.
    if not isinstance((doc.analysis or {}).get('system_proposal'), dict):
        doc.analysis = {**(doc.analysis or {}), 'system_proposal': dict(proposed)}
    return row


def partner_suspected(db, doc, client) -> bool:
    """Staff filed this under a client with no partner entered, and the document's person ID
    (labelled, valid check digit) belongs to nobody known: probably the partner, not yet entered."""
    from .identity import known_people
    if client is None or client.partner_identifier:
        return False
    hits = (doc.analysis or {}).get('identifiers') or []
    people = {h.get('value') for h in hits if h.get('context') == 'person_id' and h.get('checksum_valid')
              and h.get('value')}
    if not people:
        return False
    return bool(people - known_people(db, people))


def worst(categories) -> str:
    """The most significant category of a document's corrections."""
    present = set(categories)
    for category in SEVERITY:
        if category in present:
            return category
    return 'none'


def approve_choice(db, requirement):
    """The values a person confirms by approving a document on `requirement`."""
    case = db.get(Case, requirement.case_id)
    return {'kind': requirement.kind, 'year': case.year if case else None,
            'owner': requirement.owner_identifier, 'requirement_id': requirement.id}
