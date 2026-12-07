"""The people on a client's file: the registered client and, optionally, a partner (a couple's file).

A file's documents may belong to either person. A partner's document resolves to the same file,
filed on lines owned by the partner's ID number; the identity check keeps the two people apart
(a partner's document on the registered client's line, or the reverse, needs a recorded reason).

An ID number belongs to one person only: one client's own number or one client's partner.
"""
from sqlalchemy import or_, select

from .analysis.facts import id_check_digit_valid
from .db import Client

ROLE_TEXT = {'client': 'כבעל/ת תיק', 'partner': 'כבן/בת זוג'}


def holder(db, number, exclude_client_id=None):
    """(client, 'client' | 'partner') that already holds `number`, or None."""
    if not number:
        return None
    query = select(Client).where(or_(Client.identifier == number, Client.partner_identifier == number))
    if exclude_client_id:
        query = query.where(Client.id != exclude_client_id)
    client = db.scalars(query.limit(1)).first()
    if client is None:
        return None
    return client, 'client' if client.identifier == number else 'partner'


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
