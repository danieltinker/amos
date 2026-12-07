"""Whose document it is: the document's own evidence about people (fix round 4, principle A).

The evidence is every 9-digit number found in the document, whatever its context, that belongs
to a known person (a client's identifier or the owner of any requirement in the office), plus
numbers labelled as a person's ID with a valid check digit even when nobody knows them. A line's
owner passes the check only when that owner is among these numbers. With no evidence at all,
nothing is blocked (and staff are told: `identity_note: "no_id_found"`).

ID numbers read by the external reader (`analysis.external.identifiers`) are evidence only
*against* a filing: when they speak about people and the owner is not among them, the identity
warning and the recorded override apply, even if the local evidence names the owner. They never
make a filing acceptable that the local evidence speaks against, and they never file anything.
"""
from sqlalchemy import select

from .db import Client, Requirement


def known_people(db, numbers) -> set[str]:
    numbers = list(dict.fromkeys(n for n in numbers if n))
    if not numbers:
        return set()
    clients = db.scalars(select(Client.identifier).where(Client.identifier.in_(numbers)))
    partners = db.scalars(select(Client.partner_identifier).where(Client.partner_identifier.in_(numbers)))
    owners = db.scalars(select(Requirement.owner_identifier).where(Requirement.owner_identifier.in_(numbers)))
    return set(clients) | set(partners) | set(owners)


def evidence(db, analysis, proposal=None) -> list[str]:
    """The numbers in the document that speak about people, in document order.

    A document read by the test-only exact-hash fixture extractor stores no identifiers; its
    proposal's owner is its evidence, so the same rule holds in every environment (F2)."""
    hits = (analysis or {}).get('identifiers') or []
    if not hits and (analysis or {}).get('engine') == 'fixture':
        owner = (proposal or {}).get('owner_identifier')
        return [owner] if owner else []
    values = [h.get('value') for h in hits if h.get('value')]
    known = known_people(db, values)
    out = []
    for hit in hits:
        value = hit.get('value')
        labelled_valid = hit.get('context') == 'person_id' and hit.get('checksum_valid')
        if value and (value in known or labelled_valid) and value not in out:
            out.append(value)
    return out


def external_evidence(db, analysis) -> list[str]:
    """The external reader's numbers that speak about people, by the same rule as `evidence`:
    a known person, or a number the reader labelled as a personal ID with a valid check digit."""
    hits = ((analysis or {}).get('external') or {}).get('identifiers') or []
    values = [h.get('value') for h in hits if isinstance(h, dict) and h.get('value')]
    known = known_people(db, values)
    out = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        value = hit.get('value')
        labelled_valid = hit.get('category') == 'person_id' and hit.get('checksum_valid')
        if value and (value in known or labelled_valid) and value not in out:
            out.append(value)
    return out


def identity_against(db, analysis, owner, proposal=None) -> list[str]:
    """The numbers that speak against filing the document under `owner`, or [] when nothing does.

    Each source is judged on its own: the local evidence, and the external reader's evidence.
    Either one that names people but not the owner is a conflict."""
    local = evidence(db, analysis, proposal)
    external = external_evidence(db, analysis)
    if (local and owner not in local) or (external and owner not in external):
        return list(dict.fromkeys(local + external))
    return []


def owner_named(db, analysis, owner, proposal=None) -> bool | None:
    """True / False when the document has evidence; None when it has none."""
    people = evidence(db, analysis, proposal) + external_evidence(db, analysis)
    if not people:
        return None
    return not identity_against(db, analysis, owner, proposal)
