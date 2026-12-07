"""Clients, their annual cases and authorised contacts (spec §7 Clients and contacts)."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from .. import people
from ..contacts import contacts_for_client, grant_enrolled_contacts, grant_open_cases
from ..contracts import SECTORS, KINDS, NewClient
from ..db import Case, Client, Contact, Requirement, audit
from ..security import staff
from ..senders import find_contact, normalize_email, normalize_phone
from .deps import auth, error, factory_of, require_staff, settings_of
from .serializers import CLIENT_PUBLIC_FIELDS, case_data, contact_data

router = APIRouter()
CLIENT_EDITABLE = ('name', 'entity_type', 'sector', 'occupation', 'phone', 'email', 'license', 'needs_capital')


class ClientPatch(BaseModel):
    version: int
    name: str | None = Field(default=None, min_length=2, max_length=120)
    entity_type: Literal['person', 'business', 'couple', 'partnership', 'company'] | None = None
    sector: Literal['services', 'shop', 'other'] | None = None
    occupation: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=160)
    license: str | None = Field(default=None, max_length=120)
    needs_capital: bool | None = None
    # A couple's file: the partner's ID number and name; an empty string removes them.
    partner_identifier: str | None = Field(default=None, pattern=r'^(\d{9})?$')
    partner_name: str | None = Field(default=None, max_length=120)


class NewCase(BaseModel):
    year: int = Field(ge=2020, le=2100)
    requirements: list[str] | None = None
    copy_from_year: int | None = Field(default=None, ge=2020, le=2100)


class NewContact(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=160)
    can_view_documents: bool = False


class ContactPatch(BaseModel):
    active: bool | None = None
    name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=160)


def _enroll_own_contact(db, client, actor):
    """Make the client's own phone/email an authorised sender for its cases."""
    phone = normalize_phone(client.phone) if client.phone else ''
    email = normalize_email(client.email) if client.email else ''
    if not phone and not email:
        raise error(422, 'contact_missing', 'כדי לאפשר שליחה מהטלפון או מהמייל יש למלא טלפון או מייל')
    contact = _create_or_link(db, client.id, client.name, phone, email)
    grant_open_cases(db, contact, client.id, can_view_documents=False)
    audit(db, actor, 'contact_enrolled', contact.id, client_id=client.id)


@router.post('/api/clients')
def add_client(payload:NewClient,request:Request):
    with factory_of(request)() as db:
        a=auth(request,db);staff(a)
        if any(k not in KINDS for k in payload.requirements): raise HTTPException(422,'סוג חומר לא מוכר')
        if db.scalar(select(Client).where(Client.identifier==payload.identifier)): raise HTTPException(409,'מזהה לקוח כבר קיים')
        clash=people.holder(db,payload.identifier)
        if clash: raise error(409,'identity_in_use',people.clash_message(*clash))
        c=Client(**payload.model_dump(exclude={'year','requirements','enroll_contact'}));db.add(c);db.flush()
        case=Case(client_id=c.id,year=payload.year);db.add(case);db.flush()
        for k in set(payload.requirements): db.add(Requirement(case_id=case.id,kind=k,label=KINDS[k],owner_identifier=c.identifier))
        audit(db,a.actor_id,'client_created',c.id)
        if payload.enroll_contact:
            _enroll_own_contact(db,c,a.actor_id)
        db.commit();return case_data(db,case)


def _case_summary(db, case):
    statuses = list(db.scalars(select(Requirement.status).where(Requirement.case_id == case.id)))
    return {'id': case.id, 'year': case.year, 'closed': case.closed, 'total': len(statuses),
            'missing': sum(s in ('missing', 'needs_completion') for s in statuses),
            'received': sum(s in ('received', 'approved') for s in statuses),
            'approved': sum(s in ('approved', 'not_required') for s in statuses)}


def client_row(db, client, year=None):
    query = select(Case).where(Case.client_id == client.id).order_by(Case.year.desc())
    if year:
        query = query.where(Case.year == year)
    out = {k: getattr(client, k) for k in ['id', 'name', 'identifier', 'phone', 'email', 'occupation',
                                           'sector', 'entity_type', 'version', 'partner_identifier', 'partner_name']}
    out['sector_label'] = SECTORS.get(client.sector, SECTORS['other'])
    out['cases'] = [_case_summary(db, case) for case in db.scalars(query)]
    return out


