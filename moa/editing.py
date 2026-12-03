"""Offline reference editing, versioned annotations and bounded background jobs."""
import rendering, footage_flow, portable_runtime, taste_materials
import copy, hashlib, json, math, os, re, shutil, subprocess, tempfile, threading, uuid
from pathlib import Path

JOBS = {}
GUARD = threading.RLock()
SLOTS = threading.BoundedSemaphore(2)

CAPTION_DEFAULTS={'font_family':'sans','font_size':6,'color':'#FFFFFF','background_color':'#000000','background_opacity':0.35,'position_x':50,'position_y':80,'align':'center','weight':'bold'}

def caption_style(value=None):
    if value is None: value={}
    if not isinstance(value,dict) or set(value)-set(CAPTION_DEFAULTS): raise ValueError('지원하지 않는 자막 스타일입니다.')
    result=dict(CAPTION_DEFAULTS,**value)
    for key,allowed in [('font_family',('sans','serif','mono','didot')),('align',('left','center','right')),('weight',('normal','bold'))]:
        if result[key] not in allowed: raise ValueError('자막 스타일 선택을 확인하세요.')
    for key in ('color','background_color'):
        if not isinstance(result[key],str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}',result[key]): raise ValueError('색상은 #RRGGBB 형식이어야 합니다.')
        result[key]=result[key].upper()
    for key,low,high in [('font_size',2,40 if result['font_family']=='didot' else 16),('background_opacity',0,1),('position_x',0,100),('position_y',0,100)]:
        result[key]=number(result[key],high)
        if result[key]<low: raise ValueError('자막 스타일 값이 허용 범위를 벗어났습니다.')
    return result

def caption_cues(values, span):
    """Explicit, scene-relative caption blocks; overlaps intentionally form layers."""
    if values is None: return []
    if not isinstance(values,list) or len(values)>60: raise ValueError('장면별 자막 블록은 60개 이하로 입력하세요.')
    clean=[]
    for cue in values:
        if not isinstance(cue,dict) or set(cue)-{'start','end','text','caption_style'}: raise ValueError('자막 블록 형식을 확인하세요.')
        a,b=number(cue.get('start'),span),number(cue.get('end'),span)
        if b<=a: raise ValueError('자막 끝은 시작보다 뒤여야 합니다.')
        text=cue.get('text','')
        if not isinstance(text,str) or len(text)>4000: raise ValueError('자막 블록 문장이 너무 깁니다.')
        clean.append({'start':a,'end':b,'text':text,'caption_style':caption_style(cue.get('caption_style'))})
    return clean

def number(value, maximum=600):
    if isinstance(value, bool): raise ValueError('유효한 시간코드가 필요합니다.')
    x = float(value)
    if not math.isfinite(x) or x < 0 or x > maximum: raise ValueError('시간코드가 영상 범위를 벗어났습니다.')
    return x

def duration(item):
    if item.get('project',{}).get('kind')=='screen_demo':
        d=number(item['project'].get('duration',0),120)
        if not d: raise ValueError('프로젝트의 계획 길이를 확인하세요.')
        return d
    d = number(item.get('analysis',{}).get('video',{}).get('duration',0))
    if not d: raise ValueError('먼저 원본 영상을 첨부하세요.')
    return d

