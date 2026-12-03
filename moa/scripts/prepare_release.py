#!/usr/bin/env python3
"""Explicit allowlist export. Never publishes, initializes Git, or copies user state."""
import argparse,hashlib,json,re,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FILES=['server.py','editing.py','rendering.py','reference_captions.py','audio_cues.py','project_versions.py','footage_flow.py','local_generation.py','caption_timing.py','voiceover.py','talking_head.py','taste_materials.py','google_photos.py','sound_assets.py','portable_runtime.py','requirements.txt','README.md','.env.example','.gitignore','web/index.html','web/app.js','web/style.css','scripts/setup.py','scripts/run.py','scripts/prepare_release.py','scripts/release_smoke.py','scripts/local_model.py','scripts/local_server.py','tools/local_asr.py','tools/requirements-asr.lock.txt']
OPTIONAL=['tests/test_narrative_api.py','tests/test_story_flow.js','tests/test_private_reference_profiles.py','tests/test_voiceover_http.py','tests/test_voiceover.py','tests/test_talking_head.py','tests/test_caption_timing.py','tests/test_reference_captions.py','tests/test_workroom_frontend.js','tests/test_story_project.py','tests/test_local_generation.py','docs/taste-materials.md','tests/test_taste_materials.py','docs/assets.md','docs/release-readiness.md','docs/google-photos.md','docs/local-ai.md','scripts/reference_ocr.swift','tests/test_sound_assets.py','tests/test_google_photos.py','tests/test_portable_runtime.py']
FONT_FILES=['BodoniModa.ttf','NotoSerifKR.ttf','NotoSansKR.ttf','NotoSansMono.ttf','bodonimoda-OFL.txt','notoserifkr-OFL.txt','notosanskr-OFL.txt','notosansmono-OFL.txt','SOURCES.json']
def build(destination):
    destination=Path(destination).resolve()
    if destination.exists():raise ValueError('Destination exists; choose a new clean directory.')
    paths=[ROOT/p for p in FILES]+[ROOT/p for p in OPTIONAL if (ROOT/p).is_file()]+[ROOT/'assets/fonts'/p for p in FONT_FILES]
    for p in paths:
        if not p.is_file() or p.is_symlink():raise ValueError('Missing/linked release input: '+str(p.relative_to(ROOT)))
    destination.mkdir(parents=True)
    manifest=[]
    for p in paths:
        rel=p.relative_to(ROOT);target=destination/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
        manifest.append({'path':str(rel),'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'bytes':target.stat().st_size})
    forbidden=[]
    for p in destination.rglob('*'):
        if p.is_file() and p.suffix in ('.py','.js','.md','.html','.example','.txt'):
            text=p.read_text(errors='replace')
            for pattern in [r'/Users/[A-Za-z0-9_-]+/',r'ya29\.[A-Za-z0-9_-]+',r'AIza[A-Za-z0-9_-]{30,}',r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----']:
                if re.search(pattern,text):forbidden.append(str(p.relative_to(destination)))
    if forbidden:raise ValueError('Release audit rejected files: '+','.join(sorted(set(forbidden))))
    report={'files':manifest,'private_data_excluded':True,'git_history_in_candidate':(destination/'.git').exists(),'published':False,'application_license':'Destination repository existing CC BY-NC-SA 4.0; root LICENSE unchanged; bundled fonts SIL OFL 1.1'}
    (destination/'RELEASE_MANIFEST.json').write_text(json.dumps(report,indent=2)+'\n')
    return report
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('destination');a=parser.parse_args();r=build(a.destination);print(json.dumps({'files':len(r['files']),'published':False}))
