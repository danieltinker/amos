"""Activity history in plain terms for the settings screen (staff). `/api/audit` stays as it was."""
from fastapi import APIRouter, Request
from sqlalchemy import func, select

from ..contracts import KINDS
from ..db import Audit, Case, Client, Contact, Document, Packet, Requirement
from .deps import auth, factory_of, require_staff
from .serializers import actor_name, effective_kind_year

router = APIRouter()


def client_object_ids(db, client_id):
    """Every id an audit entry about this client can carry as its object."""
    case_ids = list(db.scalars(select(Case.id).where(Case.client_id == client_id)))
    ids = {client_id, *case_ids}
    if case_ids:
        ids.update(db.scalars(select(Requirement.id).where(Requirement.case_id.in_(case_ids))))
        ids.update(db.scalars(select(Document.id).where(Document.case_id.in_(case_ids))))
        ids.update(db.scalars(select(Packet.id).where(Packet.case_id.in_(case_ids))))
    ids.update(db.scalars(select(Contact.id).where(Contact.client_id == client_id)))
    return ids


class Resolver:
    """Turns an audit object id into client, document and year, with per-request caching."""

    def __init__(self, db):
        self.db = db
        self.names = {}

    def actor(self, actor):
        if actor not in self.names:
            self.names[actor] = actor_name(self.db, actor)
        return self.names[actor]

    def _case(self, case_id):
        return self.db.get(Case, case_id) if case_id else None

    def describe(self, object_id, details):
        db = self.db
        document = db.get(Document, object_id)
        case = None
        client = None
        if document:
            case = self._case(document.case_id or (details or {}).get('case_id'))
        elif (requirement := db.get(Requirement, object_id)) is not None:
            case = self._case(requirement.case_id)
        elif (packet := db.get(Packet, object_id)) is not None:
            case = self._case(packet.case_id)
        elif (contact := db.get(Contact, object_id)) is not None:
            client = db.get(Client, contact.client_id) if contact.client_id else None
        else:
            case = self._case(object_id)
            client = db.get(Client, object_id) if case is None else None
        if case is not None:
            client = db.get(Client, case.client_id)
        return client, document, case

    def item(self, row):
        client, document, case = self.describe(row.object_id, row.details)
        document_view = None
        year = case.year if case else None
        if document:
            kind, doc_year = effective_kind_year(document)
            document_view = {'id': document.id, 'filename': document.filename,
                             'kind_label': KINDS.get(kind) if kind else None}
            year = year or doc_year
        return {'id': row.id, 'time': row.created_at, 'action': row.action, 'actor': row.actor,
                'actor_name': self.actor(row.actor), 'object_id': row.object_id,
                'client': {'id': client.id, 'name': client.name} if client else None,
                'document': document_view, 'year': year, 'details': row.details}


@router.get('/api/history')
def history(request: Request, limit: int = 50, offset: int = 0, document_id: str = '', client_id: str = ''):
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    with factory_of(request)() as db:
        require_staff(auth(request, db))
        query = select(Audit)
        if document_id:
            query = query.where(Audit.object_id == document_id)
        if client_id:
            query = query.where(Audit.object_id.in_(client_object_ids(db, client_id)))
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = db.scalars(query.order_by(Audit.created_at.desc(), Audit.id).offset(offset).limit(limit))
        resolver = Resolver(db)
        return {'total': total, 'items': [resolver.item(row) for row in rows]}