def checksum(item): return item.get('analysis',{}).get('video',{}).get('sha256')
def key(s, item_id, kind): return (str(s.DATA.resolve()), item_id, kind)
def snapshot(s, item):
    result = {k:copy.deepcopy(item.get(k)) for k in ('transcript','storyboard','timeline')}
    for value in result.values():
        if value: value['stale'] = value.get('source_sha256') != checksum(item)
    footage=copy.deepcopy(item.get('footage',[]))
    for asset in footage: asset.setdefault('kind','video')
    if result.get('timeline'):
        for row in result['timeline'].get('rows',[]): row.setdefault('caption_style',dict(CAPTION_DEFAULTS))
    result['render']=copy.deepcopy(item.get('render'))
    if result['render']: result['render']['stale']=result['render'].get('timeline_sha256')!=rendering.digest(item.get('timeline')) or result['render'].get('source_sha256')!=checksum(item) or rendering.digest(result['render'].get('voiceover'))!=rendering.digest(item.get('voiceover'))
    result.update(project=copy.deepcopy(item.get('project')),reference_caption_support=True,clara_caption_style_support=True,project_versions_support=True,local_ai_support=True,reference_flow_support=True,footage_flow_support=True,portable_font_support=portable_runtime.portable_fonts(),google_photos_support=True,sound_assets_support=True,sound_assets=copy.deepcopy(item.get("sound_assets",[])),reference_captions=copy.deepcopy(item.get('reference_captions')),footage=footage,caption_defaults=dict(CAPTION_DEFAULTS),video=item.get('analysis',{}).get('video',{}),local_only=True)
    result['voiceover_assets']=copy.deepcopy(item.get('voiceover_assets',[]));result['voiceover']=copy.deepcopy(item.get('voiceover'));result['voiceover_support']=True;result['talking_head_support']=True
    result['material_references']=taste_materials.present_saved(item.get('project',{}).get('material_references',[]))
    ref_id=item.get('project',{}).get('reference',{}).get('id')
    if ref_id:
        source=next((i for i in s.read_state()['items'] if i['id']==ref_id),None)
        expected=item['project']['reference'].get('source_sha256')
        if source and expected and checksum(source)==expected:
            result['reference_source']={k:copy.deepcopy(source.get(k)) for k in ('id','title','video_url','analysis','timeline','storyboard','transcript','reference_captions')}
    if result['reference_captions']: result['reference_captions']['stale']=result['reference_captions'].get('source_sha256')!=checksum(item)
    with GUARD:
        result['jobs']={kind:copy.deepcopy(JOBS.get(key(s,item['id'],kind),{'status':'idle','progress':''})) for kind in ('transcribe','storyboard','render')}
    return result

def editor(s,item_id):
    with s.LOCK: return snapshot(s,s.get_item(s.read_state(),item_id))

def preserve(item,field,value):
    if item.get(field): item.setdefault(field+'_versions',[]).append(copy.deepcopy(item[field]))
    item[field]=value

def segments(values,d):
    if not isinstance(values,list) or len(values)>3000: raise ValueError('전사 구간은 3,000개 이하로 입력하세요.')
    out=[]
    for i,v in enumerate(values):
        a,b=number(v['start'],d),number(v['end'],d)
        if b<=a: raise ValueError('구간 끝은 시작보다 뒤여야 합니다.')
        text=str(v.get('text',''))
        if len(text)>4000: raise ValueError('구간 문장이 너무 깁니다.')
        out.append({'id':str(i),'start':a,'end':b,'text':text})
    return out

def storyboard_frames(s, local, target, seconds):
    count=math.ceil(seconds)
    s.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','mov,matroska,webm','-i',str(local),'-vf','fps=1:start_time=0,scale=360:-2','-frames:v',str(count),'-threads','1',str(target/'second-%03d.jpg')],180)
    # fps rounds output duration; extract any short final interval explicitly.
    files=[]
    for i in range(count):
        frame=target/f'second-{i+1:03d}.jpg'
        if not frame.is_file():
            s.run(['ffmpeg','-nostdin','-v','error','-ss',str(i),'-protocol_whitelist','file,pipe','-format_whitelist','mov,matroska,webm','-i',str(local),'-frames:v','1','-vf','scale=360:-2','-threads','1',str(frame)],30)
        if not frame.is_file(): raise ValueError('초 단위 프레임을 추출하지 못했습니다. 원본 영상을 확인하세요.')
        files.append(frame)
    return files

def interval_text(speech,start,end):
    return ' '.join(r['text'].strip() for r in speech if r['start']<end and r['end']>start and r['text'].strip())

def aligned_speech(transcript):
    speech=transcript.get('segments',[])
    if not transcript.get('provenance',{}).get('edited_by_user'):
        words=[{'start':w['start'],'end':w['end'],'text':w['word']} for seg in (transcript.get('raw') or {}).get('segments',[]) for w in seg.get('words',[])]
        if words: speech=words
    return speech

def clipped_segments(raw, limit):
    rows=segments(raw,limit+0.1)
    for row in rows: row['end']=min(row['end'],limit)
    return [row for row in rows if row['end']>row['start']]

