"""Response shapes shared by several routers.

Client (portal) sessions get a fixed whitelist; `suggestion`, `analysis`, `meta`,
`sender` and `assigned_by` are staff-only and never serialised for them.
"""
from types import SimpleNamespace

from sqlalchemy import select

from ..contracts import KINDS
from ..db import Case, Client, Contact, Document, Grant, Requirement
from ..filing import issuer_compatible
from ..security import staff_profile

SYSTEM_NAME = 'המערכת'
SYSTEM_ACTORS = {'worker', 'auto', 'connector', 'system'}

CLIENT_DOCUMENT_FIELDS = ['id', 'case_id', 'filename', 'mime', 'pages', 'source', 'status',
                          'requirement_id', 'version', 'created_at', 'explanation']
CLIENT_PUBLIC_FIELDS = ['id', 'name', 'identifier', 'entity_type', 'sector', 'occupation', 'phone',
                        'email', 'license', 'version']


from ..triage import DISMISSED_EXPLANATION as PORTAL_DISMISSED


def dismiss_reason(d):
    return (d.meta or {}).get('dismiss_reason') if d.status == 'dismissed' else None


def serialize_doc(d, client=False):
    out = {k: getattr(d, k) for k in CLIENT_DOCUMENT_FIELDS}
    if client and d.status == 'dismissed':
        # Rows dismissed before v0.2 integration carried the staff reason in `explanation`.
        out['explanation'] = PORTAL_DISMISSED
    if not client:
        out.update(proposal=d.proposal, sha256=d.sha256, byte_count=d.byte_count, supersedes=d.supersedes,
                   channel=d.channel, entry=d.entry, assigned_by=d.assigned_by)
    return out


REQUIREMENT_FIELDS = ['id', 'kind', 'label', 'issuer', 'status', 'reason', 'document_id', 'version']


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


def case_data(db,c,client_view=False):
    customer=db.get(Client,c.client_id)
    reqs=list(db.scalars(select(Requirement).where(Requirement.case_id==c.id)))
    docs=list(db.scalars(select(Document).where(Document.case_id==c.id).order_by(Document.created_at.desc())))
    requirements=[requirement_view(r,client_view) for r in reqs]
    result={'id':c.id,'client_id':c.client_id,'name':customer.name,'year':c.year,'version':c.version,'closed':c.closed,
            'requirements':requirements,'documents':[serialize_doc(d,client_view) for d in docs],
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
    return {'id': client.id, 'name': client.name, 'identifier': client.identifier}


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
            'case_id': r.case_id}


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


def suggestion_view(db, suggestion, issuer=None):
    if not suggestion:
        return None
    client = db.get(Client, suggestion['client_id']) if suggestion.get('client_id') else None
    kind = suggestion.get('kind')
    return {'action': suggestion.get('action', ''), 'confidence': suggestion.get('confidence', ''),
            'client': client_brief(client), 'case_id': suggestion.get('case_id'),
            'requirement_id': suggestion.get('requirement_id'), 'kind': kind,
            'kind_label': KINDS.get(kind) if kind else None, 'year': suggestion.get('year'),
            'owner_identifier': suggestion.get('owner_identifier'),
            'reasons': list(suggestion.get('reasons', [])),
            'document_issuer': issuer,
            'requirement_options': requirement_options(db, suggestion, client, issuer)}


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
    return {'id': d.id, 'filename': d.filename, 'pages': d.pages, 'mime': d.mime, 'status': d.status,
            'version': d.version, 'channel': d.channel, 'source': d.source, 'entry': d.entry,
            'sender': d.sender, 'sender_label': sender_label(db, d.sender), 'created_at': d.created_at,
            'kind': kind, 'kind_label': KINDS.get(kind) if kind else None, 'year': year,
            'client': client_brief(client), 'case_id': d.case_id, 'requirement_id': d.requirement_id,
            'requirement_label': requirement.label if requirement else None, 'assigned_by': d.assigned_by,
            'suggestion': suggestion_view(db, d.suggestion, document_issuer(d)), 'explanation': d.explanation,
            'meta': d.meta or {}, 'dismiss_reason': dismiss_reason(d), 'assigned_by_name': actor_name(db, d.assigned_by),
            'reviewed_by_name': actor_name(db, (d.proposal or {}).get('reviewed_by')),
            'readable_pages': (d.analysis or {}).get('readable_pages')}
