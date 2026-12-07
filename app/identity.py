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

# A number seen only in these roles is not the person the document is about (an employer, a
# deductions file, a company). The local analyzer's contexts, then the external reader's categories.
NON_PERSON_CONTEXTS = frozenset({'employer', 'deductions_file', 'company'})
NON_PERSON_CATEGORIES = frozenset({'employer_or_business', 'deductions_file', 'policy_or_account'})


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


def _only_in_roles(hits, value, key, roles) -> bool:
    found = [h.get(key) for h in hits if isinstance(h, dict) and h.get('value') == value]
    return bool(found) and all(role in roles for role in found)


def person_numbers(analysis, numbers, external=False) -> list[str]:
    """`numbers` without those that appear only as an employer, deductions file or company (local)
    or only in such a category (the external reader): those are not the document's person."""
    if external:
        hits = ((analysis or {}).get('external') or {}).get('identifiers') or []
        return [n for n in numbers if not _only_in_roles(hits, n, 'category', NON_PERSON_CATEGORIES)]
    hits = (analysis or {}).get('identifiers') or []
    return [n for n in numbers if not _only_in_roles(hits, n, 'context', NON_PERSON_CONTEXTS)]


def single_owner(analysis, proposal=None) -> bool:
    """A form issued to one person: the judge's `second_person` list (read here, not changed)."""
    from .judge import SINGLE_OWNER_KINDS
    kind = (analysis or {}).get('kind') or (proposal or {}).get('kind')
    return kind in SINGLE_OWNER_KINDS


def identity_against(db, analysis, owner, proposal=None, strict=False) -> list[str]:
    """The numbers that speak against filing the document under `owner`, or [] when nothing does.

    Each source is judged on its own: the local evidence, and the external reader's evidence.
    Either one that names people but not the owner is a conflict.

    `strict` (a person's click: filing, approving, a completion request, and what the suggestion
    pre-fills and warns about) also counts as a conflict, for either source:

    - the owner is not among them as a person (a number seen only as an employer, deductions file
      or company is not the owner: verification of 7de834c, W20), or
    - on a form issued to one person, it names more than one person, for example both people of a
      couple's file, or a third person and the partner as spouse (W19, W20; the judge's
      `second_person` holds the same documents from automatic filing, under its own switch; automatic
      filing keeps calling this without `strict`)."""
    local = evidence(db, analysis, proposal)
    external = external_evidence(db, analysis)
    one = single_owner(analysis, proposal)
    for found, is_external in ((local, False), (external, True)):
        if not found:
            continue
        if not strict:
            if owner not in found:
                return list(dict.fromkeys(local + external))
            continue
        people = person_numbers(analysis, found, external=is_external)
        if owner not in people or (one and len(people) > 1):
            return list(dict.fromkeys(local + external))
    return []


def owner_named(db, analysis, owner, proposal=None) -> bool | None:
    """True / False when the document has evidence; None when it has none."""
    people = evidence(db, analysis, proposal) + external_evidence(db, analysis)
    if not people:
        return None
    return not identity_against(db, analysis, owner, proposal)