def save(s,item_id,kind,payload):
    with s.LOCK:
        state=s.read_state(); item=s.get_item(state,item_id); d=duration(item)
        if kind=='timeline' and item.get('project'):
            if 'video_type' in payload:
                if payload['video_type'] not in ('unspecified','vlog','headtalk'):raise ValueError('영상 유형을 확인하세요.')
                item['project']['video_type']=payload['video_type']
            if 'project_duration' in payload:
                d=number(payload['project_duration'],120)
                if d<1/30:raise ValueError('영상 길이를 확인하세요.')
                item['project']['duration']=d
        if kind=='timeline' and 'voiceover' in payload:
            import voiceover
            item['voiceover']=voiceover.settings(item,payload['voiceover'])
        if kind=='timeline' and payload.get('expected_owned_source'):
            expected=payload['expected_owned_source']
            if not isinstance(expected,dict):raise ValueError('영상 출처를 확인하세요.')
            asset=next((a for a in item.get('footage',[]) if a['id']==expected.get('footage_id')),None)
            if not asset or asset.get('sha256')!=expected.get('sha256'):raise ValueError('촬영 영상이 바뀌었습니다. 다시 분석하세요.')
            local=(s.DATA/asset['url'].lstrip('/')).resolve()
            if not local.is_relative_to((s.DATA/'media'/item_id).resolve()) or hashlib.sha256(local.read_bytes()).hexdigest()!=expected.get('sha256'):raise ValueError('촬영 영상 파일이 바뀌었습니다. 다시 분석하세요.')
        if kind=='transcript':
            if item.get('project',{}).get('kind')=='screen_demo': raise ValueError('원본 없는 프로젝트의 대본은 장면별 문장으로 저장하세요.')
            old=item.get('transcript') or {}
            if old.get('source_sha256') and old['source_sha256']!=checksum(item): raise ValueError('원본 영상이 변경되었습니다. 새 전사를 생성하세요. 이전 전사는 보존됩니다.')
            rows=segments(payload.get('segments'),d)
            value={'segments':rows,'text':'\n'.join(r['text'] for r in rows),'source_sha256':checksum(item),'updated_at':s.now(),'provenance':dict(old.get('provenance',{'source':'user_provided'}),edited_by_user=True)}
            value['raw']=old.get('raw')
            preserve(item,'transcript',value)
        else:
            if payload.get('source_sha256') and payload['source_sha256']!=checksum(item): raise ValueError('원본 영상이 변경되었습니다. 타임라인을 새로 확인하세요.')
            rows=payload.get('rows')
            if not isinstance(rows,list) or len(rows)>1200: raise ValueError('타임라인 구간은 1,200개 이하로 입력하세요.')
            clean=[]; seen=set(); owned={f['id']:f for f in item.get('footage',[])}
            for i,r in enumerate(rows):
                a,b=number(r['start'],d),number(r['end'],d)
                ident=str(r.get('id',i))
                if b<=a or len(ident)>80 or ident in seen: raise ValueError('구간 범위 또는 중복 ID를 확인하세요.')
                seen.add(ident)
                row={'id':ident,'start':a,'end':b,'order':i,'caption_style':caption_style(r.get('caption_style')),**rendering.options(r)}
                sound_id=r.get('sound_asset_id')
                if sound_id:
                    if not isinstance(sound_id,str) or sound_id not in {a['id'] for a in item.get('sound_assets',[])}:raise ValueError('이 작업실에 추가한 효과음만 선택하세요.')
                    row['sound_asset_id']=sound_id
                if 'caption_cues' in r: row['caption_cues']=caption_cues(r['caption_cues'],b-a)
                if r.get('auto_caption') is True:row['auto_caption']=True
                if 'main_agenda' in r:
                    agenda=r['main_agenda']
                    if not isinstance(agenda,str) or len(agenda)>180:raise ValueError('주요 의제는 180자 이하 문장으로 입력하세요.')
                    row['main_agenda']=agenda
                for field in ('text','observation','adaptation','shot_plan'):
                    value=str(r.get(field,''))
                    if len(value)>4000: raise ValueError('구간 메모가 너무 깁니다.')
                    row[field]=value
                fid=r.get('footage_id') or None
                row.update(footage_id=fid,source_in=None,source_out=None)
                guide=footage_flow.guide(r.get('footage_guide'),fid)
                if guide:row['footage_guide']=guide
                if fid:
                    if fid not in owned: raise ValueError('이 항목에 첨부한 내 푸티지만 선택하세요.')
                    if owned[fid].get('kind','video')=='image':
                        clean.append(row)
                        continue
                    a2,b2=number(r.get('source_in',0),owned[fid]['duration']),number(r.get('source_out'),owned[fid]['duration'])
                    if b2<=a2: raise ValueError('푸티지 끝은 시작보다 뒤여야 합니다.')
                    row.update(source_in=a2,source_out=b2)
                clean.append(row)
            if 'original_story' in payload:
                story=payload['original_story']
                if not item.get('project') or not isinstance(story,str) or len(story)>8000:raise ValueError('원래 이야기는 8,000자 이하로 입력하세요.')
                project=item['project'];previous=project.get('story')
                if previous is not None and previous!=story:project.setdefault('story_versions',[]).append({'story':previous,'saved_at':s.now()})
                project['story']=story
            preserve(item,'timeline',{'rows':clean,'source_sha256':checksum(item),'updated_at':s.now(),'method':'user_editing_plan_not_rendered'})
        s.write_state(state); return snapshot(s,item)

