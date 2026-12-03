"""Offline saved-timeline renderer. Only owned local assets; no reference audio."""
import copy, hashlib, json, math, re, shutil, subprocess, sys, tempfile, threading, uuid
from pathlib import Path
import portable_runtime

MAX_UNIQUE_INPUT_BYTES=2*1024*1024*1024

def file_sha256(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def snapshot_assets(scenes,folder):
    unique={}
    for scene in scenes:
        key=(scene['path'],scene['asset_sha256'])
        unique.setdefault(key,Path(scene['path']))
        if scene.get('sound_path'):unique.setdefault((scene['sound_path'],scene['sound_sha256']),Path(scene['sound_path']))
        if scene.get('voiceover'):
            voice=scene['voiceover'];unique.setdefault((voice['path'],voice['sha256']),Path(voice['path']))
    if sum(path.stat().st_size for path in unique.values())>MAX_UNIQUE_INPUT_BYTES:raise ValueError('제작에 사용하는 고유 푸티지 합계는 2GiB 이하만 지원합니다.')
    copied={}; used=0
    for key,source in unique.items():
        local=folder/f'asset-{len(copied)}{source.suffix}'
        # Bound the actual bytes too, in case a file grows after validation.
        h=hashlib.sha256()
        with source.open('rb') as reader,local.open('wb') as writer:
            for chunk in iter(lambda:reader.read(1024*1024),b''):
                used+=len(chunk)
                if used>MAX_UNIQUE_INPUT_BYTES:raise ValueError('제작에 사용하는 고유 푸티지 합계는 2GiB 이하만 지원합니다.')
                writer.write(chunk);h.update(chunk)
        if h.hexdigest()!=key[1]:raise ValueError('제작 중 푸티지가 변경되었습니다. 다시 실행하세요.')
        copied[key]=local
    return copied

OPTIONS={'caption_animation':('none','fade','rise'),'visual_motion':('none','slow_zoom'),'sound_effect':('none','soft_pop','whoosh')}
def options(row):
    result={}
    for key,values in OPTIONS.items():
        value=row.get(key,'none')
        if value not in values: raise ValueError('지원하지 않는 애니메이션·효과 옵션입니다.')
        result[key]=value
    return result

def digest(value): return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def asset_path(s,item_id,asset):
    url=asset.get('url','')
    if not re.fullmatch(r'/media/'+re.escape(item_id)+r'/footage-[a-f0-9]{16}/source\.(?:mp4|png)',url): raise ValueError('내 푸티지 경로가 올바르지 않습니다.')
    path=(s.DATA/url.lstrip('/')).resolve()
    if (s.DATA/'media'/item_id).resolve() not in path.parents or not path.is_file(): raise ValueError('내 푸티지 파일이 없습니다.')
    return path

def validate(s,item):
    import editing as e
    timeline=item.get('timeline') or {}; rows=timeline.get('rows',[])
    if timeline.get('source_sha256')!=e.checksum(item): raise ValueError('원본 영상 변경 후 타임라인을 다시 저장하세요.')
    if not rows or len(rows)>120: raise ValueError('1~120개 장면을 저장한 후 제작하세요.')
    owned={a['id']:a for a in item.get('footage',[])}; total=0; scenes=[]; hashes={}; unique_bytes=0
    for row in rows:
        limit=e.duration(item) if item.get('project',{}).get('kind')=='screen_demo' else 600
        d=e.number(row['end'],limit)-e.number(row['start'],limit)
        if d<1/30: raise ValueError('장면은 최소 1프레임(약 0.034초) 이상이어야 합니다.')
        total+=d
        asset=owned.get(row.get('footage_id'))
        if not asset: raise ValueError('모든 장면에 내 사진 또는 영상을 선택하고 저장하세요.')
        path=asset_path(s,item['id'],asset); opt=options(row)
        e.caption_cues(row.get('caption_cues'),d)
        if path not in hashes:
            unique_bytes+=path.stat().st_size
            if unique_bytes>MAX_UNIQUE_INPUT_BYTES:raise ValueError('제작에 사용하는 고유 푸티지 합계는 2GiB 이하만 지원합니다.')
            hashes[path]=file_sha256(path)
        if opt['visual_motion']=='slow_zoom' and asset.get('kind','video')!='image': raise ValueError('느린 확대는 사진에서만 지원합니다.')
        if asset.get('kind','video')!='image':
            a,b=e.number(row.get('source_in'),asset['duration']),e.number(row.get('source_out'),asset['duration'])
            if b<=a: raise ValueError('영상 IN/OUT 구간을 확인하세요.')
        else:a=b=None
        scenes.append({'row':copy.deepcopy(row),'asset':copy.deepcopy(asset),'path':str(path),'duration':d,'options':opt,'caption_style':e.caption_style(row.get('caption_style')),'source_in':a,'source_out':b,'asset_sha256':hashes[path]})
        if row.get('sound_asset_id'):
            import sound_assets
            asset=next((a for a in item.get('sound_assets',[]) if a['id']==row['sound_asset_id']),None)
            if not asset:raise ValueError('선택한 효과음이 이 작업실에 없습니다.')
            path=sound_assets.asset_path(s,item['id'],asset)
            scenes[-1].update(sound_path=str(path),sound_sha256=file_sha256(path))
    if total>120: raise ValueError('최종 영상 길이는 120초 이하로 구성하세요.')
    import voiceover
    voice=voiceover.resolve(s,item,total)
    if voice:scenes[0]['voiceover']=voice
    return scenes,total

def caption_font(style,text,size):
    from PIL import ImageFont
    if portable_runtime.portable_fonts():
        candidate=portable_runtime.bundled_font(style['font_family'],text)
        font=ImageFont.truetype(candidate,size)
        if hasattr(font,'get_variation_axes'):
            try:
                axes=font.get_variation_axes();values=[]
                for axis in axes:
                    name=axis['name'].decode() if isinstance(axis['name'],bytes) else axis['name']
                    value=700 if name.casefold()=='weight' and style['weight']=='bold' else 400 if name.casefold()=='weight' else 72 if name.casefold()=='optical size' else axis['default']
                    values.append(max(axis['minimum'],min(axis['maximum'],value)))
                font.set_variation_by_axes(values)
            except (OSError,ValueError):pass
        missing=font.getmask(chr(0x10ffff));signature=(missing.size,bytes(missing))
        unsupported=any((mask.size,bytes(mask))==signature for c in set(text) if not c.isspace() for mask in [font.getmask(c)])
        warnings=['일부 문자·이모지는 배포 글꼴에서 지원하지 않습니다. 미리보기와 MP4를 확인하세요.'] if unsupported else []
        return font,0,warnings,candidate
    fallback='/System/Library/Fonts/AppleSDGothicNeo.ttc'
    family=style['font_family']; nonascii=any(ord(c)>=128 for c in text)
    candidate=fallback;index=6 if style['weight']=='bold' else 0
    if family=='sans' and not any('\u1100'<=c<='\u11ff' or '\u3130'<=c<='\u318f' or '\uac00'<=c<='\ud7af' for c in text):
        candidate='/System/Library/Fonts/Supplemental/Arial Bold.ttf' if style['weight']=='bold' else '/System/Library/Fonts/Supplemental/Arial.ttf';index=0
    elif family=='didot':
        candidate='/System/Library/Fonts/Supplemental/AppleMyungjo.ttf' if any('\u1100'<=c<='\u11ff' or '\u3130'<=c<='\u318f' or '\uac00'<=c<='\ud7af' for c in text) else '/System/Library/Fonts/Supplemental/Didot.ttc';index=0
    elif family=='serif':
        candidate='/System/Library/Fonts/Supplemental/AppleMyungjo.ttf' if nonascii else '/System/Library/Fonts/Supplemental/Georgia.ttf';index=0
    elif family=='mono':candidate='/System/Library/Fonts/Menlo.ttc';index=0
    warnings=[]
    def supports(font):
        missing=font.getmask(chr(0x10ffff));signature=(missing.size,bytes(missing))
        return all((mask.size,bytes(mask))!=signature for c in set(text) if not c.isspace() for mask in [font.getmask(c)])
    try:
        font=ImageFont.truetype(candidate,size,index=index)
        if not supports(font):raise ValueError('missing glyph')
    except (OSError,ValueError):
        candidate=fallback;font=ImageFont.truetype(fallback,size,index=6 if style['weight']=='bold' else 0)
        warnings.append('선택한 글꼴에서 일부 문자를 표시할 수 없어 한국어 시스템 글꼴로 대체했습니다.')
        if not supports(font):warnings.append('일부 특수문자·이모지는 글꼴에서 지원하지 않을 수 있습니다. 결과를 확인하세요.')
    # Apple Myungjo has one installed face; a restrained stroke supplies bold.
    stroke=max(1,round(size*.018)) if style['weight']=='bold' and candidate!=fallback and not candidate.endswith('Arial Bold.ttf') else 0
    return font,stroke,warnings,candidate

def caption_layout(draw,text,style,animation='none'):
    """Measure the actual glyph box, preserving explicit breaks and edge padding."""
    requested=round(style['font_size']*7.2)
    # Clara's opening is a single line. Fit its unchanged text before wrapping;
    # deliberately authored line breaks remain intact.
    if style['font_family']=='didot' and style['font_size']>16 and '\n' not in text:
        low,high=14,requested
        while low<=high:
            size=(low+high)//2; font,stroke,_,_=caption_font(style,text,size)
            box=draw.textbbox((0,0),text,font=font,stroke_width=stroke)
            if box[2]-box[0]<=640: requested=size;low=size+1
            else: high=size-1
    # Leave room for the background and the rise animation's 36px travel.
    max_height=1212-(36 if animation=='rise' else 0)
    def measure(size):
        font,stroke,warnings,font_path=caption_font(style,text,size)
        lines=[]
        for paragraph in text.split('\n'):
            line=''
            for char in paragraph:
                candidate=line+char
                box=draw.textbbox((0,0),candidate,font=font,stroke_width=stroke)
                if line and box[2]-box[0]>640:
                    # Prefer word boundaries, but also support Korean and long URLs.
                    split=line.rfind(' ')
                    if split>0:
                        lines.append(line[:split]);line=line[split+1:]+char
                    else:lines.append(line);line=char
                else:line=candidate
            lines.append(line)
        wrapped='\n'.join(lines);spacing=round(size*.25)
        bbox=draw.multiline_textbbox((0,0),wrapped,font=font,spacing=spacing,align=style['align'],stroke_width=stroke)
        w,h=bbox[2]-bbox[0],bbox[3]-bbox[1]
        return dict(text=wrapped,font=font,stroke=stroke,warnings=warnings,font_path=font_path,size=size,spacing=spacing,bbox=bbox,width=w,height=h)
    def fits(layout):return layout['width']<=640 and layout['height']<=max_height
    layout=measure(requested)
    if not fits(layout):
        layout=measure(14)
        if not fits(layout):raise ValueError('자막이 화면에 담기지 않습니다. 문장을 여러 장면으로 나누거나 줄여 주세요.')
        low,high=14,requested-1
        while low<=high:
            middle=(low+high)//2; candidate=measure(middle)
            if fits(candidate):layout=candidate;low=middle+1
            else:high=middle-1
        layout['warnings'].append('긴 자막이 화면을 벗어나지 않도록 글자 크기를 자동으로 줄였습니다. 가독성을 위해 장면을 나누는 것도 좋습니다.')
    w,h=layout['width'],layout['height'];x=720*style['position_x']/100
    x=x if style['align']=='left' else x-w if style['align']=='right' else x-w/2
    layout['x']=max(36,min(x,684-w))
    layout['y']=max(34,min(1280*style['position_y']/100-h/2,1246-(36 if animation=='rise' else 0)-h))
    return layout

def caption_png(spec,output):
    from PIL import Image,ImageDraw
    style=spec['caption_style']; text=str(spec['row'].get('adaptation','')).strip()
    canvas=Image.new('RGBA',(720,1280),(0,0,0,0)); draw=ImageDraw.Draw(canvas)
    if not text: canvas.save(output,format='PNG');return {'warnings':[],'font':None}
    layout=caption_layout(draw,text,style,spec.get('options',{}).get('caption_animation',spec['row'].get('caption_animation','none')))
    x,y,w,h=layout['x'],layout['y'],layout['width'],layout['height'];bbox=layout['bbox']
    color=style['background_color'];rgb=tuple(int(color[i:i+2],16) for i in (1,3,5))
    draw.rounded_rectangle((x-12,y-10,x+w+12,y+h+10),radius=10,fill=rgb+(round(255*style['background_opacity']),))
    draw.multiline_text((x-bbox[0],y-bbox[1]),layout['text'],font=layout['font'],fill=style['color'],spacing=layout['spacing'],align=style['align'],stroke_width=layout['stroke'],stroke_fill=style['color'])
    canvas.save(output,format='PNG')
    return {'warnings':layout['warnings'],'font':Path(layout['font_path']).name,'font_size_px':layout['size'],'bounds':[x-12,y-10,x+w+12,y+h+10]}

def render_files(s,scenes,folder,progress=lambda value:None):
    warnings=[]; clips=[]; snapshots=snapshot_assets(scenes,folder)
    for n,scene in enumerate(scenes):
        progress(f'{n+1}/{len(scenes)} 장면 제작 중')
        d=scene['duration']; row=scene['row']
        image=scene['asset'].get('kind','video')=='image'
        local=snapshots[(scene['path'],scene['asset_sha256'])]
        import editing as e
        cues=e.caption_cues(row.get('caption_cues'),d)
        timed=bool(cues)
        if not timed: cues=[{'start':0,'end':d,'text':row.get('adaptation',''),'caption_style':scene['caption_style']}]
        captions=[]
        for j,cue in enumerate(cues):
            spec=folder/f'caption-{n}-{j}.json';caption=folder/f'caption-{n}-{j}.png'
            caption_scene=dict(scene,row=dict(row,adaptation=cue['text']),caption_style=cue['caption_style'])
            # Timed reference blocks use explicit appearance/disappearance, not generic fades.
            if timed: caption_scene['options']=dict(scene['options'],caption_animation='none')
            spec.write_text(json.dumps(caption_scene,ensure_ascii=False))
            caption_result=s.run([portable_runtime.renderer_python(s.ROOT),str(Path(__file__).resolve()),'caption',str(spec),str(caption)],30)
            for note in json.loads(caption_result.stdout).get('warnings',[]): warnings.append(f'{n+1}번 장면: {note}')
            captions.append(caption)
        cmd=['ffmpeg','-nostdin','-v','error','-y']
        if image:cmd+=['-loop','1']
        else:cmd+=['-ss',str(scene['source_in']),'-t',str(scene['source_out']-scene['source_in'])]
        cmd+=['-protocol_whitelist','file,pipe','-format_whitelist','png_pipe' if image else 'mov,matroska,webm','-i',str(local)]
        for caption in captions: cmd+=['-loop','1','-i',str(caption)]
        if scene.get('sound_path'):cmd+=['-protocol_whitelist','file,pipe','-format_whitelist','wav','-i',str(snapshots[(scene['sound_path'],scene['sound_sha256'])])]
        probe=json.loads(s.run(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-show_streams','-of','json',str(local)],30).stdout)
        has_audio=not image and any(st.get('codec_type')=='audio' for st in probe['streams'])
        filters=[]
        visual='scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30'
        if scene['options']['visual_motion']=='slow_zoom': visual+=f",zoompan=z='min(1.06,1+0.06*on/{max(1,round(d*30))})':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=720x1280:fps=30"
        visual+=f',tpad=stop_mode=clone:stop_duration={d},trim=duration={d},setpts=PTS-STARTPTS'
        filters.append('[0:v]'+visual+'[base]')
        anim='none' if timed else scene['options']['caption_animation']
        for j,cue in enumerate(cues):
            cf='format=rgba'
            if anim in ('fade','rise'):cf+=f',fade=t=in:st=0:d={min(.25,d/3)}:alpha=1'
            filters.append(f'[{j+1}:v]'+cf+f'[caption{j}]')
            y="'max(0,36*(1-t/0.3))'" if anim=='rise' else '0'
            previous='base' if j==0 else f'layer{j-1}'
            enable=f":enable='gte(t,{cue['start']})*lt(t,{cue['end']})'" if timed else ''
            filters.append(f'[{previous}][caption{j}]overlay=0:{y}:shortest=1{enable}[layer{j}]')
        filters.append(f'[layer{len(cues)-1}]format=yuv420p[v]')
        if has_audio:filters.append(f'[0:a]aresample=48000,apad,atrim=duration={d},asetpts=PTS-STARTPTS[a0]')
        else:filters.append(f'anullsrc=r=48000:cl=stereo,atrim=duration={d}[a0]')
        effect=scene['options']['sound_effect']
        if scene.get('sound_path'):
            audio_index=1+len(captions)
            filters.append(f'[{audio_index}:a]aresample=48000,asetpts=PTS-STARTPTS,apad,atrim=duration={d}[fx]')
            filters.append('[a0][fx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]')
        elif effect!='none':
            fx='sine=frequency=700:sample_rate=48000:duration=0.14,volume=0.15,afade=t=out:st=0.02:d=0.12' if effect=='soft_pop' else 'anoisesrc=color=pink:sample_rate=48000:duration=0.32,volume=0.06,afade=t=in:st=0:d=0.08,afade=t=out:st=0.08:d=0.24'
            filters.append(fx+'[fx]');filters.append('[a0][fx]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]')
        else:filters.append('[a0]alimiter=limit=0.95[a]')
        if not image and scene['source_out']-scene['source_in']<d-.001:warnings.append(f'{n+1}번 장면: 선택한 영상 구간 이후 마지막 화면과 무음으로 채웠습니다.')
        out=folder/f'clip-{n}.mp4';cmd+=['-filter_complex',';'.join(filters),'-map','[v]','-map','[a]','-t',str(d),'-r','30','-c:v','libx264','-preset','veryfast','-crf','22','-threads','2','-c:a','aac','-b:a','128k','-ar','48000','-ac','2','-movflags','+faststart',str(out)]
        s.run(cmd,240);clips.append(out)
    manifest=folder/'concat.txt';manifest.write_text('\n'.join("file '"+p.name+"'" for p in clips)); output=folder/'final.mp4'
    s.run(['ffmpeg','-nostdin','-v','error','-f','concat','-safe','1','-i',str(manifest),'-c','copy','-movflags','+faststart',str(output)],120)
    voice=scenes[0].get('voiceover') if scenes else None
    if voice:
        progress('보이스오버 믹싱 중')
        audio=snapshots[(voice['path'],voice['sha256'])];total=sum(scene['duration'] for scene in scenes)
        mixed=folder/'final-voiceover.mp4';delay=round(voice['start']*1000)
        filters=f'[0:a]asetpts=PTS-STARTPTS,apad,atrim=duration={total}[base];[1:a]aresample=48000,asetpts=PTS-STARTPTS,volume={voice["gain"]},adelay={delay}:all=1,apad,atrim=duration={total}[voice];[base][voice]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1,atrim=duration={total}[mix]'
        s.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(output),'-protocol_whitelist','file,pipe','-format_whitelist','wav','-i',str(audio),'-filter_complex',filters,'-map','0:v:0','-map','[mix]','-t',str(total),'-c:v','copy','-c:a','aac','-b:a','160k','-ar','48000','-ac','2','-movflags','+faststart',str(mixed)],120)
        output=mixed
    return output,warnings

def start(s,item_id,payload):
    import editing as e
    if payload.get('resolution','720p')!='720p':raise ValueError('현재 720p 세로 영상만 지원합니다.')
    with s.LOCK:
        item=copy.deepcopy(s.get_item(s.read_state(),item_id)); scenes,total=validate(s,item)
    k=e.key(s,item_id,'render'); fingerprint=digest({'timeline':item['timeline'],'voiceover':scenes[0].get('voiceover'),'assets':[{'video':x['asset_sha256'],'sound':x.get('sound_sha256')} for x in scenes]})
    with e.GUARD:
        busy=e.JOBS.get(k,{}).get('status') in ('queued','running')
        if not busy:
            if not e.SLOTS.acquire(blocking=False):raise ValueError('다른 로컬 작업이 진행 중입니다. 잠시 후 다시 시도하세요.')
            token=uuid.uuid4().hex[:16];e.JOBS[k]={'id':token,'status':'queued','progress':'영상 제작 대기 중','error':None}
    if busy:return e.editor(s,item_id)
    def work():
        try:
            def progress(value):
                with e.GUARD:e.JOBS[k].update(status='running',progress=value)
            with tempfile.TemporaryDirectory(prefix='render-',dir=s.DATA) as tmp:
                result,warnings=render_files(s,scenes,Path(tmp),progress)
                probe=json.loads(s.run(['ffprobe','-v','error','-show_format','-of','json',str(result)],30).stdout)
                actual_duration=float(probe['format']['duration'])
                if abs(actual_duration-total)>.05: warnings.append('30fps 프레임 및 오디오 경계에 맞춰 최종 길이가 일부 조정되었습니다.')
                with s.LOCK:
                    state=s.read_state();current=s.get_item(state,item_id)
                    if digest(current.get('timeline'))!=digest(item['timeline']) or digest(current.get('voiceover'))!=digest(item.get('voiceover')) or e.checksum(current)!=e.checksum(item):raise ValueError('제작 중 타임라인 또는 원본이 변경되었습니다. 저장 후 다시 제작하세요.')
                    target=s.DATA/'media'/item_id/('render-'+token);target.mkdir(parents=True);shutil.copyfile(result,target/'final.mp4')
                    e.preserve(current,'render',{'url':f'/media/{item_id}/render-{token}/final.mp4','duration':actual_duration,'planned_duration':total,'source_sha256':e.checksum(item),'width':720,'height':1280,'warnings':warnings,'timeline_sha256':digest(item['timeline']),'snapshot_sha256':fingerprint,'created_at':s.now(),'method':'local_ffmpeg_saved_timeline','audio':'own footage audio plus optional user-selected voiceover and effects; no reference audio','voiceover':copy.deepcopy(item.get('voiceover'))})
                    s.write_state(state)
            with e.GUARD:e.JOBS[k].update(status='completed',progress='완성')
        except Exception as exc:
            error=str(exc) if isinstance(exc,ValueError) else '로컬 영상 제작에 실패했습니다. 영상과 자막 길이를 확인하고 다시 시도하세요.'
            with e.GUARD:e.JOBS[k].update(status='error',progress='실패',error=error)
        finally:e.SLOTS.release()
    threading.Thread(target=work,daemon=True).start();return e.editor(s,item_id)


def caption_preview(s,payload):
    """Read-only preview; the same PNG rasterizer supplies the MP4 overlay."""
    import editing
    text=payload.get('text','')
    if not isinstance(text,str) or len(text)>4000: raise ValueError('자막은 4,000자 이하로 입력하세요.')
    style=editing.caption_style(payload.get('caption_style'))
    if style['font_family']!='didot' and not portable_runtime.portable_fonts(): raise ValueError('Clara 자막 미리보기만 지원합니다.')
    animation=payload.get('caption_animation','none')
    if animation not in OPTIONS['caption_animation']:raise ValueError('자막 전환 옵션을 확인하세요.')
    spec={'row':{'adaptation':text},'caption_style':style,'options':{'caption_animation':animation}}
    result=subprocess.run([portable_runtime.renderer_python(s.ROOT),str(Path(__file__).resolve()),'caption-preview'],input=json.dumps(spec),capture_output=True,text=True,timeout=15)
    if result.returncode: raise ValueError('자막 미리보기를 만들지 못했습니다. 로컬 렌더 환경을 확인하세요.')
    return json.loads(result.stdout)

if __name__=='__main__':
    if len(sys.argv)==2 and sys.argv[1]=='caption-preview':
        import io,base64
        output=io.BytesIO(); details=caption_png(json.load(sys.stdin),output)
        print(json.dumps({'image':'data:image/png;base64,'+base64.b64encode(output.getvalue()).decode(),'layout':details}))
    if len(sys.argv)==4 and sys.argv[1]=='caption':print(json.dumps(caption_png(json.loads(Path(sys.argv[2]).read_text()),sys.argv[3]),ensure_ascii=False))