@router.get('/api/clients')
def list_clients(request: Request, q: str = '', year: int | None = None, limit: int = 50, offset: int = 0):
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        query = select(Client)
        if q.strip():
            like = f'%{q.strip()}%'
            digits = normalize_phone(q) if any(ch.isdigit() for ch in q) else ''
            conditions = [Client.name.ilike(like), Client.identifier.ilike(like), Client.phone.ilike(like),
                          Client.email.ilike(like)]
            if digits:
                conditions.append(Client.phone.ilike(f'%{digits}%'))
            query = query.where(or_(*conditions))
        if year:
            query = query.where(Client.id.in_(select(Case.client_id).where(Case.year == year)))
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = db.scalars(query.order_by(Client.name, Client.id).offset(offset).limit(limit))
        return {'total': total, 'items': [client_row(db, c, year) for c in rows]}


def _load_client(db, client_id):
    client = db.get(Client, client_id)
    if not client:
        raise error(404, 'not_found', 'הלקוח לא נמצא')
    return client


@router.get('/api/clients/{client_id}')
def get_client(client_id: str, request: Request):
    """→ {client: <list item>, cases: [<full case data>], contacts: [<contact>]}."""
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        client = _load_client(db, client_id)
        cases = db.scalars(select(Case).where(Case.client_id == client.id).order_by(Case.year.desc()))
        return {'client': client_row(db, client), 'cases': [case_data(db, case) for case in cases],
                'contacts': [contact_data(db, c, client.id) for c in contacts_for_client(db, client.id)]}


@router.patch('/api/clients/{client_id}')
def patch_client(client_id: str, payload: ClientPatch, request: Request):
    """The identifier is not editable here: requirements carry it as their owner."""
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        client = _load_client(db, client_id)
        changes = {k: v for k, v in payload.model_dump(exclude={'version'}).items() if v is not None}
        partner_changed = _check_partner(db, client, changes, strict=not settings_of(request).is_test)
        try:
            changed = db.execute(update(Client).where(Client.id == client.id, Client.version == payload.version)
                                 .values(**changes, version=Client.version + 1))
        except IntegrityError:
            db.rollback()
            raise error(409, 'identity_in_use', 'מספר הזהות הזה כבר רשום אצל לקוח אחר. מספר זהות יכול להופיע רק פעם אחת.')
        if not changed.rowcount:
            raise error(409, 'conflict', 'פרטי הלקוח עודכנו בינתיים; רעננו')
        audit(db, a.actor_id, 'client_updated', client.id, fields=sorted(changes))
        if partner_changed:
            # The partner's number is not written into the audit; the client page shows it.
            audit(db, a.actor_id, 'client_partner_updated', client.id,
                  partner_set=bool(changes.get('partner_identifier', client.partner_identifier)))
        db.commit()
        db.refresh(client)
        return {k: getattr(client, k) for k in CLIENT_PUBLIC_FIELDS + ['needs_capital']}


def _check_partner(db, client, changes, strict) -> bool:
    """Validate a partner change in place ('' clears a field). True when the partner changed."""
    for key in ('partner_identifier', 'partner_name'):
        if key in changes:
            changes[key] = changes[key].strip() or None
    number = changes.get('partner_identifier')
    old = client.partner_identifier
    if 'partner_identifier' in changes and old and number != old:
        # W21: lines in the old partner's name stay theirs; nothing is re-attributed silently.
        lines = people.lines_of(db, client.id, old)
        if lines:
            raise error(409, 'partner_in_use', people.in_use_message(lines))
    if number:
        problem = people.partner_number_problem(number, strict)
        if problem:
            raise error(422, 'invalid_partner_id', problem)
        if number == client.identifier:
            raise error(409, 'identity_in_use', 'זה מספר הזהות של הלקוח עצמו. לבן/בת הזוג יש מספר זהות משלו.')
        clash = people.holder(db, number, exclude_client_id=client.id)
        if clash:
            raise error(409, 'identity_in_use', people.clash_message(*clash))
    return any(key in changes and changes[key] != getattr(client, key)
               for key in ('partner_identifier', 'partner_name'))


def _requirements_from_year(db, client, year):
    source = db.scalar(select(Case).where(Case.client_id == client.id, Case.year == year))
    if not source:
        raise error(404, 'not_found', f'אין תיק לשנת {year} להעתקה')
    return list(db.scalars(select(Requirement).where(Requirement.case_id == source.id)))