def job(s,item_id,kind,payload):
    language=payload.get('language','auto')
    if language not in ('auto','ko','en'): raise ValueError('언어는 auto, ko, en 중 선택하세요.')
    with s.LOCK:
        item=copy.deepcopy(s.get_item(s.read_state(),item_id)); duration(item)
        if payload.get('source_sha256') and payload['source_sha256']!=checksum(item):raise ValueError('원본 영상이 변경되었습니다. 다시 선택하세요.')
        if item.get('project',{}).get('kind')=='screen_demo': raise ValueError('원본 없는 프로젝트에는 원본 분석을 실행할 수 없습니다. 화면 자료를 내 푸티지로 추가하세요.')
        source=(s.DATA/'media'/item_id/'source.mp4').resolve()
        if not source.is_file(): raise ValueError('원본 영상 파일이 없습니다.')
        if kind=='transcribe' and not item['analysis']['video'].get('audio_present'): raise ValueError('오디오 트랙이 없습니다.')
    k=key(s,item_id,kind)
    with GUARD:
        busy=JOBS.get(k,{}).get('status') in ('queued','running')
        if not busy:
            if not SLOTS.acquire(blocking=False): raise ValueError('다른 로컬 작업이 진행 중입니다. 잠시 후 다시 시도하세요.')
            token=uuid.uuid4().hex[:16]
            JOBS[k]={'id':token,'status':'queued','progress':'로컬 처리 대기 중','error':None}
    if busy: return editor(s,item_id)
    def work():
        try:
            with GUARD: JOBS[k].update(status='running',progress='로컬 음성 인식 중' if kind=='transcribe' else '초 단위 프레임 추출 중')
            # Snapshot bytes so replacement cannot switch a running job's input.
            with tempfile.TemporaryDirectory(prefix='editor-',dir=s.DATA) as tmp:
                local=Path(tmp)/'source.mp4'; shutil.copyfile(source,local)
                if hashlib.sha256(local.read_bytes()).hexdigest()!=checksum(item): raise ValueError('원본 영상이 변경되었습니다. 다시 실행하세요.')
                if kind=='transcribe':
                    executable=s.ROOT/'.venv-asr/bin/python'; helper=s.ROOT/'tools/local_asr.py'
                    if not executable.exists() or not helper.exists(): raise ValueError('로컬 음성 인식 모델 준비가 필요합니다.')
                    raw=None
                    cached=s.DATA/'asr-prepared'/f'{item_id}.json'
                    if cached.is_file():
                        candidate=json.loads(cached.read_text())
                        if candidate.get('provenance',{}).get('source_sha256')==checksum(item) and candidate.get('requested_language')==language and candidate.get('status')=='completed': raw=candidate
                    if raw is None:
                        proc=subprocess.run([str(executable),str(helper),'--input',str(local),'--language',language],capture_output=True,timeout=900)
                        try: raw=json.loads(proc.stdout)
                        except Exception: raise ValueError('로컬 음성 인식 결과를 읽지 못했습니다.')
                        if proc.returncode or raw.get('status')=='error': raise ValueError(str(raw.get('error','로컬 음성 인식에 실패했습니다.'))[:500])
                    rows=clipped_segments(raw.get('segments'),duration(item))
                    value={'segments':rows,'text':'\n'.join(r['text'] for r in rows),'source_sha256':checksum(item),'updated_at':s.now(),'provenance':{'source':'local_audio_asr','engine':raw.get('engine'),'model':raw.get('model'),'language':raw.get('language'),'edited_by_user':False},'raw':raw}
                    field='transcript'
                else:
                    target=Path(tmp)/'frames'; target.mkdir()
                    files=storyboard_frames(s,local,target,duration(item)); frame_dir=s.DATA/'media'/item_id/('story-'+token)
                    with s.LOCK:
                        current=s.get_item(s.read_state(),item_id)
                        if checksum(current)!=checksum(item): raise ValueError('원본 영상이 변경되었습니다. 다시 실행하세요.')
                        shutil.copytree(target,frame_dir)
                    rows=[]; trans=item.get('transcript') or {}
                    if trans.get('source_sha256')!=checksum(item): trans={}
                    # Word timings narrow speech to each second; user-edited text keeps segment alignment.
                    speech=aligned_speech(trans)
                    for i in range(math.ceil(duration(item))):
                        end=min(i+1,duration(item))
                        rows.append({'id':str(i),'start':i,'end':end,'text':interval_text(speech,i,end),'observation':'\n'.join(e['text'] for e in item.get('evidence',[]) if e.get('kind')=='observation' and i<=e['time']<end),'frame_url':f'/media/{item_id}/story-{token}/{files[i].name}' if i<len(files) else None})
                    bounds=sorted(set([0,duration(item)]+[number(c,duration(item)) for c in item['analysis']['video'].get('cuts',[])]))
                    value={'rows':rows,'cuts':[{'start':a,'end':b} for a,b in zip(bounds,bounds[1:]) if b>a],'source_sha256':checksum(item),'updated_at':s.now(),'method':'1-second frames + heuristic FFmpeg cut candidates; no semantic analysis'}; field='storyboard'
                with s.LOCK:
                    state=s.read_state(); current=s.get_item(state,item_id)
                    if checksum(current)!=checksum(item): raise ValueError('원본 영상이 변경되었습니다. 다시 실행하세요.')
                    preserve(current,field,value)
                    if kind=='transcribe':
                        script=current.get('script') or {}
                        if not script.get('original','').strip():
                            preserve(current,'script',dict(script,original=value['text'],adaptation=script.get('adaptation',''),source_type='local_transcript',source_sha256=checksum(item),updated_at=s.now()))
                        current['analysis']['audio']={'status':'transcribed','method':'local_audio_asr'}
                    s.write_state(state)
            with GUARD: JOBS[k].update(status='completed',progress='완료')
        except Exception as exc:
            message=str(exc) if isinstance(exc,ValueError) else '로컬 처리에 실패했습니다. 파일과 모델을 확인하고 다시 시도하세요.'
            with GUARD: JOBS[k].update(status='error',progress='실패',error=message)
        finally: SLOTS.release()
    threading.Thread(target=work,daemon=True).start()
    return editor(s,item_id)

