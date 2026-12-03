#!/usr/bin/env python3
"""Synthetic-only first render proof through public local HTTP endpoints."""
import base64,hashlib,io,json,os,socket,subprocess,sys,time,urllib.request
from pathlib import Path
from PIL import Image
os.environ.setdefault('MOA_FONT_MODE','portable')
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'smoke-output'
if OUT.exists() or (ROOT/'data/state.json').exists():raise SystemExit('Use a fresh release folder; this check never touches existing projects.')
OUT.mkdir()
Image.new('RGB',(720,1280),'#213b4b').save(OUT/'photo.png')
subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=c=0x39472d:s=720x1280:r=30','-t','2','-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(OUT/'video.mp4')],check=True)
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
env=dict(os.environ,MOA_FONT_MODE='portable')
process=subprocess.Popen([sys.executable,str(ROOT/'scripts/run.py'),'--port',str(port)],cwd=ROOT,env=env,stdout=(OUT/'server.log').open('w'),stderr=subprocess.STDOUT)
base=f'http://127.0.0.1:{port}'
def call(path,body=None,headers=None):
    if isinstance(body,dict):body=json.dumps(body).encode();headers={'Content-Type':'application/json',**(headers or {})}
    request=urllib.request.Request(base+path,data=body,headers=headers or {})
    with urllib.request.urlopen(request,timeout=60) as response:return json.load(response)
try:
    for _ in range(100):
        try:call('/api/health');break
        except Exception:time.sleep(.1)
    assert call('/api/state').get('local_reference_profiles',[])==[],'Fresh install must not contain private reference profiles'
    project=call('/api/projects',{'title':'SYNTHETIC RELEASE CHECK','duration':4})
    ident=project['id'];assets=[]
    for file in ('photo.png','video.mp4'):
        result=call('/api/items/'+ident+'/footage',(OUT/file).read_bytes(),{'X-Filename':file,'Content-Type':'application/octet-stream'})
        assets.append(result['footage'][-1]['id'])
    rows=[]
    for n,text in enumerate(['My own day','나의 하루']):
        rows.append({'id':str(n),'start':n*2,'end':n*2+2,'adaptation':text,'footage_id':assets[n],'source_in':0,'source_out':2,'caption_style':{'font_family':'didot','font_size':12,'weight':'normal','background_opacity':0,'position_y':55}})
    call('/api/items/'+ident+'/timeline',{'rows':rows})
    reopened=call('/api/items/'+ident+'/editor')
    assert [r['adaptation'] for r in reopened['timeline']['rows']]==['My own day','나의 하루']
    assert len(reopened['footage'])==2
    previews=[]
    for row in rows:
        preview=call('/api/caption-preview',{'text':row['adaptation'],'caption_style':row['caption_style']})
        previews.append(base64.b64decode(preview['image'].split(',')[1]))
    call('/api/items/'+ident+'/render',{})
    for _ in range(180):
        result=call('/api/items/'+ident+'/editor');job=result['jobs']['render']
        if job['status'] in ('completed','error'):break
        time.sleep(1)
    assert job['status']=='completed',job
    video=urllib.request.urlopen(base+result['render']['url']).read();(OUT/'first-render.mp4').write_bytes(video)
    subprocess.run(['ffmpeg','-v','error','-i',str(OUT/'first-render.mp4'),'-f','null','-'],check=True)
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(OUT/'first-render.mp4')]))
    stream=next(s for s in probe['streams'] if s['codec_type']=='video');assert (stream['width'],stream['height'])==(720,1280)
    sys.path.insert(0,str(ROOT));import rendering,editing
    fonts=[Path(rendering.caption_font(editing.caption_style(r['caption_style']),r['adaptation'],86)[3]).name for r in rows]
    assert fonts==['BodoniModa.ttf','NotoSerifKR.ttf'],fonts
    parity=[]
    for n,preview in enumerate(previews):
        check=OUT/f'caption-check-{n}.png'
        rendering.caption_png({'row':rows[n],'caption_style':editing.caption_style(rows[n]['caption_style'])},check)
        assert check.read_bytes()==preview,'Preview differs from caption renderer'
        frame=subprocess.check_output(['ffmpeg','-v','error','-ss',str(n*2+.5),'-i',str(OUT/'first-render.mp4'),'-frames:v','1','-f','image2pipe','-vcodec','png','-threads','1','-'])
        expected=Image.open(io.BytesIO(preview)).getchannel('A').point(lambda a:255 if a>64 else 0).getbbox()
        actual=Image.open(io.BytesIO(frame)).convert('RGB');mask=Image.new('L',actual.size)
        mask.putdata([255 if min(pixel)>92 else 0 for pixel in actual.getdata()]);bounds=mask.getbbox()
        assert expected and bounds and max(abs(a-b) for a,b in zip(expected,bounds))<=2,(expected,bounds)
        parity.append({'font':fonts[n],'preview_png_reproduced':True,'preview_bounds':expected,'mp4_bounds':bounds})
    report={'synthetic_only':True,'private_reference_profiles_absent':True,'photo_imported':True,'video_imported':True,'save_reopen':True,'render_download_full_decode':True,'width':stream['width'],'height':stream['height'],'duration':float(probe['format']['duration']),'fonts':fonts,'caption_parity':parity,'external_keys_used':False,'mp4_sha256':hashlib.sha256(video).hexdigest(),'project_id':ident}
    (OUT/'report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
finally:
    process.terminate();process.wait(timeout=10)
