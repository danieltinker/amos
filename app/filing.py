"""Where a document may go, whose it is, and what to suggest (spec §6.4).

Pure decisions over the database; `pipeline.process_job` and the triage endpoints call
these. Nothing here sends bytes anywhere.
"""
from dataclasses import dataclass, field

from sqlalchemy import or_, select

from .analysis.types import normalize
from .contracts import KINDS
from .db import Case, Client, Contact, Document, Grant, Requirement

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
    # Values that only the external reader supplied (shown to staff, never used to file), and the
    # owner it proposed when the local reading had none.
    from_reader: frozenset = frozenset()
    reader_owner: str | None = None


def open_case_ids(db) -> list[str]:
    return list(db.scalars(select(Case.id).where(Case.closed == False)))  # noqa: E712


def scope_for(db, doc) -> Scope:
    """The scope table of §6.4, row by row."""
    if doc.case_id:
        return Scope([doc.case_id], True, 'case')
    hinted = (doc.meta or {}).get('hint_case_id')
    if hinted and db.get(Case, hinted):
        # Staff said whose it is when uploading: only that case, and only if the document agrees.
        return Scope([hinted], True, 'staff_hint')
    if doc.contact_id:
        granted = select(Grant.case_id).where(Grant.contact_id == doc.contact_id)
        case_ids = list(db.scalars(select(Case.id).where(Case.id.in_(granted))))
        return Scope(case_ids, True, 'contact')
    if doc.source == 'office':
        return Scope(open_case_ids(db), True, 'office')
    return Scope(open_case_ids(db), False, 'unauthorised_sender')


def known_identifiers(db, case_ids, identifiers) -> set[str]:
    """Identifiers that are a requirement owner, the client, or the client's partner, of a case
    in scope. A partner's number resolves to the couple's file; its lines are the partner's own."""
    if not case_ids or not identifiers:
        return set()
    owners = db.scalars(select(Requirement.owner_identifier).where(
        Requirement.case_id.in_(case_ids), Requirement.owner_identifier.in_(identifiers)))
    clients = db.scalars(select(Client.identifier).join(Case, Case.client_id == Client.id).where(
        Case.id.in_(case_ids), Client.identifier.in_(identifiers)))
    partners = db.scalars(select(Client.partner_identifier).join(Case, Case.client_id == Client.id).where(
        Case.id.in_(case_ids), Client.partner_identifier.in_(identifiers)))
    return set(owners) | set(clients) | set(partners)


def resolve_owner(db, scope: Scope, identifiers) -> tuple[str | None, list[str]]:
    """Exactly one known identifier is the owner; none or several means no owner."""
    found = sorted(known_identifiers(db, scope.case_ids, list(dict.fromkeys(identifiers))))
    if len(found) == 1:
        return found[0], found
    return None, found


def is_restricted(doc, kind, settings) -> bool:
    """WhatsApp material of unknown or sensitive kind never files automatically."""
    return doc.source == 'whatsapp' and (kind is None or kind in settings.whatsapp_restricted_kinds)


def issuer_compatible(expected: str | None, found: str | None, text: str = '') -> bool:
    """A requirement without an issuer accepts any. Otherwise the document must name the same
    issuer (after Hebrew normalisation: quotes, dashes, niqqud, case and spacing), or the
    requirement's issuer text must appear in the document's own text."""
    if not expected:
        return True
    wanted = normalize(expected)
    if found and wanted == normalize(found):
        return True
    return bool(text) and len(wanted) >= 3 and wanted in text


def pages_code(doc) -> str:
    """Why a document is not complete: fewer pages than declared, more, or unreadable pages."""
    declared = (doc.analysis or {}).get('declared_pages')
    if declared and declared > doc.pages:
        return 'pages_missing'
    if declared and declared < doc.pages:
        return 'pages_extra'
    return 'pages_unreadable'


