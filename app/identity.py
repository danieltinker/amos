"""Whose document it is: the document's own evidence about people (fix round 4, principle A).

The evidence is every 9-digit number found in the document, whatever its context, that belongs
to a known person (a client's identifier or the owner of any requirement in the office), plus
numbers labelled as a person's ID with a valid check digit even when nobody knows them. A line's
owner passes the check only when that owner is among these numbers. With no evidence at all,
nothing is blocked (and staff are told: `identity_note: "no_id_found"`).
"""
from sqlalchemy import select

from .db import Client, Requirement


def known_people(db, numbers) -> set[str]:
    numbers = list(dict.fromkeys(n for n in numbers if n))
    if not numbers:
        return set()
    clients = db.scalars(select(Client.identifier).where(Client.identifier.in_(numbers)))
    owners = db.scalars(select(Requirement.owner_identifier).where(Requirement.owner_identifier.in_(numbers)))
    return set(clients) | set(owners)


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


def owner_named(db, analysis, owner, proposal=None) -> bool | None:
    """True / False when the document has evidence; None when it has none."""
    people = evidence(db, analysis, proposal)
    if not people:
        return None
    return owner in people
