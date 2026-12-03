#!/usr/bin/env python3
"""Local-only Reel Studio. Python stdlib + optional installed FFmpeg."""
import sys, editing, rendering, reference_captions, audio_cues, project_versions, footage_flow, local_generation, google_photos, sound_assets, taste_materials, caption_timing
import argparse, hashlib, io, json, mimetypes, os, re, shutil, subprocess, tempfile, threading, uuid, zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse, unquote, parse_qs

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
LOCK = threading.RLock()
SOURCES = {'saved','dm_sent','dm_received','story_shared','manual'}
MAX_IMPORT = 25 * 1024 * 1024
MAX_VIDEO = 200 * 1024 * 1024
VERSION = 'local-1.0.0'

def now(): return datetime.now(timezone.utc).isoformat()
def short(value, n=8000): return str(value or '')[:n]
def normalize_url(raw):
    try:
        u = urlparse(str(raw).strip())
        if u.scheme not in ('https','http') or u.username is not None or u.password is not None:
            raise ValueError()
        if u.hostname in ('instagram.com','www.instagram.com','m.instagram.com'):
            if u.port not in (None,443,80): raise ValueError()
            m = re.fullmatch(r'/(reels?|p)/([A-Za-z0-9_-]{3,80})/?', u.path)
            if not m: raise ValueError()
            return 'https://www.instagram.com/' + ('p' if m[1]=='p' else 'reel') + '/' + m[2] + '/'
        # Only video references, never playlist URLs or arbitrary/ported hosts.
        if u.netloc.lower() not in ('youtube.com','www.youtube.com','m.youtube.com','youtu.be') or u.params:
            raise ValueError()
        query = parse_qs(u.query, keep_blank_values=True)
        if 'list' in query: raise ValueError()
        if u.hostname == 'youtu.be':
            m = re.fullmatch(r'/([A-Za-z0-9_-]{11})/?', u.path)
            video_id = m[1] if m else ''
        elif u.path == '/watch':
            ids = query.get('v', [])
            video_id = ids[0] if len(ids) == 1 else ''
        else:
            m = re.fullmatch(r'/shorts/([A-Za-z0-9_-]{11})/?', u.path)
            video_id = m[1] if m else ''
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id): raise ValueError()
        return 'https://www.youtube.com/watch?v=' + video_id
    except Exception:
        raise ValueError('Instagram 릴스·게시물 또는 YouTube 영상 링크를 넣어 주세요. 재생목록은 지원하지 않습니다.')

def content_shortcode(url):
    u = urlparse(url)
    return parse_qs(u.query)['v'][0] if u.hostname == 'www.youtube.com' else u.path.strip('/').split('/')[-1]

def event_time(value):
    if value in (None,'',0): return None
    try:
        if isinstance(value,(int,float)):
            d = datetime.fromtimestamp(value / 1000 if value > 10**11 else value, timezone.utc)
        else:
            d = datetime.fromisoformat(str(value).replace('Z','+00:00'))
            if not d.tzinfo: d = d.replace(tzinfo=timezone.utc)
        if d.year < 2000 or d.year > 2100: return None
        return d.isoformat()
    except (ValueError,OverflowError,OSError): return None

def clean_item(item, source='manual'):
    url = normalize_url(item.get('url') or item.get('href'))
    kind = item.get('source',source)
    if kind not in SOURCES: kind='manual'
    return {'url':url,'title':short(item.get('title'),160),'caption':short(item.get('caption')),
            'collection':short(item.get('collection'),100),'source':kind,
            'happened_at':event_time(item.get('happened_at',item.get('timestamp')))}

def parse_json_export(value, filename, include_messages=False, own_name=''):
    rows, warnings = [], []
    lower = filename.lower()
    is_messages = isinstance(value,dict) and isinstance(value.get('messages'),list)
    if is_messages:
        if not include_messages:
            return [], ['메시지 파일을 건너뛰었습니다. 메시지 가져오기는 기본 해제입니다.'], 'messages'
        if not own_name.strip():
            return [], ['메시지 발신 방향을 구분하려면 내보내기에 표시된 본인 이름을 입력하세요.'], 'messages'
        names = {str(m.get('sender_name','')) for m in value['messages'] if isinstance(m,dict)}
        if own_name.strip() not in names:
            return [], ['입력한 본인 이름이 이 메시지 파일과 일치하지 않아 가져오지 않았습니다.'], 'messages'
        for m in value['messages'][:20000]:
            if not isinstance(m,dict): continue
            links = []
            share = m.get('share')
            if isinstance(share,dict): links.extend([share.get('link'),share.get('url')])
            links += re.findall(r'https?://[^\s<>"\)]+', str(m.get('content','')))
            for link in set(x for x in links if isinstance(x,str)):
                try: rows.append(clean_item({'url':link,'source':'dm_sent' if m.get('sender_name')==own_name.strip() else 'dm_received','happened_at':m.get('timestamp_ms')}))
                except ValueError: pass
        return rows,warnings,'messages'
    # Explicit saved-export shapes only. Do not scan arbitrary account JSON for links.
    if isinstance(value,list): entries=value
    elif isinstance(value,dict):
        entries=value.get('saved_saved_media',value.get('saved_media',value.get('items')))
        if entries is None:
            return [], ['지원하는 Saved JSON 구조가 아닙니다. saved_saved_media 또는 items 목록이 필요합니다.'], 'unknown'
    else: return [], ['JSON 목록 또는 객체가 필요합니다.'], 'unknown'
    if not isinstance(entries,list): return [], ['내보내기 목록 형식이 올바르지 않습니다.'], 'unknown'
    for entry in entries[:20000]:
        if not isinstance(entry,dict): continue
        if entry.get('url') or entry.get('href'):
            try: rows.append(clean_item(entry,'saved'))
            except ValueError: pass
            continue
        nodes = list(entry.get('string_list_data',[])) if isinstance(entry.get('string_list_data',[]),list) else []
        mapping=entry.get('string_map_data',{})
        if isinstance(mapping,dict): nodes += list(mapping.values())
        for node in nodes:
            if not isinstance(node,dict) or not node.get('href'): continue
            try: rows.append(clean_item({'url':node['href'],'source':'saved','happened_at':node.get('timestamp'), 'title':entry.get('title',''),'collection':entry.get('collection','')}))
            except ValueError: pass
    if not rows: warnings.append('지원되는 Instagram·YouTube 영상 링크가 없습니다.')
    return rows,warnings,'saved'

