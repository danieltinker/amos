"""Response shapes shared by several routers.

Client (portal) sessions get a fixed whitelist; `suggestion`, `analysis`, `meta`,
`sender` and `assigned_by` are staff-only and never serialised for them.
"""
from types import SimpleNamespace

from sqlalchemy import select

from ..contracts import KINDS
from ..db import Case, Client, Contact, Document, Grant, Requirement
from ..filing import issuer_compatible
from ..identity import evidence, identity_against
from ..security import staff_profile

SYSTEM_NAME = 'המערכת'
SYSTEM_ACTORS = {'worker', 'auto', 'connector', 'system'}

CLIENT_DOCUMENT_FIELDS = ['id', 'case_id', 'filename', 'mime', 'pages', 'source', 'status',
                          'requirement_id', 'version', 'created_at', 'explanation']
CLIENT_PUBLIC_FIELDS = ['id', 'name', 'identifier', 'entity_type', 'sector', 'occupation', 'phone',
                        'email', 'license', 'version', 'partner_identifier', 'partner_name']


from ..triage import DISMISSED_EXPLANATION as PORTAL_DISMISSED


PORTAL_NEUTRAL_CODES = {'identity_conflict', 'several_candidates'}
PORTAL_UNDER_REVIEW = 'הקובץ התקבל, והמשרד יבדוק אותו'


def dismiss_reason(d):
    return (d.meta or {}).get('dismiss_reason') if d.status == 'dismissed' else None


def serialize_doc(d, client=False):
    out = {k: getattr(d, k) for k in CLIENT_DOCUMENT_FIELDS}
    if client and d.status == 'dismissed':
        # Rows dismissed before v0.2 integration carried the staff reason in `explanation`.
        out['explanation'] = PORTAL_DISMISSED
    elif client and d.explanation_code in PORTAL_NEUTRAL_CODES:
        # These would tell the client the file names someone else.
        out['explanation'] = PORTAL_UNDER_REVIEW
    if not client:
        out.update(proposal=d.proposal, sha256=d.sha256, byte_count=d.byte_count, supersedes=d.supersedes,
                   channel=d.channel, entry=d.entry, assigned_by=d.assigned_by,
                   explanation_code=d.explanation_code)
    return out


REQUIREMENT_FIELDS = ['id', 'kind', 'label', 'issuer', 'status', 'reason', 'document_id', 'version', 'occurrence']


def pending_client_request(r):
    if not r.client_request:
        return None
    return {'text': r.client_request, 'at': r.client_request_at}


def requirement_view(r, client_view=False):
    """A requirement inside case data. The owner identifier is staff-only."""
    out = {k: getattr(r, k) for k in REQUIREMENT_FIELDS}
    if not client_view:
        out['owner_identifier'] = r.owner_identifier
    out['pending_client_request'] = pending_client_request(r)
    return out


MOVED_RECEIPT = 'הקובץ התקבל, והמשרד העביר אותו לטיפול. אין צורך בפעולה נוספת'


def client_may_open(db, contact_id, d) -> bool:
    """Principle C: a client opens only (1) what that contact uploaded and (2) documents filed to a
    line of a case it may view AND already approved by the office."""
    if d.contact_id == contact_id:
        return True
    if not d.case_id or not d.requirement_id or d.status != 'approved':
        return False
    grant = db.scalar(select(Grant).where(Grant.contact_id == contact_id, Grant.case_id == d.case_id))
    return bool(grant and grant.can_view_documents)


def visible_documents(db, case_id, viewer=None):
    """The case's documents for staff. For a client contact (principle C): its own uploads into
    this case (a moved one as a neutral receipt) and approved filed documents when it may view."""
    query = select(Document).where(Document.case_id == case_id).order_by(Document.created_at.desc())
    if viewer is None:
        return list(db.scalars(query))
    docs = [d for d in db.scalars(query) if client_may_open(db, viewer, d)]
    moved = db.scalars(select(Document).where(Document.contact_id == viewer, Document.case_id != case_id))
    docs += [d for d in moved if (d.meta or {}).get('moved_from_case') == case_id]
    return docs


def client_document(d, case_id):
    """The client's line for one of its documents; a moved upload names nobody."""
    out = serialize_doc(d, client=True)
    if d.case_id != case_id:
        out.update(case_id=case_id, status='moved', requirement_id=None, explanation=MOVED_RECEIPT)
    return out


