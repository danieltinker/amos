import argparse
import os
import sys
from pathlib import Path

root=Path(__file__).resolve().parent.parent
venv=root/'.venv'
venv_python=venv/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
if venv_python.exists() and Path(sys.prefix).resolve()!=venv.resolve():
    os.execv(str(venv_python),[str(venv_python),str(Path(__file__).resolve()),*sys.argv[1:]])
os.chdir(root)
sys.path.insert(0,str(root))
# Optional development-only dependency path. The packaged release uses a venv.
runtime=os.getenv('TIK_DEV_DEPENDENCIES')
if runtime: sys.path.insert(0,runtime)
parser=argparse.ArgumentParser()
parser.add_argument('--port',type=int,default=int(os.getenv('PORT','3000')))
parser.add_argument('--host',default='127.0.0.1')
args,_=parser.parse_known_args()
import uvicorn
uvicorn.run('app.main:app',host=args.host,port=args.port,access_log=False)