def find_slot(db, doc, proposal, case_ids, text=''):
    """The one requirement this proposal may fill automatically, or (None, explanation code)."""
    if any(f.page > doc.pages or f.target_code for f in proposal.fields):
        return None, 'bad_source_reference'
    if not proposal.complete or sorted(set(proposal.pages_covered)) != list(range(1, doc.pages + 1)):
        return None, pages_code(doc)
    if not proposal.owner_identifier:
        return None, 'owner_unknown'
    if not proposal.year:
        return None, 'year_unknown'
    if not case_ids:
        return None, 'sender_not_authorised'
    candidates = []
    other_issuer = False
    cases = list(db.scalars(select(Case).where(Case.id.in_(case_ids), Case.closed == False,  # noqa: E712
                                               Case.year == proposal.year)))
    for case in cases:
        reqs = db.scalars(select(Requirement).where(
            Requirement.case_id == case.id, Requirement.kind == proposal.kind,
            Requirement.owner_identifier == proposal.owner_identifier))
        for req in reqs:
            if req.status == 'not_required':
                continue
            if not issuer_compatible(req.issuer, proposal.issuer, text):
                other_issuer = True
                continue
            candidates.append(req)
    if not candidates:
        if not cases:
            return None, 'no_case'
        return None, 'other_issuer' if other_issuer else 'not_on_list'
    if len(candidates) > 1:
        return None, 'several_lines'
    req = candidates[0]
    if req.document_id and req.document_id != doc.id:
        return None, 'slot_taken'
    return req, ''


# ---------------------------------------------------------------- suggestions

def _kind_reason(kind):
    return f'זוהה כ{KINDS.get(kind, kind)}'


def arrival_client(db, doc):
    """The client the document came in for: the case it was uploaded into, the line or client
    staff chose, or the enrolled client of the authorised sender. None when nobody was named."""
    if doc.case_id:
        case = db.get(Case, doc.case_id)
        if case:
            return case.client_id
    meta = doc.meta or {}
    if meta.get('hint_case_id'):
        case = db.get(Case, meta['hint_case_id'])
        if case:
            return case.client_id
    if meta.get('hint_requirement_id'):
        req = db.get(Requirement, meta['hint_requirement_id'])
        case = db.get(Case, req.case_id) if req else None
        if case:
            return case.client_id
    if meta.get('hint_client_id') and db.get(Client, meta['hint_client_id']):
        return meta['hint_client_id']
    if doc.contact_id:
        contact = db.get(Contact, doc.contact_id)
        if contact and contact.client_id:
            return contact.client_id
    return None


def identifier_clients(db, identifiers) -> dict[str, str]:
    """client_id → its own ID number, for the clients whose ID number is in the document.
    These are the only `candidates` (V11)."""
    if not identifiers:
        return {}
    found = {client.id: client.identifier
             for client in db.scalars(select(Client).where(Client.identifier.in_(identifiers)))}
    # A partner's number names the couple's file, with the partner as the line owner. When both
    # people's numbers are in the document, the registered client's number is kept.
    for client in db.scalars(select(Client).where(Client.partner_identifier.in_(identifiers))):
        found.setdefault(client.id, client.partner_identifier)
    return found


def partner_clients(db, identifiers) -> dict[str, str]:
    """client_id -> partner number, for the clients whose partner's number is in the document."""
    if not identifiers:
        return {}
    return {client.id: client.partner_identifier
            for client in db.scalars(select(Client).where(Client.partner_identifier.in_(identifiers)))}


def line_owner_clients(db, identifiers, kind, year) -> dict[str, str]:
    """client_id → owner number, for clients whose case holds a line of the SAME kind and year
    owned by a number in the document (principle B, N5). A hint, never a candidate."""
    if not identifiers or not kind or not year:
        return {}
    rows = db.execute(select(Case.client_id, Requirement.owner_identifier)
                      .join(Requirement, Requirement.case_id == Case.id)
                      .where(Requirement.owner_identifier.in_(identifiers), Requirement.kind == kind,
                             Case.year == year))
    found = {}
    for client_id, owner in rows:
        found.setdefault(client_id, owner)
    return found