def preview_export(blob, filename, include_messages=False, own_name=''):
    if len(blob)>MAX_IMPORT: raise ValueError('내보내기는 25MB 이하만 지원합니다. 필요한 JSON만 선택해 주세요.')
    rows,warnings,files=[],[],[]
    entries=[]
    if filename.lower().endswith('.zip'):
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                infos=archive.infolist()
                if len(infos)>2000: raise ValueError('ZIP 파일 항목이 2,000개를 넘습니다. 필요한 JSON만 선택해 주세요.')
                total=0
                for info in infos:
                    parts=PurePosixPath(info.filename).parts
                    if info.filename.startswith('/') or '..' in parts or '\\' in info.filename:
                        raise ValueError('안전하지 않은 ZIP 경로가 있어 중단했습니다.')
                    if info.is_dir() or not info.filename.lower().endswith('.json'): continue
                    total+=info.file_size
                    if total>40*1024*1024 or info.file_size>MAX_IMPORT or info.file_size/max(info.compress_size,1)>200:
                        raise ValueError('ZIP 압축 해제 한도를 넘었습니다. 필요한 JSON 파일만 선택해 주세요.')
                    # Leave unrelated private account files unread.
                    low=info.filename.lower()
                    if not any(k in low for k in ('saved','message_','messages/')): continue
                    entries.append((info.filename,archive.read(info)))
        except zipfile.BadZipFile: raise ValueError('손상되었거나 지원하지 않는 ZIP 파일입니다.')
    else: entries=[(filename,blob)]
    for name,contents in entries:
        try: value=json.loads(contents.decode('utf-8-sig'))
        except (UnicodeDecodeError,json.JSONDecodeError):
            warnings.append('읽을 수 없는 JSON 파일을 건너뛰었습니다.'); continue
        parsed,notes,kind=parse_json_export(value,name,include_messages,own_name)
        rows.extend(parsed); warnings.extend(notes)
        files.append({'name':Path(name).name,'kind':kind,'count':len(parsed)})
    seen=set(); unique=[]
    for row in rows:
        key=(row['url'],row['source'],row['happened_at'])
        if key not in seen: seen.add(key); unique.append(row)
    if not entries: warnings.append('ZIP에서 Saved 또는 Messages JSON을 찾지 못했습니다. JSON 형식의 내보내기를 선택하세요.')
    return {'items':unique,'warnings':list(dict.fromkeys(warnings)),'files':files,'counts':{'found':len(rows),'unique':len(unique),'duplicates':len(rows)-len(unique)},'local_only':True}

TOPICS=[('기록·회고',['기록','회고','일기','journal','노트']),('창작·디자인',['창작','디자인','편집','creative','design','콘텐츠']),('성장·습관',['습관','루틴','성장','목표','habit']),('관계·사랑',['관계','사랑','친구','마음','love']),('일·사업',['사업','브랜드','창업','비즈니스','work']),('여행·공간',['여행','공간','도시','travel','카페'])]
def analyze_text(caption):
    text=short(caption); low=text.lower()
    if not text.strip(): return {'status':'missing','method':'local-keyword-rules-v1','topics':[],'hook':None,'cta':None}
    topics=[]
    for label,words in TOPICS:
        hits=[w for w in words if w in low]
        if hits: topics.append({'label':label,'evidence':', '.join(hits)})
    first=re.split(r'(?<=[.!?。！？])\s*|\n',text)[0][:160]
    hook='설명형'
    if '?' in first or any(w in first for w in ['나요','왜','어떻게']): hook='질문형'
    elif re.search(r'\d+',first): hook='숫자 제시형'
    elif any(w in first for w in ['하지 마','아니','하지만','그런데']): hook='대조형'
    cta=next((w for w in ['저장','댓글','공유','팔로우','해보세요','펼쳐볼까요'] if w in text),None)
    return {'status':'complete','method':'local-keyword-rules-v1','topics':topics,'hook':{'label':hook,'evidence':first},'cta':{'label':cta,'evidence':cta} if cta else None,'note':'제공된 텍스트의 규칙 기반 분류입니다. 실제 영상의 주제·훅·취향을 확인한 결과가 아닙니다.'}

def blank_state(): return {'items':[],'plans':[]}
def read_state():
    file=DATA/'state.json'
    if not file.exists(): return blank_state()
    return json.loads(file.read_text())
def write_state(state):
    DATA.mkdir(parents=True,exist_ok=True)
    tmp=DATA/'state.tmp'
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2))
    os.replace(tmp,DATA/'state.json')
def import_items(rows):
    if not isinstance(rows,list) or len(rows)>20000: raise ValueError('한 번에 20,000개 이하의 항목을 선택하세요.')
    valid=[clean_item(r) for r in rows if isinstance(r,dict)]
    with LOCK:
        state=read_state(); added=0; events_added=0
        for row in valid:
            item=next((i for i in state['items'] if i['url']==row['url']),None)
            if not item:
                item={'id':uuid.uuid4().hex[:16],'url':row['url'],'shortcode':content_shortcode(row['url']),
                      'title':row['title'],'caption':row['caption'],'collection':row['collection'],'created_at':now(),'events':[],
                      'analysis':{'text':analyze_text(row['caption']),'video':{'status':'missing'},'audio':{'status':'not_analyzed'}},'evidence':[]}
                state['items'].append(item); added+=1
            if item.get('archived'): item['archived']=False
            if not any(e['source']==row['source'] and e['happened_at']==row['happened_at'] for e in item['events']):
                item['events'].append({'source':row['source'],'happened_at':row['happened_at'],'imported_at':now()}); events_added+=1
        write_state(state)
    return {'added':added,'events_added':events_added,'items':state['items']}

