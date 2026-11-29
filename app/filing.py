"""Where a document may go, whose it is, and what to suggest (spec §6.4).

Pure decisions over the database; `pipeline.process_job` and the triage endpoints call
these. Nothing here sends bytes anywhere.
"""
from dataclasses import dataclass, field

from sqlalchemy import select

from .analysis.types import normalize
from .contracts import KINDS
from .db import Case, Client, Contact, Grant, Requirement

AUTO_OWNER_BASES = ('identifier_in_document', 'fixture')
MIN_NAME_LENGTH = 4


@dataclass
class Scope:
    case_ids: list[str]
    automatic: bool
    basis: str          # 'case' | 'contact' | 'office' | 'unauthorised_sender'


@dataclass
class Facts:
    """What was found in the document, whatever engine found it."""
    kind: str | None = None
    year: int | None = None
    issuer: str | None = None
    identifiers: list[str] = field(default_factory=list)        # every identifier seen
    valid_identifiers: list[str] = field(default_factory=list)  # personal ids with a valid check digit
    text: str = ''                                              # normalised page text, memory only


def open_case_ids(db) -> list[str]:
    return list(db.scalars(select(Case.id).where(Case.closed == False)))  # noqa: E712


def scope_for(db, doc) -> Scope:
    """The scope table of §6.4, row by row."""
    if doc.case_id:
        return Scope([doc.case_id], True, 'case')
    if doc.contact_id:
        granted = select(Grant.case_id).where(Grant.contact_id == doc.contact_id)
        case_ids = list(db.scalars(select(Case.id).where(Case.id.in_(granted))))
        return Scope(case_ids, True, 'contact')
    if doc.source == 'office':
        return Scope(open_case_ids(db), True, 'office')
    return Scope(open_case_ids(db), False, 'unauthorised_sender')


def known_identifiers(db, case_ids, identifiers) -> set[str]:
    """Identifiers that are a requirement owner or the client of a case in scope."""
    if not case_ids or not identifiers:
        return set()
    owners = db.scalars(select(Requirement.owner_identifier).where(
        Requirement.case_id.in_(case_ids), Requirement.owner_identifier.in_(identifiers)))
    clients = db.scalars(select(Client.identifier).join(Case, Case.client_id == Client.id).where(
        Case.id.in_(case_ids), Client.identifier.in_(identifiers)))
    return set(owners) | set(clients)


def resolve_owner(db, scope: Scope, identifiers) -> tuple[str | None, list[str]]:
    """Exactly one known identifier is the owner; none or several means no owner."""
    found = sorted(known_identifiers(db, scope.case_ids, list(dict.fromkeys(identifiers))))
    if len(found) == 1:
        return found[0], found
    return None, found


def is_restricted(doc, kind, settings) -> bool:
    """WhatsApp material of unknown or sensitive kind never files automatically."""
    return doc.source == 'whatsapp' and (kind is None or kind in settings.whatsapp_restricted_kinds)


def issuer_compatible(expected: str | None, found: str | None) -> bool:
    """A requirement without an issuer accepts any; otherwise the document must name the same
    issuer (compared after Hebrew normalisation: quotes, dashes, niqqud, case and spacing)."""
    if not expected:
        return True
    if not found:
        return False
    return normalize(expected) == normalize(found)


def find_slot(db, doc, proposal, case_ids):
    """The one requirement this proposal may fill automatically, or (None, Hebrew reason)."""
    if any(f.page > doc.pages or f.target_code for f in proposal.fields):
        return None, 'הפניית מקור או מיפוי יעד לא תקינים; נדרשת בדיקה'
    if not proposal.complete or sorted(set(proposal.pages_covered)) != list(range(1, doc.pages + 1)):
        return None, 'חסרים עמודים או שנדרשת בדיקת שלמות'
    if not proposal.owner_identifier or not proposal.year:
        return None, 'לא זוהו בוודאות בעל המסמך או שנת המס'
    if not case_ids:
        return None, 'השולח אינו מזוהה; נדרש שיוך במשרד'
    candidates = []
    cases = db.scalars(select(Case).where(Case.id.in_(case_ids), Case.closed == False,  # noqa: E712
                                          Case.year == proposal.year))
    for case in cases:
        reqs = db.scalars(select(Requirement).where(
            Requirement.case_id == case.id, Requirement.kind == proposal.kind,
            Requirement.owner_identifier == proposal.owner_identifier))
        for req in reqs:
            if not issuer_compatible(req.issuer, proposal.issuer):
                continue
            if req.status == 'not_required':
                continue
            candidates.append(req)
    if len(candidates) != 1:
        return None, 'נדרש בירור של תיק, שנה, בעל מסמך או מנפיק'
    req = candidates[0]
    if req.document_id and req.document_id != doc.id:
        return None, 'כבר קיים מסמך לדרישה; ייתכן שזהו תיקון או מסמך נוסף'
    return req, ''