READER_ONLY = 'נמצא בקריאה הנוספת ולא נמצא בשרת עצמו'


OTHER_NUMBER = 'הקריאה הנוספת מצאה במסמך ת״ז אחרת ({owner}); צריך לבדוק.'
HINT_TEXT = {'sender': 'השולח רשום אצל הלקוח', 'line_owner': 'בתיק של הלקוח יש שורה מאותו סוג ושנה על שם מספר הזהות שבמסמך',
             'name_in_text': 'שם הלקוח מופיע במסמך', 'staff_hint': 'המשרד ציין את הלקוח בהעלאה'}


def _fact_reasons(facts):
    """(kind reason, year reason), each marked when only the external reader found it."""
    kind_reason = _kind_reason(facts.kind) if facts.kind else None
    year_reason = f'שנת המס {facts.year} מופיעה במסמך' if facts.year else None
    if kind_reason and 'kind' in facts.from_reader:
        kind_reason = f'{kind_reason} ({READER_ONLY})'
    if year_reason and 'year' in facts.from_reader:
        year_reason = f'שנת המס {facts.year} ({READER_ONLY})'
    return kind_reason, year_reason


def prefer_reader_owner(db, doc, suggestion, facts, sender_client_ids=()) -> dict:
    """Pre-fill the one-click suggestion with the client whose ID number the external reader
    proposed (low confidence, with a reason saying so), only when it goes against nothing better:
    no person chose another client (a line or client chosen at upload, the portal client's own
    case, an authorised sender's client), and the local reading found either no person's number or
    this number among several. Otherwise the suggestion stays as it is, with one reason line.
    Nothing is filed, and the identity check still applies when staff click."""
    from .identity import evidence
    owner = facts.reader_owner
    client = db.scalar(select(Client).where(Client.identifier == owner)) if owner else None
    if client is None or suggestion.get('identity_conflict'):
        return suggestion
    chosen = {c for c in [arrival_client(db, doc), *sender_client_ids] if c}
    people = evidence(db, doc.analysis, doc.proposal)
    if (chosen and client.id not in chosen) or (people and owner not in people):
        if suggestion:
            suggestion = {**suggestion, 'reasons': list(suggestion.get('reasons') or [])
                          + [OTHER_NUMBER.format(owner=owner)]}
        return suggestion
    # Only reasons about this client (or about the document itself) go under its pre-fill.
    reasons = [f'ת״ז {owner} {READER_ONLY}'] + [r for r in _fact_reasons(facts) if r]
    reasons += [HINT_TEXT[h['reason']] for h in suggestion.get('hints') or []
                if h.get('client_id') == client.id and h.get('reason') in HINT_TEXT]
    placed = _place(db, client.id, facts, owner, reasons)
    out = _suggestion(placed, 'low', facts, owner, reasons, candidates=suggestion.get('candidates'),
                      hints=suggestion.get('hints'))
    return out


HINT_REASONS = {'sender': 'sender', 'staff': 'staff_hint', 'name': 'name_in_text', 'line_owner': 'line_owner'}


def _hint_list(hints: dict, exclude=()) -> list[dict]:
    """`[{client_id, reason}]`, one per client and reason, never a client already a candidate."""
    out = []
    for client_id in sorted(hints):
        if client_id in exclude:
            continue
        for why in sorted(hints[client_id]):
            out.append({'client_id': client_id, 'reason': HINT_REASONS.get(why, why)})
    return out


def _weak_hints(db, doc, facts, sender_client_ids) -> dict[str, set]:
    """client_id → {'sender', 'name', 'staff'}: hints that never file automatically."""
    hints: dict[str, set] = {}

    def add(client_id, why):
        if client_id:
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