def case_data(db,c,client_view=False,viewer=None):
    customer=db.get(Client,c.client_id)
    reqs=list(db.scalars(select(Requirement).where(Requirement.case_id==c.id)))
    docs=visible_documents(db,c.id,viewer if client_view else None)
    requirements=[requirement_view(r,client_view) for r in reqs]
    if client_view and viewer is not None:
        # A line names its document only when this client session may open it (principle C).
        for view,r in zip(requirements,reqs):
            held=db.get(Document,r.document_id) if r.document_id else None
            if held is None or not client_may_open(db,viewer,held):
                view['document_id']=None
    result={'id':c.id,'client_id':c.client_id,'name':customer.name,'year':c.year,'version':c.version,'closed':c.closed,
            'requirements':requirements,
            'documents':[client_document(d,c.id) if client_view else serialize_doc(d) for d in docs],
            'missing':sum(r.status in ['missing','needs_completion'] for r in reqs),
            'received':sum(r.status in ['received','approved'] for r in reqs),'total':len(reqs),
            'approved':sum(r.status in ['approved','not_required'] for r in reqs)}
    if not client_view:
        kinds=['mandatory_insurance','comprehensive_insurance','vehicle_license'] if customer.sector=='services' else ['arnona','business_insurance'] if customer.sector=='shop' else []
        result.update(profit_agorot=c.profit_agorot,profit_source=c.profit_source,
            suggestions=[{'kind':k,'label':KINDS[k]} for k in kinds if not any(r.kind==k for r in reqs)]
                        if c.profit_agorot is not None and c.profit_agorot>7_000_000 else [],
            client={k:getattr(customer,k) for k in CLIENT_PUBLIC_FIELDS})
    return result


def client_brief(client):
    if not client:
        return None
    out = {'id': client.id, 'name': client.name, 'identifier': client.identifier}
    if client.partner_identifier:
        # Staff only (suggestions, inbox): a couple's file accepts the partner's lines too.
        out['partner_identifier'] = client.partner_identifier
    return out


def requirement_brief(r):
    """Staff view of one requirement with its case id."""
    return {'case_id': r.case_id} | requirement_view(r)


def can_view_documents(db, contact, client_id=None):
    """Whether the contact may view documents in the client's cases (its enrolled client by default)."""
    client_id = client_id or contact.client_id
    query = select(Grant.can_view_documents).where(Grant.contact_id == contact.id)
    if client_id:
        query = query.join(Case, Case.id == Grant.case_id).where(Case.client_id == client_id)
    return any(db.scalars(query))


def contact_data(db, contact, client_id=None):
    """The one contact shape used by every endpoint."""
    return {'id': contact.id, 'name': contact.name, 'phone': contact.phone, 'email': contact.email,
            'active': contact.active, 'can_view_documents': can_view_documents(db, contact, client_id),
            'client_id': contact.client_id, 'created_at': contact.created_at}


def actor_name(db, actor):
    """A readable name for an audit/filing actor id, resolved on the server."""
    if not actor:
        return None
    if actor in SYSTEM_ACTORS:
        return SYSTEM_NAME
    contact = db.get(Contact, actor)
    if contact:
        return contact.name
    name = staff_profile(db, SimpleNamespace(role='staff', actor_id=actor))['display_name']
    return name or actor


def document_sender_label(db, d):
    """Who sent it: the portal contact's name for a portal upload (V11b), else from the address."""
    if d.contact_id and not d.sender:
        contact = db.get(Contact, d.contact_id)
        if contact:
            return contact.name
    return sender_label(db, d.sender)


def sender_label(db, address):
    """A contact's or client's name for a sender address, else the address itself."""
    if not address:
        return ''
    column = Contact.email if '@' in address else Contact.phone
    contact = db.scalar(select(Contact).where(column == address))
    if contact:
        return contact.name
    from ..senders import resolve_sender
    match = resolve_sender(db, address)
    if len(match.client_ids) == 1:
        client = db.get(Client, match.client_ids[0])
        return client.name if client else address
    return address


def document_issuer(d):
    """The issuer the document names, as read (proposal first, then the analysis summary)."""
    return (d.proposal or {}).get('issuer') or (d.analysis or {}).get('issuer') or None


def option_view(r):
    return {'requirement_id': r.id, 'label': r.label, 'issuer': r.issuer, 'status': r.status,
            'case_id': r.case_id, 'occurrence': r.occurrence}


def open_requirements(db, case_id, kind, owner):
    """Every requirement of this kind (and owner) in the case that is not waived."""
    query = select(Requirement).where(Requirement.case_id == case_id, Requirement.kind == kind,
                                      Requirement.status != 'not_required').order_by(Requirement.issuer, Requirement.id)
    if owner:
        query = query.where(Requirement.owner_identifier == owner)
    return list(db.scalars(query))


