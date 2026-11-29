"""Run from a terminal: python3 scripts/start_test.py [--port 8000].

No downloaded .command launcher, no security-setting changes. First run installs
the pinned Python dependencies in a project-local virtual environment.
"""
import os
from pathlib import Path
import subprocess
import sys
import venv

def main():
    root=Path(__file__).resolve().parent.parent
    python=root/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(root/'.venv')
        subprocess.run([str(python),'-m','pip','install','-r',str(root/'requirements.txt')],check=True)
    if not (root/'dist/index.html').exists():
        raise SystemExit('Frontend build missing. Run npm ci and npm run build first.')
    subprocess.run([str(python),str(root/'scripts/dev.py'),*sys.argv[1:]],check=True,cwd=root)

if __name__=='__main__':
    main()