def get_item(state,item_id):
    item=next((i for i in state['items'] if i['id']==item_id),None)
    if not item: raise ValueError('항목을 찾을 수 없습니다.')
    return item

def story_reference_plan(state, reference_id, story, prefer_agenda=False):
    """Snapshot only timing and basic typography; never borrow another project's media/writing."""
    ref=get_item(state,reference_id)
    if ref.get('project') or ref.get('archived') or not ref.get('url'): raise ValueError('보관함의 원본 레퍼런스를 선택하세요.')
    video=ref.get('analysis',{}).get('video',{})
    if video.get('status')!='complete': raise ValueError('먼저 레퍼런스 영상을 첨부하고 분석하세요.')
    duration=editing.number(video.get('duration'),120)
    if duration<1/30: raise ValueError('레퍼런스 길이를 확인하세요.')
    timeline=ref.get('timeline') or {}
    storyboard=ref.get('storyboard') or {}
    transcript=ref.get('transcript') or {}
    if prefer_agenda and transcript.get('source_sha256')==video.get('sha256') and transcript.get('segments'):
        speech=local_generation._canonical_speech(ref)
        flow=[{'id':'source-agenda','role':'context','segment_ids':list(range(len(speech)))}]
        units,_=local_generation._agenda_units(ref,speech,flow)
        source=local_generation._group_agenda(units);basis='agenda_candidates'
    elif timeline.get('rows') and timeline.get('source_sha256')==video.get('sha256'):
        source=timeline['rows']; basis='saved_timeline'
    elif storyboard.get('cuts') and storyboard.get('source_sha256')==video.get('sha256'):
        source=storyboard['cuts']; basis='cut_candidates'
    else:
        source=[{'start':0,'end':duration}]; basis='whole_video'
    if len(source)>120: raise ValueError('레퍼런스 장면은 120개 이하만 지원합니다.')
    rows=[]
    for i,r in enumerate(source):
        a,b=editing.number(r['start'],duration),editing.number(r['end'],duration)
        if b-a<1/30: raise ValueError('레퍼런스 장면은 1프레임 이상이어야 합니다.')
        rows.append({'id':str(i),'start':a,'end':b,'order':i,'text':'','observation':'','shot_plan':'',
                     'adaptation':'','footage_id':None,'source_in':None,'source_out':None,
                     'caption_style':editing.caption_style(r.get('caption_style')),**({'main_agenda':r['agenda']} if basis=='agenda_candidates' else {})})
    if sum(r['end']-r['start'] for r in rows)>120: raise ValueError('출력 길이는 120초 이하만 지원합니다.')
    paragraphs=[p.strip() for p in re.split(r'\n\s*\n',story.strip()) if p.strip()]
    if len(paragraphs)==len(rows):
        texts=paragraphs; allocation='paragraphs'
    else:
        words=story.split(); total=sum(r['end']-r['start'] for r in rows)
        cursor=0; elapsed=0; texts=[]; allocation='duration_weighted_words'
        for i,r in enumerate(rows):
            elapsed+=r['end']-r['start']
            end=len(words) if i==len(rows)-1 else round(elapsed/total*len(words))
            texts.append(' '.join(words[cursor:end])); cursor=end
    if any(len(t)>4000 for t in texts): raise ValueError('한 장면의 문장은 4,000자 이하로 입력하세요.')
    for row,text in zip(rows,texts): row['adaptation']=text
    return duration,rows,{'id':ref['id'],'title':ref.get('title',''),'url':ref.get('url'),
                          'source_sha256':video.get('sha256'),'timing_basis':basis,'allocation':allocation}

def short_caption_proposal(rows,replace_generated=False):
    if not isinstance(rows,list) or any(not isinstance(row,dict) for row in rows):raise ValueError('자막 제안의 장면 목록을 확인하세요.')
    proposed=[]
    for row in rows:
        candidate=dict(row)
        if replace_generated and candidate.get('auto_caption') is True:candidate.pop('caption_cues',None)
        proposed.append(candidate)
    result=caption_timing.plan(proposed)
    for index in result['generated_indices']:result['rows'][index]['auto_caption']=True
    return result