def requirement_options(db, suggestion, client, issuer=None):
    """The lines staff may choose from: listed when the choice is not unique, or when the single
    line expects another issuer than the one the document names (an unknown issuer fits any)."""
    case_id = suggestion.get('case_id')
    kind = suggestion.get('kind')
    if not case_id or not kind:
        return []
    owner = suggestion.get('owner_identifier') or (client.identifier if client else None)
    reqs = open_requirements(db, case_id, kind, owner)
    differs = bool(issuer) and len(reqs) == 1 and not issuer_compatible(reqs[0].issuer, issuer)
    if len(reqs) >= 2 or differs:
        return [option_view(r) for r in reqs]
    return []


TAKEN_REASON = 'כבר התקבל מסמך לפריט זה ברשימה'


def holder_brief(doc):
    return {'document_id': doc.id, 'filename': doc.filename, 'status': doc.status, 'created_at': doc.created_at}


def live_suggestion(db, suggestion, document_id):
    """The stored suggestion, with its action decided from the line's state now (round 3): a line
    filled since then turns `assign` into `slot_taken` with `existing`; a line freed since then turns
    `slot_taken` back into `assign`."""
    if not suggestion or suggestion.get('action') not in ('assign', 'slot_taken'):
        return suggestion
    req = db.get(Requirement, suggestion.get('requirement_id')) if suggestion.get('requirement_id') else None
    if req is None:
        return suggestion
    live = dict(suggestion)
    reasons = [r for r in suggestion.get('reasons', []) if r != TAKEN_REASON]
    holder = db.get(Document, req.document_id) if req.document_id and req.document_id != document_id else None
    if holder is not None:
        live.update(action='slot_taken', existing=holder_brief(holder), reasons=reasons + [TAKEN_REASON])
    else:
        live.update(action='assign', existing=None, reasons=reasons)
    return live


def live_explanation(d, live):
    """(code, sentence) for staff, kept true when the suggested line changed after reading."""
    from ..explanations import text
    # "already received" only while the line really holds another document (V11d).
    if live and live.get('action') == 'slot_taken':
        return 'slot_taken', text('slot_taken')
    if d.explanation_code == 'slot_taken':
        return 'line_free', text('line_free')
    return d.explanation_code, d.explanation


def suggestion_view(db, suggestion, issuer=None):
    if not suggestion:
        return None
    client = db.get(Client, suggestion['client_id']) if suggestion.get('client_id') else None
    kind = suggestion.get('kind')
    extra = {}
    if suggestion.get('both_people'):
        # Both people of a couple's file are named: the screen asks which of the two (W19).
        extra = {'both_people': True, 'owners': list(suggestion.get('owners') or [])}
    return extra | {'action': suggestion.get('action', ''), 'confidence': suggestion.get('confidence', ''),
            'client': client_brief(client), 'case_id': suggestion.get('case_id'),
            'requirement_id': suggestion.get('requirement_id'), 'kind': kind,
            'kind_label': KINDS.get(kind) if kind else None, 'year': suggestion.get('year'),
            'owner_identifier': suggestion.get('owner_identifier'),
            'reasons': list(suggestion.get('reasons', [])),
            'document_issuer': issuer,
            'requirement_options': requirement_options(db, suggestion, client, issuer),
            'candidates': candidate_briefs(db, suggestion.get('candidates') or []),
            'hints': hint_briefs(db, suggestion.get('hints')),
            'existing': suggestion.get('existing')}


def candidate_briefs(db, client_ids):
    """`[{id, name, identifier}]` for the clients a suggestion leaves to choose from, in order."""
    out = []
    for client_id in client_ids:
        client = db.get(Client, client_id)
        if client:
            out.append(client_brief(client))
    return out


def _line_owner(db, requirement_id):
    req = db.get(Requirement, requirement_id) if requirement_id else None
    if not req:
        return None
    case = db.get(Case, req.case_id)
    client = db.get(Client, case.client_id) if case else None
    return req.owner_identifier, client.name if client else req.owner_identifier


def _target_owner(db, d):
    """(owner identifier, display name) to check the document's ID numbers against: the line it is
    filed under; else the line staff chose at upload; else, when it names someone other than the
    client it came in for, that client; else what the suggestion points to."""
    filed = _line_owner(db, d.requirement_id)
    if filed:
        return filed
    hinted = _line_owner(db, (d.meta or {}).get('hint_requirement_id'))
    if hinted:
        return hinted
    suggestion = d.suggestion or {}
    if suggestion.get('identity_conflict'):
        from ..filing import arrival_client
        arrival = db.get(Client, arrival_client(db, d) or '')
        if arrival:
            return arrival.identifier, arrival.name
    suggested = _line_owner(db, suggestion.get('requirement_id'))
    if suggested:
        return suggested
    client = db.get(Client, suggestion['client_id']) if suggestion.get('client_id') else None
    if client:
        return suggestion.get('owner_identifier') or client.identifier, client.name
    return None, None