# ---------------------------------------------------------------- suggestions

def _kind_reason(kind):
    return f'זוהה כ{KINDS.get(kind, kind)}'


def _client_pool(db, doc):
    """Portal uploads may only be suggested for the client whose case received them."""
    if doc.source == 'portal' and doc.case_id:
        case = db.get(Case, doc.case_id)
        return {case.client_id} if case else set()
    return None  # every client


def _in_pool(pool, client_id):
    return pool is None or client_id in pool


def identifier_clients(db, identifiers, pool) -> dict[str, str]:
    """client_id → the identifier that names it (the client's own id or a requirement owner)."""
    if not identifiers:
        return {}
    found = {}
    for client in db.scalars(select(Client).where(Client.identifier.in_(identifiers))):
        if _in_pool(pool, client.id):
            found[client.id] = client.identifier
    rows = db.execute(select(Case.client_id, Requirement.owner_identifier)
                      .join(Requirement, Requirement.case_id == Case.id)
                      .where(Requirement.owner_identifier.in_(identifiers)))
    for client_id, owner in rows:
        if _in_pool(pool, client_id) and client_id not in found:
            found[client_id] = owner
    return found


def _weak_hints(db, doc, facts, sender_client_ids, pool) -> dict[str, set]:
    """client_id → {'sender', 'name', 'staff'}: hints that never file automatically."""
    hints: dict[str, set] = {}

    def add(client_id, why):
        if client_id and _in_pool(pool, client_id):
            hints.setdefault(client_id, set()).add(why)

    for client_id in sender_client_ids:
        add(client_id, 'sender')
    if doc.contact_id:
        contact = db.get(Contact, doc.contact_id)
        if contact and contact.client_id:
            add(contact.client_id, 'sender')
    hint = (doc.meta or {}).get('hint_client_id')
    if hint and db.get(Client, hint):
        add(hint, 'staff')
    if facts.text:
        for client in db.scalars(select(Client)):
            name = normalize(client.name)
            if len(name) >= MIN_NAME_LENGTH and name in facts.text:
                add(client.id, 'name')
    return hints


def _case_for_year(db, client_id, year):
    if not year:
        return None
    return db.scalar(select(Case).where(Case.client_id == client_id, Case.year == year))


def _requirements_of_kind(db, case, kind, owner):
    reqs = list(db.scalars(select(Requirement).where(
        Requirement.case_id == case.id, Requirement.kind == kind,
        Requirement.status != 'not_required')))
    return [r for r in reqs if not owner or r.owner_identifier == owner]


def _requirement_for(db, case, kind, owner, issuer):
    """Prefer a free matching requirement; any matching one otherwise."""
    if not kind:
        return None
    reqs = _requirements_of_kind(db, case, kind, owner)
    reqs = [r for r in reqs if not issuer or issuer_compatible(r.issuer, issuer)]
    free = [r for r in reqs if not r.document_id]
    if free:
        return free[0]
    return reqs[0] if reqs else None