def image_format(blob):
    if blob.startswith(b'\x89PNG\r\n\x1a\n'): return 'png_pipe'
    if blob.startswith(b'\xff\xd8\xff'): return 'jpeg_pipe'
    if len(blob)>=12 and blob[:4]==b'RIFF' and blob[8:12]==b'WEBP': return 'webp_pipe'
    return None

def strip_png_metadata(path):
    raw=path.read_bytes()
    if not raw.startswith(b'\x89PNG\r\n\x1a\n'): raise ValueError('PNG 정규화에 실패했습니다.')
    out=bytearray(raw[:8]);pos=8
    while pos+12<=len(raw):
        size=int.from_bytes(raw[pos:pos+4],'big');end=pos+12+size;tag=raw[pos+4:pos+8]
        if end>len(raw): raise ValueError('손상된 PNG입니다.')
        if tag in (b'IHDR',b'PLTE',b'tRNS',b'IDAT',b'IEND'):out.extend(raw[pos:end])
        pos=end
        if tag==b'IEND':break
    path.write_bytes(out)

def animated_image(blob,fmt):
    if fmt=='webp_pipe':
        pos=12
        while pos+8<=len(blob):
            tag=blob[pos:pos+4]; size=int.from_bytes(blob[pos+4:pos+8],'little')
            if tag in (b'ANIM',b'ANMF') or (tag==b'VP8X' and size and pos+8<len(blob) and blob[pos+8]&2): return True
            pos+=8+size+(size%2)
    if fmt=='png_pipe':
        pos=8
        while pos+12<=len(blob):
            size=int.from_bytes(blob[pos:pos+4],'big'); tag=blob[pos+4:pos+8]
            if tag==b'acTL': return True
            pos+=12+size
    return False