def identity_warning(db, d):
    """`{text, identifiers: [{value, client}]}` when the document's own ID numbers do not include
    the owner of the line it is filed under or suggested for (V1); otherwise None."""
    owner, name = _target_owner(db, d)
    if owner is None:
        return None
    # Local evidence and the external reader's numbers are judged separately (app/identity.py).
    people = identity_against(db, d.analysis, owner, d.proposal, strict=True)
    if not people:
        return None
    identifiers = []
    for value in people:
        client = db.scalar(select(Client).where(Client.identifier == value))
        identifiers.append({'value': value, 'client': {'id': client.id, 'name': client.name} if client else None})
    if owner in people:
        # A form issued to one person names two people (both of a couple's file, or a third person).
        text = f'במסמך מופיעים מספרי הזהות של שני אנשים או יותר ({", ".join(people)}); צריך לבחור על שם מי המסמך'
    else:
        text = f'במסמך מופיעה ת״ז {", ".join(people)}, ולא ת״ז של {name} ({owner})'
    override = (d.analysis or {}).get('identity_override')
    override_view = None
    if override:
        override_view = {'reason': override.get('reason'), 'by': override.get('by'),
                         'by_name': actor_name(db, override.get('by')), 'at': override.get('at')}
    return {'text': text, 'identifiers': identifiers, 'override': override_view}


def identity_note(db, d):
    """`"no_id_found"` when the document gives no evidence about people at all (principle A)."""
    if d.status == 'queued' or not d.analysis:
        return None
    return None if evidence(db, d.analysis, d.proposal) else 'no_id_found'


def hint_briefs(db, hints):
    out = []
    for hint in hints or []:
        client = db.get(Client, hint.get('client_id'))
        if client:
            out.append({'client': client_brief(client), 'reason': hint.get('reason')})
    return out


def filed_reasons(db, d) -> list[str]:
    """Why a filed document is where it is (V6): the analyzer's reasons, or who filed it."""
    if not d.requirement_id or d.status not in ('review', 'needs_completion', 'approved'):
        return []
    if d.assigned_by == 'auto':
        return list((d.analysis or {}).get('filed_reasons') or [])
    if d.assigned_by:
        return [f'שויך לתיק על ידי {actor_name(db, d.assigned_by)}']
    return []


def effective_kind_year(d):
    """Kind/year as staff corrected them, else as proposed."""
    proposal = d.proposal or {}
    correction = proposal.get('staff_correction') or {}
    return correction.get('kind', proposal.get('kind')), correction.get('year', proposal.get('year'))


def inbox_item(db, d):
    """One row of GET /api/inbox (staff only)."""
    case = db.get(Case, d.case_id) if d.case_id else None
    client = db.get(Client, case.client_id) if case else None
    requirement = db.get(Requirement, d.requirement_id) if d.requirement_id else None
    kind, year = effective_kind_year(d)
    if year is None and case is not None and requirement is not None:
        year = case.year
    live = live_suggestion(db, d.suggestion, d.id)
    explanation_code, explanation = live_explanation(d, live)
    return {'id': d.id, 'filename': d.filename, 'pages': d.pages, 'mime': d.mime, 'status': d.status,
            'version': d.version, 'channel': d.channel, 'source': d.source, 'entry': d.entry,
            'sender': d.sender, 'sender_label': document_sender_label(db, d), 'created_at': d.created_at,
            'kind': kind, 'kind_label': KINDS.get(kind) if kind else None, 'year': year,
            'client': client_brief(client), 'case_id': d.case_id, 'requirement_id': d.requirement_id,
            'requirement_label': requirement.label if requirement else None, 'assigned_by': d.assigned_by,
            'suggestion': suggestion_view(db, live, document_issuer(d)), 'explanation': explanation,
            'meta': d.meta or {}, 'dismiss_reason': dismiss_reason(d), 'explanation_code': explanation_code,
            'identity_warning': identity_warning(db, d), 'identity_note': identity_note(db, d),
            'filed_reasons': filed_reasons(db, d), 'assigned_by_name': actor_name(db, d.assigned_by),
            'reviewed_by_name': actor_name(db, (d.proposal or {}).get('reviewed_by')),
            'readable_pages': (d.analysis or {}).get('readable_pages')}