def create_project(payload):
    """Create a new local editing plan without pretending a reference exists."""
    if payload.get('kind','screen_demo')!='screen_demo': raise ValueError('지원하지 않는 프로젝트 종류입니다.')
    title=payload.get('title','')
    video_type=payload.get('video_type','unspecified')
    if video_type not in ('unspecified','vlog','headtalk'):raise ValueError('브이로그 또는 헤드토킹 유형을 선택하세요.')
    if not isinstance(title,str) or not title.strip() or len(title)>160: raise ValueError('프로젝트 이름을 1~160자로 입력하세요.')
    duration=editing.number(payload.get('duration',60),120)
    if duration<1/30: raise ValueError('계획 길이는 1프레임 이상, 120초 이하로 입력하세요.')
    materials=taste_materials.snapshot_selections(payload.get('material_references'))
    with LOCK:
        state=read_state()
        story=payload.get('story',''); reference_id=payload.get('reference_id')
        if not isinstance(story,str) or len(story)>8000: raise ValueError('내 이야기는 8,000자 이하로 입력하세요.')
        planned_rows=[]; reference=None
        if reference_id:
            if not story.strip(): raise ValueError('내 이야기를 먼저 입력하세요.')
            duration,planned_rows,reference=story_reference_plan(state,reference_id,story,prefer_agenda=True)
            if 'reference_sha256' in payload:
                if payload['reference_sha256']!=reference['source_sha256']:raise ValueError('선택한 레퍼런스가 바뀌었습니다. 다시 확인하세요.')
                if reference['timing_basis']=='whole_video' and payload.get('accept_whole_reference') is not True:raise ValueError('장면 분석이 없습니다. 분석 준비 후 진행하거나 전체 한 장면 시작을 명시적으로 선택하세요.')
        elif story.strip(): raise ValueError('이야기에 사용할 레퍼런스를 선택하세요.')
        ident=uuid.uuid4().hex[:16]
        while any(i['id']==ident for i in state['items']): ident=uuid.uuid4().hex[:16]
        item={'id':ident,'url':None,'shortcode':'','title':title.strip(),'caption':'','collection':'','created_at':now(),
              'events':[{'source':'manual','happened_at':None,'imported_at':now()}],
              'project':{'kind':'screen_demo','video_type':video_type,'duration':duration,'version_root_id':ident,'version_number':1},
              'analysis':{'text':analyze_text(''),'video':{'status':'missing','cuts':[],'frames':[]},'audio':{'status':'not_analyzed'}},
              'evidence':[],'footage':[],
              'timeline':{'rows':planned_rows,'source_sha256':None,'updated_at':now(),'method':'user_editing_plan_not_rendered'}}
        if planned_rows:item['timeline']['rows']=short_caption_proposal(planned_rows)['rows']
        if materials:item['project']['material_references']=materials
        if reference:
            item['project'].update(story=story,reference=reference)
            item['script']={'original':'','adaptation':story,'source_type':'user_provided','updated_at':now()}
        state['items'].append(item);write_state(state)
        return item

def run(args,timeout=60):
    return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=True)

