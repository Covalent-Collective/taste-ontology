"""Portable runtime resolution; no user-specific installation paths."""
import os, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def portable_fonts():
    return os.environ.get('MOA_FONT_MODE')=='portable' or not Path('/System/Library/Fonts/AppleSDGothicNeo.ttc').is_file()

def renderer_python(root=ROOT):
    explicit=os.environ.get('MOA_RENDER_PYTHON')
    candidates=[explicit] if explicit else [str(Path(root)/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')),str(Path(root)/'.venv-render'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')),sys.executable]
    if not explicit and os.name!='nt':
        candidates[2:2]=[str(path) for path in sorted((Path(root)/'.venv-render/bin').glob('python3.*')) if path.is_file()]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            try:
                if subprocess.run([candidate,'-c','from PIL import Image,ImageFont'],capture_output=True,timeout=10).returncode==0:return candidate
            except (OSError,subprocess.TimeoutExpired):pass
    raise ValueError('Pillow 렌더 환경이 없습니다. python -m pip install -r requirements.txt 를 실행하세요.')

def bundled_font(family,text):
    korean=any('\u1100'<=c<='\u11ff' or '\u3130'<=c<='\u318f' or '\uac00'<=c<='\ud7af' for c in text)
    name='NotoSansKR.ttf'
    if family=='didot':name='NotoSerifKR.ttf' if korean else 'BodoniModa.ttf'
    elif family=='serif':name='NotoSerifKR.ttf'
    elif family=='mono' and not korean:name='NotoSansMono.ttf'
    path=ROOT/'assets'/'fonts'/name
    if not path.is_file():raise ValueError('배포 글꼴이 없습니다. assets/fonts 폴더를 확인하세요.')
    return str(path)
