from sqlalchemy import select
from .db import Client, Case, Contact, Grant, Requirement
from .contracts import KINDS

def seed(db):
    if db.scalar(select(Client.id).limit(1)):
        return
    clients = [
        ('demo-maya','מאיה לוי · דוגמה','000000001','services','ייעוץ ועיצוב','972500000001',8250000),
        ('demo-noam','נועם כהן · דוגמה','000000002','shop','חנות שכונתית','972500000002',6840000),
        ('demo-dana','דנה רז · דוגמה','000000003','services','נותנת שירותים','972500000003',7150000),
    ]
    for key, name, ident, sector, occupation, number, profit in clients:
        c = Client(id=key,name=name,identifier=ident,sector=sector,occupation=occupation,
                   phone=number,email=key+'@example.invalid')
        db.add(c)
        db.flush()
        for year in [2025,2024]:
            case = Case(id=f'{key}-{year}',client_id=key,year=year,profit_agorot=profit,
                        profit_source='נתון סינתטי לבדיקת כלל הסף')
            db.add(case)
            db.flush()
            kinds = ['106','provident'] if sector=='services' else ['867','arnona']
            for kind in kinds:
                db.add(Requirement(id=f'{key}-{year}-{kind}',case_id=case.id,kind=kind,
                       label=KINDS[kind],owner_identifier=ident,issuer='EMPLOYER-A' if kind=='106' else ''))
        contact = Contact(id=key+'-contact',phone=number,name=name,client_id=key)
        db.add(contact)
        db.flush()
        for year in [2025,2024]:
            db.add(Grant(contact_id=contact.id,case_id=f'{key}-{year}',can_view_documents=True))
    db.commit()
