from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from app.config import Settings,ROOT
from app.main import create_app
from scripts.backup_test import backup,restore

def test_backup_restore_database_and_originals(tmp_path):
    data=tmp_path/'original'
    app=create_app(Settings(data_dir=data,workers=False))
    with TestClient(app) as c:
        csrf=c.post('/api/test/staff-login').json()['csrf'];c.headers['X-CSRF-Token']=csrf
        r=c.post('/api/cases/demo-maya-2025/uploads',data={'upload_id':'backup'},files={'file':('106.pdf',(ROOT/'fixtures/106.pdf').read_bytes())})
        doc=r.json()['receipt_id']
    archive=tmp_path/'backup.zip';backup(data,archive)
    target=tmp_path/'restored';restore(archive,target)
    restored=create_app(Settings(data_dir=target,workers=False))
    with TestClient(restored) as c:
        assert c.get('/api/cases').status_code==401
        csrf=c.post('/api/test/staff-login').json()['csrf'];c.headers['X-CSRF-Token']=csrf
        assert c.get('/api/documents/'+doc+'/content').content==(ROOT/'fixtures/106.pdf').read_bytes()

def test_restore_refuses_existing_destination(tmp_path):
    with pytest.raises(ValueError): restore(tmp_path/'missing.zip',tmp_path)