def _place(db, client_id, facts, owner, reasons):
    """Fill case/requirement and pick the action for a known client."""
    out = {'client_id': client_id, 'case_id': None, 'requirement_id': None}
    case = _case_for_year(db, client_id, facts.year)
    if facts.year and not case:
        reasons.append(f'אין עדיין תיק לשנת {facts.year}')
        return out | {'action': 'open_case'}
    if case and case.closed:
        reasons.append(f'התיק לשנת {facts.year} סגור')
        return out | {'action': 'choose_client'}
    if not case:
        return out | {'action': 'assign'}
    out['case_id'] = case.id
    if not facts.kind:
        return out | {'action': 'assign'}
    req = _requirement_for(db, case, facts.kind, owner, facts.issuer)
    if not req:
        label = KINDS.get(facts.kind, facts.kind)
        others = sorted({r.issuer for r in _requirements_of_kind(db, case, facts.kind, owner) if r.issuer})
        if others:
            # The list has this kind, but from another issuer: probably another employer or bank.
            reasons.append(f'ברשימת החומרים יש {label} מ־{", ".join(others)}; המסמך הזה מ־{facts.issuer}')
        else:
            reasons.append(f'{label} אינו ברשימת החומרים של התיק')
        return out | {'action': 'add_requirement'}
    if req.document_id:
        reasons.append('כבר התקבל מסמך לפריט זה ברשימה')
    out['requirement_id'] = req.id
    return out | {'action': 'assign'}


def build_suggestion(db, doc, facts: Facts, sender_client_ids=()) -> dict:
    """A one-click filing suggestion, or {} when nothing useful is known."""
    pool = _client_pool(db, doc)
    reasons = []
    by_identifier = identifier_clients(db, facts.identifiers, pool)
    if facts.kind:
        kind_reason = _kind_reason(facts.kind)
    else:
        kind_reason = None
    year_reason = f'שנת המס {facts.year} מופיעה במסמך' if facts.year else None

    if len(by_identifier) == 1:
        client_id, owner = next(iter(by_identifier.items()))
        reasons.append(f'ת״ז {owner} מופיעה במסמך')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = _place(db, client_id, facts, owner, reasons)
        confidence = 'high' if facts.kind and facts.year else 'medium'
        return _suggestion(placed, confidence, facts, owner, reasons)

    if len(by_identifier) > 1:
        reasons.append('במסמך מופיעים מזהים של כמה לקוחות')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = {'action': 'choose_client', 'client_id': None, 'case_id': None, 'requirement_id': None}
        return _suggestion(placed, 'medium', facts, None, reasons, candidates=sorted(by_identifier))

    hints = _weak_hints(db, doc, facts, sender_client_ids, pool)
    unknown_ids = [i for i in facts.valid_identifiers if not db.scalar(
        select(Client.id).where(Client.identifier == i))]
    if unknown_ids and pool is None:
        reasons.append(f'ת״ז {unknown_ids[0]} מופיעה במסמך ואינה ברשימת הלקוחות')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = {'action': 'new_client', 'client_id': None, 'case_id': None, 'requirement_id': None}
        return _suggestion(placed, 'low', facts, unknown_ids[0], reasons, candidates=sorted(hints))

    if len(hints) == 1:
        client_id, why = next(iter(hints.items()))
        reasons += _hint_reasons(why)
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = _place(db, client_id, facts, None, reasons)
        placed['action'] = 'choose_client'
        confidence = 'medium' if {'name', 'sender'} <= why else 'low'
        return _suggestion(placed, confidence, facts, None, reasons)

    if len(hints) > 1 or facts.kind or facts.year:
        if hints:
            reasons.append('כמה לקוחות עשויים להתאים')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = {'action': 'choose_client', 'client_id': None, 'case_id': None, 'requirement_id': None}
        return _suggestion(placed, 'low', facts, None, reasons, candidates=sorted(hints))
    return {}


def _hint_reasons(why):
    reasons = []
    if 'sender' in why:
        reasons.append('השולח רשום אצל הלקוח')
    if 'name' in why:
        reasons.append('שם הלקוח מופיע במסמך')
    if 'staff' in why:
        reasons.append('המשרד ציין את הלקוח בהעלאה')
    return reasons


def _suggestion(placed, confidence, facts, owner, reasons, candidates=None):
    out = {'action': placed['action'], 'confidence': confidence,
           'client_id': placed['client_id'], 'case_id': placed['case_id'],
           'requirement_id': placed['requirement_id'],
           'kind': facts.kind, 'year': facts.year, 'owner_identifier': owner,
           'reasons': reasons}
    if candidates:
        out['candidates'] = candidates
    return out
