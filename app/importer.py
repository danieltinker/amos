from io import BytesIO, StringIO
import csv
import zipfile
from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select
from .db import Client, Case, ImportBatch, audit
from .integration import fingerprint
from .contacts import grant_enrolled_contacts

def baseline(db):
    return fingerprint(sorted((c.id,c.version) for c in db.scalars(select(Client))))

def preview(db,data,filename,year):
    if len(data)>5*1024*1024: raise HTTPException(422,'קובץ ייבוא גדול מדי')
    try:
        if filename.lower().endswith('.xlsx'):
            with zipfile.ZipFile(BytesIO(data)) as archive:
                if sum(i.file_size for i in archive.infolist())>30*1024*1024:
                    raise ValueError('Workbook expansion limit')
            book=load_workbook(BytesIO(data),read_only=True,data_only=False)
            table=list(book.active.iter_rows(values_only=True))
            book.close()
        else:
            table=list(csv.reader(StringIO(data.decode('utf-8-sig'))))
        if not table or len(table)>10001: raise ValueError('Row count')
        aliases={'מספר תיק':'identifier','ת.ז':'identifier','תעודת זהות':'identifier','שם תיק':'name','שם':'name',
                 'טלפון':'phone','מייל':'email'}
        headers=[aliases.get(str(x).strip(),str(x).strip()) for x in table[0]]
        if not {'identifier','name'}<=set(headers): raise ValueError('Missing headers')
        rows=[]; seen=set()
        for values in table[1:]:
            if not any(x is not None and str(x).strip() for x in values): continue
            row=dict(zip(headers,values))
            ident=str(row['identifier']).strip().zfill(9)
            name=str(row['name'] or '').strip()
            if len(ident)!=9 or not ident.isdigit() or not name or ident in seen: raise ValueError('Invalid/duplicate row')
            if any(str(v).startswith(('=','+','@')) for v in [name]): raise ValueError('Formula-like value')
            seen.add(ident)
            rows.append({'identifier':ident,'name':name,'phone':str(row.get('phone') or ''),'email':str(row.get('email') or '')})
        old={x.identifier:x for x in db.scalars(select(Client))}
        diff={'added':[x for x in rows if x['identifier'] not in old],
              'changed':[x for x in rows if x['identifier'] in old and x['name']!=old[x['identifier']].name],
              'absent':[{'identifier':x.identifier,'name':x.name} for k,x in old.items() if k not in seen],
              'unchanged':sum(1 for x in rows if x['identifier'] in old and x['name']==old[x['identifier']].name),
              'baseline':baseline(db)}
        batch=ImportBatch(year=year,rows=rows,diff=diff)
        db.add(batch);db.commit()
        return batch
    except HTTPException: raise
    except Exception: raise HTTPException(422,'נדרש CSV או XLSX עם identifier ו־name, מזהים תקינים וללא כפילויות')

def apply(db,batch,actor):
    if batch.status=='applied': return batch
    if baseline(db)!=batch.diff['baseline']: raise HTTPException(409,'רשימת הלקוחות השתנתה; נדרש ייבוא מקדים מחדש')
    for row in batch.rows:
        client=db.scalar(select(Client).where(Client.identifier==row['identifier']))
        if not client:
            client=Client(**row)
            db.add(client);db.flush()
        elif client.name!=row['name']:
            client.name=row['name'];client.version+=1
        if not db.scalar(select(Case).where(Case.client_id==client.id,Case.year==batch.year)):
            case=Case(client_id=client.id,year=batch.year)
            db.add(case);db.flush()
            grant_enrolled_contacts(db,case)
    batch.status='applied'
    audit(db,actor,'import_applied',batch.id,added=len(batch.diff['added']),absent_retained=len(batch.diff['absent']))
    db.commit()
    return batch