def _requirement_for(db, case, kind, owner, issuer, text=''):
    """(requirement, flags): prefer a free matching line; a taken one otherwise."""
    flags = {}
    if not kind:
        return None, flags
    lines = _requirements_of_kind(db, case, kind, owner)
    reqs = [r for r in lines if not issuer or issuer_compatible(r.issuer, issuer, text)]
    if len(reqs) < len(lines):
        flags['other_issuer'] = True
    free = [r for r in reqs if not r.document_id]
    if len(free) > 1:
        flags['several_lines'] = True
    if free:
        return free[0], flags
    return (reqs[0] if reqs else None), flags


def _existing(db, req):
    """The document already holding a line (for the `slot_taken` suggestion)."""
    doc = db.get(Document, req.document_id)
    if not doc:
        return None
    return {'document_id': doc.id, 'filename': doc.filename, 'status': doc.status, 'created_at': doc.created_at}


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
    req, flags = _requirement_for(db, case, facts.kind, owner, facts.issuer, facts.text)
    out.update(flags)
    if not req:
        label = KINDS.get(facts.kind, facts.kind)
        others = sorted({r.issuer for r in _requirements_of_kind(db, case, facts.kind, owner) if r.issuer})
        if others:
            # The list has this kind, but from another issuer: probably another employer or bank.
            reasons.append(f'ברשימת החומרים יש {label} מ־{", ".join(others)}; המסמך הזה מ־{facts.issuer}')
        else:
            reasons.append(f'ברשימת החומרים של התיק אין {label}')
        return out | {'action': 'add_requirement'}
    out['requirement_id'] = req.id
    if req.document_id:
        # Never offer "assign" for a line that is known to be taken (V3).
        reasons.append('כבר התקבל מסמך לפריט זה ברשימה')
        return out | {'action': 'slot_taken', 'existing': _existing(db, req)}
    return out | {'action': 'assign'}


BOTH_PEOPLE = 'במסמך מופיעים מספרי הזהות של שני בני הזוג בתיק; צריך לבחור על שם מי המסמך'
CONFLICT = 'במסמך מופיעה ת״ז של אדם נוסף; צריך לבחור על שם מי המסמך'


def build_suggestion(db, doc, facts: Facts, sender_client_ids=()) -> dict:
    """The suggestion (see `_build_suggestion`), never a one-click to a person the document's own
    evidence speaks against (verification of 7de834c, W19 and W20).

    - Only numbers that appear as a person count for naming a client: a number seen only as an
      employer, deductions file or company never makes that person the owner (a partner exactly as a
      client).
    - When both people of a couple's file are named, the suggestion asks which of the two
      (`both_people`, `owners`), with no line and no owner.
    - When the pre-filled owner fails the identity check (another person named too, or the reader
      names someone else), the line and the owner are left out; a click needs the recorded reason.
    """
    from dataclasses import replace
    from .identity import identity_against, person_numbers
    people = person_numbers(doc.analysis, facts.identifiers)
    if people != list(facts.identifiers):
        facts = replace(facts, identifiers=people,
                        valid_identifiers=[v for v in facts.valid_identifiers if v in people])
    out = _build_suggestion(db, doc, facts, sender_client_ids)
    couple = _both_people(db, people)
    if couple is not None:
        client, owners = couple
        reasons = [BOTH_PEOPLE] + [r for r in _fact_reasons(facts) if r]
        placed = {'action': 'choose_client', 'client_id': client.id, 'case_id': None, 'requirement_id': None}
        case = _case_for_year(db, client.id, facts.year)
        if case:
            placed['case_id'] = case.id
        out = _suggestion(placed, 'low', facts, None, reasons, candidates=[client.id], hints=out.get('hints'))
        out |= {'both_people': True, 'owners': owners, 'identity_conflict': True}
        return out
    owner = out.get('owner_identifier')
    if owner and out.get('client_id') and _unlabelled_only(doc, owner):
        # W17: the number appears with no readable label on a form issued to one person, and no second
        # reading arrived: it may be the employer's number. No pre-fill; the person looks.
        out = {**out, 'action': 'choose_client', 'requirement_id': None, 'owner_identifier': None,
               'confidence': 'low', 'reasons': [UNLABELLED] + list(out.get('reasons') or [])}
        out.pop('existing', None)
        return out
    if owner and out.get('client_id') and identity_against(db, doc.analysis, owner, doc.proposal, strict=True):
        out = {**out, 'action': 'choose_client', 'requirement_id': None, 'owner_identifier': None,
               'identity_conflict': True, 'confidence': 'low',
               'reasons': [CONFLICT] + list(out.get('reasons') or [])}
        out.pop('existing', None)
    return out


