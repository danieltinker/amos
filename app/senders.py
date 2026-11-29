"""Who sent a document (spec §6.1).

A sender address is a hint about who is writing, never proof of whose document it is.
Only an active Contact is an authorised sender; a client's own phone/email is a hint.
"""
from dataclasses import dataclass, field
from email.utils import parseaddr
import re

from sqlalchemy import select, or_

from .db import Client, Contact


@dataclass
class SenderMatch:
    address: str                 # normalised
    contact_id: str | None       # active Contact with this phone/email: an authorised sender
    client_ids: list[str] = field(default_factory=list)  # clients whose own phone/email equals it


def normalize_phone(raw: str) -> str:
    """Digits only, Israeli local numbers in international form (`05…` → `9725…`)."""
    digits = re.sub(r'[^0-9]', '', raw or '')
    if digits.startswith('00'):
        digits = digits[2:]
    if digits.startswith('0'):
        digits = '972' + digits[1:]
    return digits


def normalize_email(raw: str) -> str:
    """Lower-cased bare address; accepts `Name <address>` forms."""
    _, address = parseaddr(raw or '')
    address = address.strip().lower()
    return address if '@' in address else ''


def normalize_sender(channel_or_kind: str, raw: str) -> str:
    """Normalise for a channel (`email`, `whatsapp`, …) or kind (`email`, `phone`).

    Without a clear channel, an address containing `@` is treated as email.
    """
    raw = (raw or '').strip()
    if not raw:
        return ''
    if channel_or_kind == 'email' or (channel_or_kind not in ('whatsapp', 'phone') and '@' in raw):
        return normalize_email(raw)
    return normalize_phone(raw)


def _client_matches(db, address: str) -> list[str]:
    """Clients whose stored phone or email normalises to `address`."""
    if '@' in address:
        rows = db.scalars(select(Client).where(Client.email != ''))
        return [c.id for c in rows if normalize_email(c.email) == address]
    rows = db.scalars(select(Client).where(Client.phone != ''))
    return [c.id for c in rows if normalize_phone(c.phone) == address]


def resolve_sender(db, raw: str) -> SenderMatch:
    address = normalize_sender('', raw)
    if not address:
        return SenderMatch(address='', contact_id=None, client_ids=[])
    column = Contact.email if '@' in address else Contact.phone
    contact = db.scalar(select(Contact).where(column == address, Contact.active == True))  # noqa: E712
    return SenderMatch(address=address, contact_id=contact.id if contact else None,
                       client_ids=_client_matches(db, address))


def find_contact(db, phone: str = '', email: str = ''):
    """Contacts (active or not) already using this phone or email."""
    conditions = []
    if phone:
        conditions.append(Contact.phone == phone)
    if email:
        conditions.append(Contact.email == email)
    if not conditions:
        return []
    return list(db.scalars(select(Contact).where(or_(*conditions))))
