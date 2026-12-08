"""The people on a client's file: the registered client and, optionally, a partner (a couple's file).

A file's documents may belong to either person. A partner's document resolves to the same file,
filed on lines owned by the partner's ID number; the identity check keeps the two people apart
(a partner's document on the registered client's line, or the reverse, needs a recorded reason).

An ID number belongs to one person only: one client's own number or one client's partner.
"""
from sqlalchemy import or_, select

from .analysis.facts import id_check_digit_valid
from .db import Case, Client, Requirement

ROLE_TEXT = {'client': 'כבעל/ת תיק', 'partner': 'כבן/בת זוג', 'line': 'על שורות ברשימת החומרים'}


def holder(db, number, exclude_client_id=None):
    """(client, 'client' | 'partner' | 'line') whose file already uses `number`, or None.

    'line': lines in that client's cases are owned by the number (made the old way, when staff
    typed another person's ID with a reason). One number must never resolve to two files (W21)."""
    if not number:
        return None
    query = select(Client).where(or_(Client.identifier == number, Client.partner_identifier == number))
    if exclude_client_id:
        query = query.where(Client.id != exclude_client_id)
    client = db.scalars(query.limit(1)).first()
    if client is not None:
        return client, 'client' if client.identifier == number else 'partner'
    lines = select(Case.client_id).join(Requirement, Requirement.case_id == Case.id).where(
        Requirement.owner_identifier == number)
    if exclude_client_id:
        lines = lines.where(Case.client_id != exclude_client_id)
    client_id = db.scalar(lines.limit(1))
    return (db.get(Client, client_id), 'line') if client_id else None


def lines_of(db, client_id, number) -> list[tuple[int, str]]:
    """[(year, kind)] of the lines in this client's cases owned by `number`."""
    rows = db.execute(select(Case.year, Requirement.kind).join(Requirement, Requirement.case_id == Case.id)
                      .where(Case.client_id == client_id, Requirement.owner_identifier == number)
                      .order_by(Case.year, Requirement.kind))
    return [(year, kind) for year, kind in rows]


def in_use_message(lines) -> str:
    from .contracts import KINDS
    years = ', '.join(str(y) for y in sorted({y for y, _ in lines}))
    kinds = ', '.join(sorted({KINDS.get(k, k) for _, k in lines}))
    return (f'על שם בן/בת הזוג יש בתיק {len(lines)} שורות ברשימת החומרים (שנים: {years}; {kinds}). '
            'כדי להסיר או להחליף את בן/בת הזוג, קודם הסירו את השורות האלה או העבירו את המסמכים שבהן.')


def clash_message(client, role) -> str:
    return f'מספר הזהות הזה כבר רשום במערכת {ROLE_TEXT[role]} בתיק של {client.name}. מספר זהות יכול להופיע רק פעם אחת.'


def partner_number_problem(number, strict) -> str | None:
    """None when the number may be stored; a Hebrew sentence otherwise. `strict` (staging) also
    requires a valid check digit; the test environment's synthetic numbers may fail it."""
    if len(number) != 9 or not number.isdigit():
        return 'מספר זהות צריך להיות בן 9 ספרות.'
    if strict and not id_check_digit_valid(number):
        return 'מספר הזהות לא עובר את בדיקת ספרת הביקורת. כנראה יש בו טעות הקלדה.'
    return None


def people_of(client) -> dict[str, str]:
    """number -> 'client' | 'partner' for the people on this client's file."""
    out = {client.identifier: 'client'}
    if client.partner_identifier:
        out[client.partner_identifier] = 'partner'
    return out