def attach(s,item_id,blob,filename):
    if not blob or len(blob)>s.MAX_VIDEO: raise ValueError('푸티지는 200MB 이하만 지원합니다.')
    with s.LOCK: s.get_item(s.read_state(),item_id)
    fmt=image_format(blob); kind='image' if fmt else 'video'
    if fmt and animated_image(blob,fmt): raise ValueError('움직이는 WebP·PNG는 지원하지 않습니다. 정지 사진이나 동영상을 선택하세요.')
    if fmt and len(blob)>25*1024*1024: raise ValueError('사진은 25MB 이하만 지원합니다.')
    with tempfile.TemporaryDirectory(prefix='footage-',dir=s.DATA) as tmp:
        source=Path(tmp)/'input'; source.write_bytes(blob)
        try:
            probe=json.loads(s.run(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-format_whitelist',fmt or 'mov,matroska,webm','-show_format','-show_streams','-of','json',str(source)],30).stdout)
            video=next(x for x in probe['streams'] if x.get('codec_type')=='video')
            width,height=int(video['width']),int(video['height'])
            if width<=0 or height<=0 or width*height>4096*4096: raise ValueError('지원하는 이미지·영상 크기를 초과했습니다.')
            if fmt:
                expected={'png_pipe':'png','jpeg_pipe':'mjpeg','webp_pipe':'webp'}[fmt]
                if video.get('codec_name')!=expected: raise ValueError('사진 형식이 일치하지 않습니다.')
                # Decode and re-encode one still frame. No original metadata or active content is served.
                decoded=Path(tmp)/'source.png'
                s.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe','-format_whitelist',fmt,'-i',str(source),'-frames:v','1','-map_metadata','-1','-threads','1',str(decoded)],30)
                strip_png_metadata(decoded)
                thumb=Path(tmp)/'thumbnail.png'
                s.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','png_pipe','-i',str(decoded),'-frames:v','1','-vf','scale=360:-2','-map_metadata','-1','-threads','1',str(thumb)],30)
                strip_png_metadata(thumb)
                if not decoded.is_file() or not thumb.is_file(): raise ValueError('사진을 디코딩하지 못했습니다.')
                normalized=json.loads(s.run(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','png_pipe','-show_streams','-of','json',str(decoded)],30).stdout)['streams'][0]
                width,height=int(normalized['width']),int(normalized['height'])
                d=None; output_name='source.png'; source=decoded
            else:
                d=number(probe.get('format',{}).get('duration',video.get('duration',0)))
                if not d: raise ValueError('10분 이하의 유효한 영상을 선택하세요.')
                output_name='source.mp4'
        except Exception: raise ValueError('파일을 읽지 못했습니다. JPEG·PNG·WebP 사진 또는 10분 이하 MP4/MOV를 확인하세요.')
        sha=hashlib.sha256(blob).hexdigest()
        with s.LOCK:
            state=s.read_state(); item=s.get_item(state,item_id)
            existing=next((f for f in item.get('footage',[]) if f.get('sha256')==sha),None)
            if existing:
                response=snapshot(s,item);response['uploaded_footage_id']=existing['id'];return response
            fid=uuid.uuid4().hex[:16]; folder=s.DATA/'media'/item_id/('footage-'+fid); folder.mkdir(parents=True)
            shutil.copyfile(source,folder/output_name)
            value={'id':fid,'name':Path(str(filename).replace('\\','/')).name[:160],'kind':kind,'duration':d,'width':width,'height':height,'sha256':sha,'url':f'/media/{item_id}/footage-{fid}/{output_name}','created_at':s.now()}
            if fmt:
                shutil.copyfile(thumb,folder/'thumbnail.png')
                value['thumbnail_url']=f'/media/{item_id}/footage-{fid}/thumbnail.png'
                value['normalization']='first decoded still frame; metadata removed'
            item.setdefault('footage',[]).append(value); s.write_state(state)
            response=snapshot(s,item);response['uploaded_footage_id']=fid;return response
