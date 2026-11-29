"""Generate synthetic documents and an exact-hash extractor oracle for tests."""
from pathlib import Path
import hashlib
import json
import csv
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4

root=Path(__file__).resolve().parent.parent/'fixtures'
root.mkdir(exist_ok=True)
items={}

def document(key,label,kind,year=2025,owner='000000001',issuer='',pages=1,fields=None,complete=True):
    path=root/(key+'.pdf')
    c=canvas.Canvas(str(path),pagesize=A4,invariant=1)
    for page in range(1,pages+1):
        c.setFillColorRGB(.03,.12,.22);c.rect(0,760,595,82,fill=1,stroke=0)
        c.setFillColorRGB(1,1,1);c.setFont('Helvetica-Bold',22);c.drawString(40,795,'TIK / SYNTHETIC TEST DOCUMENT')
        c.setFillColorRGB(.05,.2,.25);c.setFont('Helvetica-Bold',20);c.drawString(40,715,label)
        c.setFont('Helvetica',12)
        for i,line in enumerate([f'Document type: {kind}',f'Tax year: {year}',f'Owner test identifier: {owner}',
                                f'Issuer: {issuer or "TEST PROVIDER"}',f'Page {page} of {pages}',
                                'NOT A VALID TAX FORM. NOT FOR SUBMISSION.']):
            c.drawString(40,675-i*27,line)
        for i,f in enumerate(fields or []):
            if f['page']==page:
                c.drawString(40,440-i*45,f"Source field {f.get('source_code') or '-'}: {f['value']}")
        c.setStrokeColorRGB(.75,.83,.85);c.line(40,120,550,120)
        c.setFont('Helvetica',10);c.drawString(40,90,'Fixture matching proves orchestration; it does not prove OCR or Liram integration.')
        c.showPage()
    c.save()
    items[key]={'file':path.name,'label':label,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
        'proposal':{'kind':kind,'year':year,'owner_identifier':owner,'issuer':issuer or None,
            'pages_covered':list(range(1,pages+1)),'complete':complete,'fields':fields or [],
            'provider':'fixture','warnings':['Synthetic fixture. Target Liram mapping unverified.']}}

document('106','Form 106 / two pages','106',issuer='EMPLOYER-A',pages=2,fields=[
    {'label':'הכנסת שכר לדוגמה','source_code':'158','value':'120000.00','page':1,'evidence':'Synthetic source field 158: 120000.00'},
    {'label':'מס שנוכה לדוגמה','source_code':'042','value':'12000.00','page':2,'evidence':'Synthetic source field 042: 12000.00'}])
document('provident','Provident fund certificate','provident',fields=[
    {'label':'הפקדות לדוגמה','source_code':None,'value':'6000.00','page':1,'evidence':'Synthetic total contributions 6000.00'}])
document('106-old-year','Previous year 106','106',year=2024,issuer='EMPLOYER-A')
document('106-other-person','Another owner 106','106',owner='000000003',issuer='EMPLOYER-A')
document('106-employer-b','Second employer 106','106',issuer='EMPLOYER-B')
document('106-corrected','Corrected 106','106',issuer='EMPLOYER-A',fields=[
    {'label':'הכנסת שכר מתוקנת','source_code':'158','value':'121000.00','page':1,'evidence':'Corrected synthetic total 121000.00'}])
document('receipt','Receipt / payment evidence only','receipt',fields=[
    {'label':'סכום קבלה','source_code':None,'value':'500.00','page':1,'evidence':'Receipt total 500.00; no tax invoice'}])
document('tax-invoice','Tax invoice / sample','tax_invoice',fields=[
    {'label':'סכום לפני מע״מ','source_code':None,'value':'1000.00','page':1,'evidence':'Net 1000.00'},
    {'label':'מע״מ מופיע','source_code':None,'value':'180.00','page':1,'evidence':'VAT shown 180.00; deductibility requires review'}])
document('partial','Incomplete source document','provident',complete=False)
(root/'manifest.json').write_text(json.dumps(items,ensure_ascii=False,indent=2))
with (root/'customers-example.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['identifier','name','phone','email'])
    w.writerows([['000000001','מאיה לוי · דוגמה','',''],['000000004','לקוח חדש · דוגמה','','']])
print(f'Generated {len(items)} synthetic PDF fixtures')