UNLABELLED = 'מספר הזהות מופיע במסמך בלי כותרת שמסבירה של מי הוא (ייתכן שזה מספר המעסיק); צריך לבדוק של מי המסמך'


def _unlabelled_only(doc, owner) -> bool:
    """The owner's number appears only unlabelled, on a single-owner form, and the second reading the
    gate allowed did not arrive (an outage, a pause, a failed reply). With the reader switched off
    altogether the suggestion is as in 0.2.0: scans whose label OCR lost still get their one-click."""
    from .identity import single_owner
    analysis = doc.analysis or {}
    contexts = {h.get('context') for h in analysis.get('identifiers') or [] if h.get('value') == owner}
    if not contexts or 'person_id' in contexts or not single_owner(analysis, doc.proposal):
        return False
    allowed = bool((analysis.get('route') or {}).get('external'))
    return allowed and not (analysis.get('external') or {}).get('ok')


def _both_people(db, numbers):
    """(client, [client number, partner number]) when both people of one couple's file are named."""
    if not numbers:
        return None
    for client in db.scalars(select(Client).where(Client.partner_identifier.in_(numbers),
                                                  Client.identifier.in_(numbers))):
        return client, [client.identifier, client.partner_identifier]
    return None


def _build_suggestion(db, doc, facts: Facts, sender_client_ids=()) -> dict:
    """A one-click filing suggestion for staff, or {} when nothing useful is known.

    Staff may see every client, so the suggestion always tells the truth about the document,
    portal uploads included (V1). Only clients whose ID number is in the document are
    `candidates`; everything else (sender, staff hint, a line owned by that number, a name in the
    text) is a `hint` (V11). Only the client-visible `explanation` stays neutral.
    """
    reasons = []
    by_identifier = identifier_clients(db, facts.identifiers)
    hints = _weak_hints(db, doc, facts, sender_client_ids)
    for client_id, owner in line_owner_clients(db, facts.identifiers, facts.kind, facts.year).items():
        if client_id not in by_identifier:
            hints.setdefault(client_id, set()).add('line_owner')
    kind_reason, year_reason = _fact_reasons(facts)
    arrival = arrival_client(db, doc)
    named = sorted(by_identifier)
    hint_list = _hint_list(hints, exclude=named)

    if named and arrival and arrival not in by_identifier:
        # The document names another client than the one it came in for.
        numbers = ', '.join(sorted({by_identifier[c] for c in named}))
        reasons.append(f'במסמך מופיעה ת״ז של לקוח אחר ({numbers}), לא של הלקוח שהמסמך הגיע אליו')
        reasons += [r for r in (kind_reason, year_reason) if r]
        first = named[0]
        placed = _place(db, first, facts, by_identifier[first], reasons) | {'action': 'choose_client'}
        placed.pop('existing', None)
        out = _suggestion(placed, 'low', facts, by_identifier[first] if len(named) == 1 else None, reasons,
                          candidates=named, hints=hint_list)
        out['identity_conflict'] = True
        return out

    if len(named) == 1:
        client_id, owner = named[0], by_identifier[named[0]]
        if partner_clients(db, [owner]).get(client_id) == owner:
            reasons.append(f'ת״ז {owner} של בן/בת הזוג בתיק מופיעה במסמך')
        else:
            reasons.append(f'ת״ז {owner} מופיעה במסמך')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = _place(db, client_id, facts, owner, reasons)
        confidence = 'high' if facts.kind and facts.year else 'medium'
        return _suggestion(placed, confidence, facts, owner, reasons, candidates=named, hints=hint_list)

    if len(named) > 1:
        reasons.append('במסמך מופיעים מספרי זהות של כמה לקוחות')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = {'action': 'choose_client', 'client_id': None, 'case_id': None, 'requirement_id': None}
        return _suggestion(placed, 'medium', facts, None, reasons, candidates=named, hints=hint_list)

    unknown_ids = [i for i in facts.valid_identifiers if not db.scalar(
        select(Client.id).where(or_(Client.identifier == i, Client.partner_identifier == i)))]
    line_owners = {h['client_id'] for h in hint_list if h['reason'] == 'line_owner'}
    if unknown_ids and not line_owners:
        reasons.append(f'ת״ז {unknown_ids[0]} מופיעה במסמך ואינה ברשימת הלקוחות')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = {'action': 'new_client', 'client_id': None, 'case_id': None, 'requirement_id': None}
        return _suggestion(placed, 'low', facts, unknown_ids[0], reasons, hints=hint_list)

    hinted = sorted({h['client_id'] for h in hint_list})
    if len(hinted) == 1:
        client_id = hinted[0]
        why = hints[client_id]
        reasons += _hint_reasons(why)
        reasons += [r for r in (kind_reason, year_reason) if r]
        owner = line_owner_clients(db, facts.identifiers, facts.kind, facts.year).get(client_id)
        placed = _place(db, client_id, facts, owner, reasons)
        if not owner:
            placed['action'] = 'choose_client'
            placed.pop('existing', None)
        confidence = 'medium' if ({'name', 'sender'} <= why or owner) else 'low'
        return _suggestion(placed, confidence, facts, owner, reasons, hints=hint_list)

    if hinted or facts.kind or facts.year:
        if len(hinted) > 1:
            reasons.append('לא נמצאה במסמך ת״ז של לקוח; יש רק סימנים חלשים למי הוא שייך')
        reasons += [r for r in (kind_reason, year_reason) if r]
        placed = {'action': 'choose_client', 'client_id': None, 'case_id': None, 'requirement_id': None}
        return _suggestion(placed, 'low', facts, None, reasons, hints=hint_list)
    return {}


def _hint_reasons(why):
    reasons = []
    if 'sender' in why:
        reasons.append('השולח רשום אצל הלקוח')
    if 'line_owner' in why:
        reasons.append('בתיק של הלקוח יש שורה מאותו סוג ושנה על שם מספר הזהות שבמסמך')
    if 'name' in why:
        reasons.append('שם הלקוח מופיע במסמך')
    if 'staff' in why:
        reasons.append('המשרד ציין את הלקוח בהעלאה')
    return reasons


def _suggestion(placed, confidence, facts, owner, reasons, candidates=None, hints=None):
    if facts.from_reader & {'kind', 'year', 'owner'}:
        confidence = 'low'      # a value that decides the line came only from the external reader
    out = {'action': placed['action'], 'confidence': confidence,
           'client_id': placed['client_id'], 'case_id': placed['case_id'],
           'requirement_id': placed['requirement_id'],
           'kind': facts.kind, 'year': facts.year, 'owner_identifier': owner,
           'reasons': reasons}
    for key in ('existing', 'other_issuer', 'several_lines'):
        if placed.get(key):
            out[key] = placed[key]
    if candidates:
        out['candidates'] = list(dict.fromkeys(candidates))
    if hints:
        out['hints'] = hints
    return out