@router.post('/api/clients/{client_id}/cases')
def add_case(client_id: str, payload: NewCase, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        client = _load_client(db, client_id)
        if any(k not in KINDS for k in payload.requirements or []):
            raise error(422, 'unknown_kind', 'סוג מסמך לא מוכר')
        if db.scalar(select(Case).where(Case.client_id == client.id, Case.year == payload.year)):
            raise error(409, 'conflict', f'כבר קיים תיק לשנת {payload.year}')
        copied = _requirements_from_year(db, client, payload.copy_from_year) if payload.copy_from_year else []
        case = Case(client_id=client.id, year=payload.year)
        db.add(case)
        db.flush()
        seen = set()
        for r in copied:
            key = (r.kind, r.owner_identifier, r.issuer)
            seen.add(key)
            # Every line is copied, a second line of one issuer too (its occurrence is kept).
            db.add(Requirement(case_id=case.id, kind=r.kind, label=r.label, owner_identifier=r.owner_identifier,
                               issuer=r.issuer, occurrence=r.occurrence))
        for kind in payload.requirements or []:
            key = (kind, client.identifier, '')
            if key not in seen:
                seen.add(key)
                db.add(Requirement(case_id=case.id, kind=kind, label=KINDS[kind], owner_identifier=client.identifier))
        grant_enrolled_contacts(db, case)
        audit(db, a.actor_id, 'case_opened', case.id, year=payload.year, copied_from=payload.copy_from_year)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise error(409, 'conflict', f'כבר קיים תיק לשנת {payload.year}')
        return case_data(db, case)


@router.get('/api/clients/{client_id}/contacts')
def list_contacts(client_id: str, request: Request):
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        client = _load_client(db, client_id)
        return [contact_data(db, c, client.id) for c in contacts_for_client(db, client.id)]


def _normalized_contact_fields(phone, email):
    normalized_phone = normalize_phone(phone) if phone else ''
    normalized_email = normalize_email(email) if email else ''
    if phone and not normalized_phone:
        raise error(422, 'bad_phone', 'מספר הטלפון אינו תקין')
    if email and not normalized_email:
        raise error(422, 'bad_email', 'כתובת המייל אינה תקינה')
    return normalized_phone, normalized_email


def _create_or_link(db, client_id, name, phone, email):
    """The existing contact with this phone/email, or a new one enrolled for the client."""
    existing = find_contact(db, phone, email)
    if len(existing) > 1:
        raise error(409, 'conflict', 'הטלפון והמייל שייכים לאנשי קשר שונים')
    if existing:
        contact = existing[0]
        if phone and not contact.phone:
            contact.phone = phone
        if email and not contact.email:
            contact.email = email
        if not contact.client_id:
            contact.client_id = client_id
        return contact
    contact = Contact(name=name, phone=phone or None, email=email or None, client_id=client_id)
    db.add(contact)
    db.flush()
    return contact


@router.post('/api/clients/{client_id}/contacts')
def add_contact(client_id: str, payload: NewContact, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        client = _load_client(db, client_id)
        phone, email = _normalized_contact_fields(payload.phone, payload.email)
        if not phone and not email:
            raise error(422, 'contact_missing', 'יש למלא טלפון או מייל')
        contact = _create_or_link(db, client.id, payload.name, phone, email)
        grant_open_cases(db, contact, client.id, payload.can_view_documents)
        audit(db, a.actor_id, 'contact_granted', contact.id, client_id=client.id,
              can_view_documents=payload.can_view_documents)
        db.commit()
        return contact_data(db, contact, client.id)


@router.patch('/api/contacts/{contact_id}')
def patch_contact(contact_id: str, payload: ContactPatch, request: Request):
    with factory_of(request)() as db:
        a = auth(request, db)
        require_staff(a)
        contact = db.get(Contact, contact_id)
        if not contact:
            raise error(404, 'not_found', 'איש הקשר לא נמצא')
        phone, email = _normalized_contact_fields(payload.phone, payload.email)
        others = [c for c in find_contact(db, phone, email) if c.id != contact.id]
        if others:
            raise error(409, 'conflict', 'הטלפון או המייל כבר רשומים לאיש קשר אחר')
        if payload.name is not None:
            contact.name = payload.name
        if payload.phone is not None:
            contact.phone = phone or None
        if payload.email is not None:
            contact.email = email or None
        if payload.active is not None:
            contact.active = payload.active
        if not contact.phone and not contact.email:
            raise error(422, 'contact_missing', 'לאיש קשר צריך להיות טלפון או מייל')
        audit(db, a.actor_id, 'contact_updated', contact.id,
              fields=sorted(k for k, v in payload.model_dump().items() if v is not None))
        db.commit()
        return contact_data(db, contact)
