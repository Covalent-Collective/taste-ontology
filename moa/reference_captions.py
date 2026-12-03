"""Local macOS Vision text tracks. Never sends frames outside the Mac."""
import copy, json, math, shutil, subprocess, threading, tempfile
from pathlib import Path
import editing

INTERVAL=.25
_GATE=threading.Lock()

def color_distance(a,b):
    return max(abs(int(a[i:i+2],16)-int(b[i:i+2],16)) for i in (1,3,5))

def build_tracks(frames,duration):
    tracks=[]; active=[]
    for frame in frames:
        t=float(frame['time']); w=float(frame['width']); h=float(frame['height'])
        scale=min(720/w,1280/h); ox=(720-w*scale)/2; oy=(1280-h*scale)/2
        current=[]; used=set()
        for box in frame['texts'][:60]:
            text=str(box['text']).strip()
            if not text or len(text)>500:continue
            x=(ox+(box['x']+box['width']/2)*w*scale)/720*100
            y=(oy+(box['y']+box['height']/2)*h*scale)/1280*100
            style=dict(editing.CAPTION_DEFAULTS,font_size=round(max(2,min(16,box['height']*h*scale/720*100/0.8)),2),position_x=round(x,2),position_y=round(y,2),color=box.get('color','#FFFFFF'),background_opacity=0)
            match=next((a for a in active if id(a) not in used and a['text']==text and abs(a['caption_style']['position_x']-x)<3 and abs(a['caption_style']['position_y']-y)<3 and abs(a['caption_style']['font_size']-style['font_size'])<max(.35,style['font_size']*.15) and color_distance(a['caption_style']['color'],style['color'])<45 and abs(a['end']-t)<.01),None)
            if match:
                match['end']=min(duration,t+INTERVAL);used.add(id(match));current.append(match)
            else:
                cue={'start':round(t,3),'end':round(min(duration,t+INTERVAL),3),'text':text,'caption_style':style,'confidence':round(float(box.get('confidence',0)),3)}
                tracks.append(cue);current.append(cue)
        active=current
    return sorted(tracks,key=lambda c:(c['start'],c['caption_style']['position_y'],c['caption_style']['position_x']))

def analyze(s,item_id,payload=None):
    if not shutil.which('swift'):raise ValueError('레퍼런스 자막 인식에는 이 Mac의 Swift와 Vision이 필요합니다.')
    if not _GATE.acquire(False):raise ValueError('다른 레퍼런스 자막을 인식 중입니다. 잠시 후 다시 시도하세요.')
    try:
        with s.LOCK:
            item=copy.deepcopy(s.get_item(s.read_state(),item_id));sha=editing.checksum(item);duration=editing.duration(item)
        if duration>120:raise ValueError('레퍼런스 자막 인식은 120초 이하 영상만 지원합니다.')
        source=(s.DATA/'media'/item_id/'source.mp4').resolve()
        if not source.is_file() or (s.DATA/'media').resolve() not in source.parents:raise ValueError('원본 영상이 없습니다.')
        try:
            with tempfile.TemporaryDirectory(prefix='reel-caption-frames-') as folder:
                s.run(['ffmpeg','-nostdin','-v','error','-i',str(source),'-vf','fps=4:start_time=0:round=up,scale=1280:1280:force_original_aspect_ratio=decrease','-frames:v',str(math.ceil(duration/INTERVAL)),'-threads','1',str(Path(folder)/'frame-%04d.jpg')],90)
                result=s.run(['swift',str(s.ROOT/'scripts/reference_ocr.swift'),folder,str(duration),str(INTERVAL)],480)
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            raise ValueError('로컬 자막 인식을 완료하지 못했습니다. 원본 영상과 macOS Vision 사용 가능 여부를 확인하세요.') from exc
        frames=json.loads(result.stdout); cues=build_tracks(frames,duration)
        metadata={'cues':cues,'source_sha256':sha,'method':'local_vision_ocr','sample_interval':INTERVAL,'recognition_strategy':'vision_ko_en_separate_passes_v1','created_at':s.now(),'warnings':['위치·크기·색상은 영상에서 추정했습니다. 정확한 글꼴·굵기·인물 뒤 가림은 자동 복원하지 않습니다.','0.25초 간격 인식으로 짧은 자막과 애니메이션이 누락될 수 있습니다. 배경 글자도 인식될 수 있어 확인이 필요합니다.']}
        if any(c['confidence'] < .5 for c in cues):
            metadata['warnings'].append('신뢰도가 낮은 자막 후보가 포함되어 있습니다. 원본 화면과 대조해 문구를 확인하세요.')
        with s.LOCK:
            state=s.read_state();current=s.get_item(state,item_id)
            if editing.checksum(current)!=sha:raise ValueError('인식 중 원본이 변경되어 결과를 저장하지 않았습니다.')
            editing.preserve(current,'reference_captions',metadata);s.write_state(state)
            return editing.snapshot(s,current)
    finally:_GATE.release()
