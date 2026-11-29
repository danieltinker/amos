"""Authorised contacts and their case grants (spec §7 Clients and contacts)."""
from sqlalchemy import select

from .db import Case, Contact, Grant


def enrolled_contacts(db, client_id):
    return list(db.scalars(select(Contact).where(Contact.client_id == client_id)))


def ensure_grant(db, contact_id, case_id, can_view_documents):
    """Create the grant, or widen view permission on an existing one. Never narrows."""
    grant = db.scalar(select(Grant).where(Grant.contact_id == contact_id, Grant.case_id == case_id))
    if grant is None:
        db.add(Grant(contact_id=contact_id, case_id=case_id, can_view_documents=can_view_documents))
        return True
    if can_view_documents and not grant.can_view_documents:
        grant.can_view_documents = True
    return False


def view_permission(db, contact_id, client_id):
    """Whether the contact may view documents in this client's cases, from its existing grants."""
    rows = db.scalars(select(Grant.can_view_documents).join(Case, Case.id == Grant.case_id)
                      .where(Grant.contact_id == contact_id, Case.client_id == client_id))
    return any(rows)


def grant_enrolled_contacts(db, case):
    """A new case copies grants from the client's enrolled contacts."""
    for contact in enrolled_contacts(db, case.client_id):
        ensure_grant(db, contact.id, case.id, view_permission(db, contact.id, case.client_id))


def grant_open_cases(db, contact, client_id, can_view_documents):
    cases = db.scalars(select(Case).where(Case.client_id == client_id, Case.closed == False))  # noqa: E712
    for case in cases:
        ensure_grant(db, contact.id, case.id, can_view_documents)


def contacts_for_client(db, client_id):
    """Contacts enrolled for the client or granted any of its cases."""
    case_ids = select(Case.id).where(Case.client_id == client_id)
    granted = select(Grant.contact_id).where(Grant.case_id.in_(case_ids))
    return list(db.scalars(select(Contact).where((Contact.client_id == client_id) | Contact.id.in_(granted))
                           .order_by(Contact.created_at)))


def grants_for(db, contact_id, client_id):
    case_ids = select(Case.id).where(Case.client_id == client_id)
    return list(db.scalars(select(Grant).where(Grant.contact_id == contact_id, Grant.case_id.in_(case_ids))))