def analyze_video(item_id,blob,filename):
    with LOCK:
        if get_item(read_state(),item_id).get('project',{}).get('kind')=='screen_demo': raise ValueError('원본 없는 프로젝트의 화면 녹화는 내 푸티지로 추가하세요.')
    if not shutil.which('ffprobe') or not shutil.which('ffmpeg'): raise ValueError('영상 분석에는 설치된 FFmpeg와 FFprobe가 필요합니다.')
    if len(blob)>MAX_VIDEO: raise ValueError('영상은 200MB 이하만 지원합니다.')
    # Analyze in a staged directory, replace only after validation and success.
    with tempfile.TemporaryDirectory(prefix='reels-',dir=DATA) as temp:
        folder=Path(temp); source=folder/'source.mp4'; source.write_bytes(blob)
        try:
            probe=json.loads(run(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','mov,matroska,webm','-show_format','-show_streams','-of','json',str(source)],30).stdout)
            video=next((s for s in probe['streams'] if s.get('codec_type')=='video'),None)
            if not video: raise ValueError('영상 트랙이 없습니다.')
            duration=float(probe.get('format',{}).get('duration',video.get('duration',0)))
            if not 0<duration<=600: raise ValueError('10분 이하의 유효한 영상만 지원합니다.')
            width,height=int(video['width']),int(video['height'])
            if width*height>4096*4096: raise ValueError('영상 해상도가 분석 한도를 넘었습니다.')
            times=[round(duration*f,2) for f in (0.02,0.2,0.4,0.6,0.8,0.96)]
            frames=[]
            for n,t in enumerate(times):
                name=f'frame-{n}.jpg'
                run(['ffmpeg','-nostdin','-v','error','-ss',str(t),'-protocol_whitelist','file,pipe','-format_whitelist','mov,matroska,webm','-i',str(source),'-frames:v','1','-vf','scale=360:-2','-threads','1',str(folder/name)],30)
                if (folder/name).exists(): frames.append({'time':t,'url':f'/media/{item_id}/{name}'})
            scene=run(['ffmpeg','-nostdin','-hide_banner','-protocol_whitelist','file,pipe','-format_whitelist','mov,matroska,webm','-i',str(source),'-an','-vf',"scale=160:-2,select='gt(scene,0.35)',showinfo",'-fps_mode','vfr','-f','null','-'],90)
            cuts=sorted(set(round(float(t),2) for t in re.findall(r'pts_time:([0-9.]+)',scene.stderr.decode(errors='ignore'))))
            audio_present=any(s.get('codec_type')=='audio' for s in probe['streams'])
            result={'status':'complete','duration':round(duration,2),'width':width,'height':height,'audio_present':audio_present,
                    'frames':frames,'cuts':cuts,'method':'ffprobe + FFmpeg scene threshold 0.35','warnings':['장면 변화 후보는 밝기 변화도 포함할 수 있습니다. 의미·자막·음성은 자동 해석하지 않았습니다.'],'sha256':hashlib.sha256(blob).hexdigest(),'analyzed_at':now()}
            with LOCK:
                destination=DATA/'media'/item_id
                destination.parent.mkdir(parents=True,exist_ok=True)
                if destination.exists():
                    backup=DATA/'replaced'/f'{item_id}-{uuid.uuid4().hex[:8]}'
                    backup.parent.mkdir(exist_ok=True); shutil.copytree(destination,backup)
                    for child in destination.iterdir():
                        if child.is_file(): child.unlink()
                shutil.copytree(folder,destination,dirs_exist_ok=True)
                state=read_state(); item=get_item(state,item_id)
                item['analysis']['video']=result
                item['analysis'].pop('audio_cues', None)
                item['analysis']['audio']={'status':'not_transcribed' if audio_present else 'no_track'}
                item['video_url']=f'/media/{item_id}/source.mp4'
                write_state(state)
            return item
        except subprocess.TimeoutExpired: raise ValueError('영상 분석 시간이 초과됐습니다. 더 짧은 영상을 선택하세요.')
        except subprocess.CalledProcessError: raise ValueError('영상을 읽을 수 없습니다. MP4 또는 MOV 파일을 확인하세요.')

def analyze_item_audio(item_id):
    with LOCK:
        item=get_item(read_state(),item_id); video=item.get('analysis',{}).get('video',{})
        source=DATA/'media'/item_id/'source.mp4'
        digest=video.get('sha256')
        if video.get('status')!='complete' or not digest or not source.is_file():
            raise ValueError('먼저 레퍼런스 영상을 첨부하세요.')
        original_stat=source.stat()
    if video.get('audio_present'):
        result=audio_cues.analyze(source,video['duration'])
    else:
        result={'status':'no_track','cues':[]}
    result.update(source_sha256=digest, analyzed_at=now())
    with LOCK:
        state=read_state(); item=get_item(state,item_id)
        if item['analysis']['video'].get('sha256')!=digest or not source.is_file() or source.stat()!=original_stat:
            raise ValueError('분석 중 원본이 교체됐어요. 새 영상에서 다시 분석하세요.')
        item['analysis']['audio_cues']=result
        write_state(state)
    return result

def measured_edit_recipe(item):
    analysis=item.get('analysis',{})
    video=analysis.get('video',{})
    if video.get('status')!='complete':
        return '## 먼저 확인할 것\n- 영상이 아직 없어요. 아래 구성은 레퍼런스 분석이 아닌 빈 워크시트예요.\n\n'
    cuts=video.get('cuts',[])
    first=', '.join(f'{n:g}초' for n in cuts[:5])
    density=len(cuts)*10/video['duration'] if video['duration'] else 0
    lines=['## 화면과 소리에서 확인할 것',
           f'- 화면: {video["duration"]:g}초 / 밝기·장면 변화 후보 {len(cuts)}개 (10초당 {density:.1f}개).']
    if first:
        lines.append(f'- 첫 화면 후보: {first}. 실제 컷인지, 글자가 커지거나 밝아진 건지 재생으로 확인.')
    audio=analysis.get('audio_cues',{})
    status=audio.get('status') if audio.get('source_sha256')==video.get('sha256') else None
    if not video.get('audio_present'):
        lines.append('- 소리: 첨부본에 오디오 트랙이 없어서 확인할 수 없음. 원본 릴스가 무음이라는 뜻은 아님.')
    elif status=='measured':
        cues=[c['time'] for c in audio.get('cues',[])]
        lines.append(f'- 소리: 급격한 음량 변화 후보 {audio.get("cue_count",0)}개. 소리 종류는 직접 듣고 확인.')
        matches=[(cut,min(cues,key=lambda t:abs(t-cut))) for cut in cuts[:12]] if cues else []
        pairs=[f'화면 {cut:g}초 / 소리 {cue:g}초' for cut,cue in matches if abs(cut-cue)<=.2]
        if pairs:
            lines.append('- 같이 확인할 후보(±0.2초, 인과 아님): '+', '.join(pairs[:4])+'.')
    elif status in ('silent','empty'):
        lines.append('- 소리: 트랙은 있으나 분석에서 들을 만한 신호가 거의 없었음.')
    else:
        lines.append('- 소리: 아직 미분석. 레퍼런스 상세에서 소리 타임라인을 먼저 실행.')
    lines.extend(['', '## 내 영상에 옮길 편집 선택',
                  '- 첫 2초 안에 읽을 문장 한 줄을 두고, 화면 변화는 문장이 바뀌는 순간에만 시험해보기.',
                  '- 직접 녹음한 짧은 효과음 1~2개를 첫 문장과 마지막 전환에 놓고, 소리 없이 봐도 읽히는지 비교.',
                  '- 원본의 문장·음원 대신 내가 쓴 문장과 내 소리로 재현.', '',''])
    return '\n'.join(lines)

def make_plan(item,topic):
    title=short(topic,100).strip() or item.get('title') or '새 콘텐츠'
    refs='\n'.join(f"- {e['time']:.1f}초 · {e['text']} ({'관찰' if e['kind']=='observation' else '추론'})" for e in item.get('evidence',[])) or '- 아직 장면 관찰 메모가 없습니다. 촬영 전에 레퍼런스를 직접 확인하세요.'
    return {'id':uuid.uuid4().hex[:16],'title':title,'item_id':item['id'],'created_at':now(),
            'markdown':f"# {title} · 제작 초안\n\n규칙 기반 구성 템플릿입니다. 원본 대본 복제나 AI 영상 해석 결과가 아닙니다.\n\n레퍼런스: {item['url']}\n\n## 확인한 근거\n{refs}\n\n{measured_edit_recipe(item)}## 30초 구성\n\n| 시간 | 화면 / 촬영 목록 | 나의 문장 초안 |\n| --- | --- | --- |\n| 0–4초 | 나의 실제 고민을 보여주는 장면 | {title}, 나는 왜 시작했을까? |\n| 4–12초 | 내 사례 한 가지를 직접 촬영 | [내가 실제 겪은 상황 한 문장] |\n| 12–24초 | 직접 해본 방법을 두 장면으로 | [방법 하나] 그리고 [달라진 점] |\n| 24–30초 | 변화 전후와 마지막 질문 | 오늘은 무엇 하나를 바꿔볼까요? |\n\n## 촬영 체크\n- [ ] 실제 경험으로 문장 수정\n- [ ] 본인 촬영본과 목소리 준비\n- [ ] 타인의 이름·대화·알림 가리기\n- [ ] 음원·영상 재사용 권리 확인\n- [ ] 실제 발화에 맞춰 시간 조정\n\n기존 원고를 덮어쓰지 않은 새 초안입니다. 게시하지 않았습니다.\n"}

def local_reference_profiles(state):
    """Optional private runtime annotations, absent from distributable source."""
    try:
        with (DATA/'local-reference-profiles.json').open('rb') as stream:raw=stream.read(262145)
        if len(raw)>262144:return []
        config=json.loads(raw)
        profiles=config.get('profiles',[]) if isinstance(config,dict) else []
        if not isinstance(profiles,list):return []
        sources={item.get('id'):item.get('analysis',{}).get('video',{}).get('sha256') for item in state.get('items',[])}
        return [profile for profile in profiles[:50] if isinstance(profile,dict) and isinstance(profile.get('item_id'),str) and profile.get('source_sha256') and sources.get(profile['item_id'])==profile['source_sha256']]
    except (OSError,ValueError,TypeError):return []

NARRATIVE_JOBS={}
NARRATIVE_GUARD=threading.RLock()
def narrative_status(item_id):
    with LOCK:
        binding=local_generation.narrative_binding(sys.modules[__name__],item_id)
        ref=get_item(read_state(),binding['reference_id'])
        saved=ref.get('narrative_analysis')
        if saved and any(saved.get(k)!=v for k,v in binding.items()):saved=None
    key=(str(DATA.resolve()),binding['reference_id'])
    with NARRATIVE_GUARD:
        job=NARRATIVE_JOBS.get(key,{'status':'idle'})
        if job.get('binding') and job['binding']!=binding:job={'status':'idle'}
        return json.loads(json.dumps({'job':job,'analysis':saved,**binding}))

def start_narrative(item_id,payload):
    if not isinstance(payload,dict):raise ValueError('분석 요청 형식을 확인하세요.')
    binding=local_generation.narrative_binding(sys.modules[__name__],item_id)
    if payload.get('source_sha256')!=binding['source_sha256']:raise ValueError('원본이 바뀌었습니다. 다시 확인하세요.')
    key=(str(DATA.resolve()),binding['reference_id'])
    with NARRATIVE_GUARD:
        old=NARRATIVE_JOBS.get(key,{})
        if old.get('status') in ('queued','running'):raise ValueError('이 원본의 이야기 흐름 분석이 진행 중입니다. 완료 후 다시 확인하세요.')
        token=uuid.uuid4().hex
        NARRATIVE_JOBS[key]={'status':'queued','binding':binding,'token':token,'completed':0,'total':0}
    def run():
        def progress(value):
            with NARRATIVE_GUARD:
                job=NARRATIVE_JOBS.get(key)
                if job and job.get('token')==token:job.update({k:v for k,v in value.items() if k in ('completed','total','classified','cards')},status='running')
        try:
            progress({})
            result=local_generation.analyze_narrative(sys.modules[__name__],binding['reference_id'],payload,progress=progress)
            with LOCK:
                current=local_generation.narrative_binding(sys.modules[__name__],binding['reference_id'])
                if current!=binding or any(result.get(k)!=v for k,v in binding.items()):raise ValueError('분석 중 원본 또는 전사가 바뀌어 결과를 저장하지 않았습니다.')
                state=read_state();ref=get_item(state,binding['reference_id'])
                previous=ref.get('narrative_analysis')
                if previous and all(previous.get(k)==v for k,v in binding.items()) and previous.get('coverage',{}).get('classified',0)>result.get('coverage',{}).get('classified',0):
                    result=dict(result,retained_previous=True)
                else:
                    if previous:ref['narrative_analysis_previous']=previous
                    ref['narrative_analysis']=result;write_state(state)
            with NARRATIVE_GUARD:NARRATIVE_JOBS[key].update(status=result['status'],retained_previous=result.get('retained_previous',False),completed=result.get('coverage',{}).get('classified',0),total=result.get('coverage',{}).get('total',0))
        except Exception as exc:
            with NARRATIVE_GUARD:NARRATIVE_JOBS[key].update(status='error',error=str(exc)[:500])
    threading.Thread(target=run,daemon=True).start()
    return narrative_status(item_id)

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*args): pass # Never log imported URLs or private content.
    def trusted(self):
        host=self.headers.get('Host','')
        allowed={f'localhost:{self.server.server_port}',f'127.0.0.1:{self.server.server_port}'}
        if host not in allowed: return False
        origin=self.headers.get('Origin')
        return not origin or origin in {'http://'+h for h in allowed}
    def respond(self,status,data,mime='application/json; charset=utf-8',extra=None):
        raw=json.dumps(data,ensure_ascii=False).encode() if mime.startswith('application/json') else data
        self.send_response(status); self.send_header('Content-Type',mime); self.send_header('Content-Length',str(len(raw)))
        self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Referrer-Policy','no-referrer')
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(raw)
    def do_GET(self):
        if not self.trusted(): return self.respond(403,{'error':'허용되지 않은 접근입니다.'})
        route=urlparse(self.path).path
        if route in ('/api/state','/api/export'):
            with LOCK: state=read_state()
            if route=='/api/export': return self.respond(200,state,extra={'Content-Disposition':'attachment; filename="reels-local-backup.json"'})
            state['items']=[i for i in state['items'] if not i.get('archived')]
            state['local_reference_profiles']=local_reference_profiles(state)
            state.update({'capabilities':{'project_versions':True,'local_ai':True,'footage_flow':True,'google_photos_picker':True,'taste_materials':True,'taste_drafts':True,'reference_plan':True,'reference_flow':True,'narrative_analysis':True,'video_modes':True,'voiceover':True,'talking_head':True,'ffmpeg':bool(shutil.which('ffmpeg')),'ffprobe':bool(shutil.which('ffprobe'))},'version':VERSION,'local_only':True})
            return self.respond(200,state)
        narrative=re.fullmatch(r'/api/items/([a-f0-9]{16})/narrative-analysis',route)
        if narrative:
            try:return self.respond(200,narrative_status(narrative[1]))
            except ValueError as exc:return self.respond(400,{'error':str(exc)})
        match=re.fullmatch(r'/api/items/([a-f0-9]{16})/editor',route)
        if match:
            try: return self.respond(200,editing.editor(sys.modules[__name__],match[1]))
            except ValueError as exc: return self.respond(400,{'error':str(exc)})
        if route=='/api/taste/vaults': return self.respond(200,taste_materials.vaults())
        if route=='/api/google-photos/status': return self.respond(200,google_photos.get_manager().status())
        if route=='/api/local-ai/status': return self.respond(200,local_generation.status())
        if route=='/api/health': return self.respond(200,{'ok':True,'local_only':True,'version':VERSION})
        if route.startswith('/media/'):
            relative=unquote(route[7:]); path=(DATA/'media'/relative).resolve(); base=(DATA/'media').resolve()
            if base not in path.parents or not re.fullmatch(r'[a-f0-9]{16}/(?:source\.mp4|frame-\d\.jpg|render-[a-f0-9]{16}/final\.mp4|story-[a-f0-9]{16}/second-\d{3}\.jpg|footage-[a-f0-9]{16}/(?:source\.mp4|source\.png|thumbnail\.png)|(?:sound|voiceover)-[a-f0-9]{16}/source\.wav)',relative): return self.respond(404,{'error':'없음'})
            if path.exists():
                raw=path.read_bytes(); mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
                # Range response supports seeking in local video players.
                range_header=self.headers.get('Range',''); m=re.fullmatch(r'bytes=(\d+)-(\d*)',range_header)
                if m:
                    a=int(m[1]); b=min(int(m[2]) if m[2] else len(raw)-1,len(raw)-1)
                    if a>=len(raw) or a>b: return self.respond(416,b'',mime,{'Content-Range':f'bytes */{len(raw)}'})
                    return self.respond(206,raw[a:b+1],mime,{'Content-Range':f'bytes {a}-{b}/{len(raw)}','Accept-Ranges':'bytes'})
                return self.respond(200,raw,mime,{'Accept-Ranges':'bytes'})
        name=route.lstrip('/') or 'index.html'
        if name not in ('index.html','app.js','style.css'): return self.respond(404,{'error':'없음'})
        path=ROOT/'web'/name
        if not path.exists(): return self.respond(503,b'Local app is starting.','text/plain')
        return self.respond(200,path.read_bytes(),mimetypes.guess_type(name)[0]+'; charset=utf-8')
    def do_POST(self):
        if not self.trusted(): return self.respond(403,{'error':'허용되지 않은 접근입니다.'})
        try:
            route=urlparse(self.path).path
            size=int(self.headers.get('Content-Length','0'))
            if size<0 or size>(MAX_VIDEO if route.endswith(('/video','/footage','/voiceover-asset')) else MAX_IMPORT): raise ValueError('파일 크기가 허용 범위를 넘습니다.')
            body=self.rfile.read(size)
            if route=='/api/preview':
                return self.respond(200,preview_export(body,unquote(self.headers.get('X-Filename','export.json')),self.headers.get('X-Include-Messages')=='true',unquote(self.headers.get('X-Own-Name',''))))
            m=re.fullmatch(r'/api/items/([a-f0-9]{16})/(video|text|evidence|archive|script|transcribe|transcript|storyboard|timeline|footage|render|reference-captions|audio-cues|sound-asset|footage-proposal|footage-link|draft-story|analyze-reference|narrative-analysis|validate-flow|voiceover-asset|voiceover|talking-head)',route)
            if m and m[2]=='voiceover-asset':
                import voiceover
                return self.respond(200,voiceover.attach(sys.modules[__name__],m[1],body,unquote(self.headers.get('X-Filename','voice.wav'))))
            if m and m[2]=='sound-asset':
                return self.respond(200,sound_assets.attach(sys.modules[__name__],m[1],body,unquote(self.headers.get('X-Filename','sound.wav'))))
            if m and m[2]=='footage':
                return self.respond(200,editing.attach(sys.modules[__name__],m[1],body,unquote(self.headers.get('X-Filename','footage.mp4'))))
            if m and m[2]=='video':
                with LOCK: get_item(read_state(),m[1])
                return self.respond(200,analyze_video(m[1],body,self.headers.get('X-Filename','video.mp4')))
            if self.headers.get('Content-Type','').split(';')[0]!='application/json': raise ValueError('JSON 형식이 필요합니다.')
            payload=json.loads(body)
            if not isinstance(payload,dict): raise ValueError('요청 형식이 올바르지 않습니다.')
            if route=='/api/caption-timing': return self.respond(200,short_caption_proposal(payload.get('rows'),payload.get('replace_generated') is True))
            if route=='/api/taste/drafts': return self.respond(200,taste_materials.drafts(payload))
            if route=='/api/taste/draft': return self.respond(200,taste_materials.draft(payload))
            if route=='/api/taste/recommend': return self.respond(200,taste_materials.recommend(payload))
            if route=='/api/google-photos/connect': return self.respond(200,google_photos.get_manager().begin_auth())
            if route=='/api/google-photos/disconnect': return self.respond(200,google_photos.get_manager().disconnect())
            google_match=re.fullmatch(r'/api/items/([a-f0-9]{16})/google-photos/(session|poll|import)',route)
            if google_match:
                ident,action=google_match.groups()
                with LOCK: get_item(read_state(),ident)
                manager=google_photos.get_manager()
                if action=='session': result=manager.create_session(ident)
                elif action=='poll': result=manager.poll_session(payload.get('session_id'),ident)
                else: result=manager.import_selection(payload.get('session_id'),ident,payload.get('media_ids'),lambda blob,name:editing.attach(sys.modules[__name__],ident,blob,name))
                return self.respond(200,result)
            project_match=re.fullmatch(r'/api/projects/([a-f0-9]{16})/(rename|versions)',route)
            if project_match:
                action=project_versions.rename if project_match[2]=='rename' else project_versions.clone
                return self.respond(200 if project_match[2]=='rename' else 201,action(sys.modules[__name__],project_match[1],payload))
            if route=='/api/caption-preview': return self.respond(200,rendering.caption_preview(sys.modules[__name__],payload))
            if route=='/api/reference-plan':
                with LOCK:
                    current=read_state();reference=get_item(current,payload.get('reference_id'))
                    if payload.get('source_sha256')!=reference.get('analysis',{}).get('video',{}).get('sha256'):raise ValueError('원본이 변경되었습니다. 다시 확인하세요.')
                    story=payload.get('story','')
                    if not isinstance(story,str) or not story.strip() or len(story)>8000:raise ValueError('내 이야기를 1~8,000자로 입력하세요.')
                    duration,planned,provenance=story_reference_plan(current,reference['id'],story)
                return self.respond(200,{'rows':short_caption_proposal(planned)['rows'],'reference':provenance,'duration':duration})
            if route=='/api/projects': return self.respond(201,create_project(payload))
            if route=='/api/import': return self.respond(200,import_items(payload.get('items',[])))
            if m and m[2]=='voiceover':
                import voiceover
                with LOCK:
                    state=read_state();item=get_item(state,m[1]);item['voiceover']=voiceover.settings(item,payload.get('voiceover'));write_state(state)
                return self.respond(200,editing.editor(sys.modules[__name__],m[1]))
            if m and m[2]=='talking-head':
                import talking_head
                return self.respond(200,talking_head.propose(sys.modules[__name__],m[1],payload))
            if m and m[2]=='validate-flow': return self.respond(200,local_generation.validate_flow(sys.modules[__name__],m[1],payload))
            if m and m[2]=='draft-story':
                result=local_generation.draft_story(sys.modules[__name__],m[1],payload)
                if payload.get('use_reference_flow') is True:
                    timing=short_caption_proposal(result['rows']);result['rows']=timing['rows'];result['warnings']=result.get('warnings',[])+timing['warnings'];result['caption_timing']=timing['timing']
                return self.respond(200,result)
            if m and m[2]=='narrative-analysis': return self.respond(202,start_narrative(m[1],payload))
            if m and m[2]=='analyze-reference': return self.respond(200,local_generation.analyze_reference(sys.modules[__name__],m[1],payload))
            if m and m[2]=='footage-proposal':
                with LOCK: item=get_item(read_state(),m[1]); assets=item.get('footage',[])
                return self.respond(200,footage_flow.propose(payload.get('rows'),assets))
            if m and m[2]=='footage-link':
                with LOCK: get_item(read_state(),m[1])
                blob,name=footage_flow.fetch_media(payload.get('url'))
                return self.respond(200,editing.attach(sys.modules[__name__],m[1],blob,name))
            if m and m[2]=='audio-cues':
                return self.respond(200,analyze_item_audio(m[1]))
            if m and m[2]=='reference-captions':
                return self.respond(200,reference_captions.analyze(sys.modules[__name__],m[1],payload))
            if m and m[2]=='render':
                return self.respond(202,rendering.start(sys.modules[__name__],m[1],payload))
            if m and m[2] in ('transcribe','storyboard'):
                return self.respond(202,editing.job(sys.modules[__name__],m[1],m[2],payload))
            if m and m[2] in ('transcript','timeline'):
                return self.respond(200,editing.save(sys.modules[__name__],m[1],m[2],payload))
            if m:
                with LOCK:
                    state=read_state(); item=get_item(state,m[1])
                    if m[2]=='text':
                        item['caption']=short(payload.get('caption')); item['title']=short(payload.get('title'),160)
                        item['analysis']['text']=analyze_text(item['caption'])
                    elif m[2]=='evidence':
                        t=float(payload.get('time',0)); kind=payload.get('kind','observation'); text=short(payload.get('text'),1000).strip()
                        duration=item['analysis']['video'].get('duration')
                        if not text or kind not in ('observation','inference') or t<0 or t>600 or (duration and t>duration): raise ValueError('메모와 유효한 시간코드를 입력해 주세요.')
                        item['evidence'].append({'time':t,'text':text,'kind':kind,'created_at':now()})
                    elif m[2]=='script':
                        original=short(payload.get('original'),20000); adaptation=short(payload.get('adaptation'),20000)
                        provenance=payload.get('source_type','user_provided')
                        if provenance not in ('user_provided','caption_copy','local_transcript'): provenance='user_provided'
                        current=item.get('script')
                        if current and (current.get('original')!=original or current.get('adaptation')!=adaptation):
                            item.setdefault('script_versions',[]).append(current)
                        item['script']={'original':original,'adaptation':adaptation,'source_type':provenance,'updated_at':now()}
                    elif m[2]=='archive': item['archived']=True
                    write_state(state)
                return self.respond(200,item)
            if route=='/api/plans':
                with LOCK:
                    state=read_state(); item=get_item(state,payload.get('item_id')); plan=make_plan(item,payload.get('topic')); state['plans'].append(plan); write_state(state)
                return self.respond(200,plan)
            return self.respond(404,{'error':'지원하지 않는 요청입니다.'})
        except (ValueError,KeyError,TypeError,json.JSONDecodeError) as e: self.respond(400,{'error':str(e)})
        except Exception: self.respond(500,{'error':'처리하지 못했습니다. 파일 형식을 확인하고 다시 시도해 주세요.'})

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=43891); args=parser.parse_args()
    DATA.mkdir(parents=True,exist_ok=True)
    http=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    print(f'Reel Studio local review: http://localhost:{args.port}',flush=True)
    http.serve_forever()
if __name__=='__main__': main()
