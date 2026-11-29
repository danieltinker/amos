"""Consistent SQLite + referenced object backup for the isolated local test build.

Run with the application stopped. PostgreSQL needs a separate pg_dump/restore
and object-version checkpoint procedure before its acceptance gate.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import zipfile

def backup(data_dir:Path, output:Path):
    if output.exists(): raise ValueError('Refusing to overwrite a backup')
    with tempfile.TemporaryDirectory() as tmp:
        snapshot=Path(tmp)/'test.sqlite'
        with sqlite3.connect(f'file:{data_dir / "test.sqlite"}?mode=ro',uri=True) as source, sqlite3.connect(snapshot) as target:
            source.backup(target)
            hashes=sorted({r[0] for r in target.execute('SELECT sha256 FROM documents')})
            # Restore requires a fresh sign-in, not replayed authentication state.
            target.execute('DELETE FROM sessions');target.execute('DELETE FROM challenges');target.commit()
        manifest={'schema':'tik.test-backup.v1','database_sha256':hashlib.sha256(snapshot.read_bytes()).hexdigest(),'objects':hashes}
        for sha in hashes:
            data=(data_dir/'objects'/sha).read_bytes()
            if hashlib.sha256(data).hexdigest()!=sha: raise ValueError('Object integrity failure')
        with zipfile.ZipFile(output,'x',compression=zipfile.ZIP_DEFLATED) as z:
            z.write(snapshot,'test.sqlite')
            z.writestr('manifest.json',json.dumps(manifest))
            for sha in hashes: z.write(data_dir/'objects'/sha,'objects/'+sha)
    return manifest

def restore(archive:Path,destination:Path):
    if destination.exists(): raise ValueError('Restore destination must be new')
    with zipfile.ZipFile(archive) as z:
        if sum(i.file_size for i in z.infolist())>500*1024*1024: raise ValueError('Backup exceeds test restore limit')
        manifest=json.loads(z.read('manifest.json'))
        if manifest.get('schema')!='tik.test-backup.v1': raise ValueError('Unknown backup format')
        hashes=manifest['objects']
        if not all(re.fullmatch('[a-f0-9]{64}',x) for x in hashes): raise ValueError('Invalid object name')
        expected={'manifest.json','test.sqlite'}|{'objects/'+h for h in hashes}
        if set(z.namelist())!=expected or len(z.namelist())!=len(expected): raise ValueError('Unexpected archive entries')
        data=z.read('test.sqlite')
        if hashlib.sha256(data).hexdigest()!=manifest['database_sha256']: raise ValueError('Database integrity failure')
        destination.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            target=Path(tmp)/'restored';(target/'objects').mkdir(parents=True,mode=0o700)
            (target/'test.sqlite').write_bytes(data)
            for sha in hashes:
                blob=z.read('objects/'+sha)
                if hashlib.sha256(blob).hexdigest()!=sha: raise ValueError('Object integrity failure')
                (target/'objects'/sha).write_bytes(blob)
            with sqlite3.connect(target/'test.sqlite') as db:
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('Corrupt SQLite database')
                if sorted({r[0] for r in db.execute('SELECT sha256 FROM documents')})!=hashes: raise ValueError('Incomplete object manifest')
            shutil.move(str(target),destination)
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['backup','restore']);p.add_argument('source',type=Path);p.add_argument('destination',type=Path)
    a=p.parse_args()
    result=backup(a.source,a.destination) if a.action=='backup' else restore(a.source,a.destination)
    print(f'{a.action} verified: {len(result["objects"])} referenced objects')
