#!/usr/bin/env python3
"""Create a version-neutral local render environment; never downloads personal data."""
import os,subprocess,sys,venv,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[1]
if not (3,11)<=sys.version_info[:2]<=(3,13):raise SystemExit('Use Python 3.11–3.13. Example: python3.11 scripts/setup.py')
if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):raise SystemExit('Install FFmpeg (including ffprobe) and add both to PATH first.')
env=root/'.venv'
venv.EnvBuilder(with_pip=True,symlinks=os.name!="nt").create(env)
python=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
subprocess.run([str(python),'-m','pip','install','-r',str(root/'requirements.txt')],check=True)
print('Setup complete. Start: '+str(python)+' scripts/run.py')
