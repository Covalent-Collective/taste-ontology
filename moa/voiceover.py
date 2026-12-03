"""User-selected local voiceover files, normalized to bounded PCM WAV. No URL fetching."""
import copy,hashlib,json,math,re,shutil,tempfile,uuid
from pathlib import Path
MAX_BYTES=100*1024*1024
MAX_DURATION=120
FORMATS={'.wav':'wav','.mp3':'mp3','.m4a':'mov'}
def _ident(item_id):
    if not isinstance(item_id,str) or not re.fullmatch('[a-f0-9]{16}',item_id): raise ValueError('작업 ID를 확인하세요.')
def _duration(value):
    try:d=float(value)
    except (TypeError,ValueError):raise ValueError('보이스오버 길이를 확인할 수 없습니다.')
    if not math.isfinite(d) or not 0<d<=MAX_DURATION:raise ValueError('보이스오버는 120초 이하만 지원합니다.')
    return d
def _owned_dir(s,item_id):
    _ident(item_id)
    media=s.DATA/'media'
    if media.is_symlink():raise ValueError('보이스오버 저장 경로가 올바르지 않습니다.')
    base=media.resolve()
    folder=s.DATA/'media'/item_id
    if folder.is_symlink() or base not in folder.resolve().parents:raise ValueError('보이스오버 저장 경로가 올바르지 않습니다.')
    return folder
def asset_path(s,item_id,asset):
    _ident(item_id)
    ident=asset.get('id') if isinstance(asset,dict) else None
    if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{16}',ident):raise ValueError('보이스오버 ID를 확인하세요.')
    expected=f'/media/{item_id}/voiceover-{ident}/source.wav'
    if asset.get('url')!=expected:raise ValueError('이 작업에 첨부한 보이스오버만 사용할 수 있습니다.')
    parent=_owned_dir(s,item_id);folder=parent/('voiceover-'+ident);path=folder/'source.wav'
    if folder.is_symlink() or path.is_symlink() or parent.resolve() not in path.resolve().parents or not path.is_file():
        raise ValueError('보이스오버 파일이 없거나 경로가 올바르지 않습니다.')
    return path.resolve()
def _snapshot(s,item):
    import editing
    result=editing.snapshot(s,item)
    result['voiceover_assets']=copy.deepcopy(item.get('voiceover_assets',[]))
    result['voiceover']=copy.deepcopy(item.get('voiceover'))
    return result
def attach(s,item_id,blob,filename):
    _ident(item_id)
    if not isinstance(blob,(bytes,bytearray)) or not blob or len(blob)>MAX_BYTES:raise ValueError('보이스오버는 100MB 이하의 파일을 선택하세요.')
    name=Path(str(filename).replace('\\','/')).name[:160]
    ext=Path(name).suffix.lower();fmt=FORMATS.get(ext)
    if not fmt:raise ValueError('WAV·MP3·M4A 보이스오버을 선택하세요.')
    source_sha=hashlib.sha256(blob).hexdigest()
    with s.LOCK:
        item=s.get_item(s.read_state(),item_id);_owned_dir(s,item_id)
        old=next((a for a in item.get('voiceover_assets',[]) if a.get('source_sha256')==source_sha),None)
        if old:
            asset_path(s,item_id,old);result=_snapshot(s,item);result['uploaded_voiceover_asset_id']=old['id'];return result
        if len(item.get('voiceover_assets',[]))>=20:raise ValueError('작업당 보이스오버는 20개까지 첨부할 수 있습니다.')
    if shutil.disk_usage(s.DATA).free<160*1024*1024:raise ValueError('보이스오버을 저장할 디스크 공간이 부족합니다.')
    with tempfile.TemporaryDirectory(prefix='voiceover-upload-',dir=s.DATA) as tmp:
        source=Path(tmp)/('input'+ext);source.write_bytes(blob);output=Path(tmp)/'source.wav'
        try:
            args=['-protocol_whitelist','file,pipe','-format_whitelist',fmt]
            probe=json.loads(s.run(['ffprobe','-v','error',*args,'-show_format','-show_streams','-of','json',str(source)],90).stdout)
            audio=[x for x in probe.get('streams',[]) if x.get('codec_type')=='audio']
            if not audio or any(x.get('codec_type')=='video' and not x.get('disposition',{}).get('attached_pic') for x in probe.get('streams',[])):
                raise ValueError('영상 대신 오디오 파일을 선택하세요.')
            duration=_duration(probe.get('format',{}).get('duration',audio[0].get('duration')))
            s.run(['ffmpeg','-nostdin','-v','error',*args,'-i',str(source),'-map','0:a:0','-vn','-sn','-dn','-t','120',
                '-map_metadata','-1','-ac','2','-ar','48000','-c:a','pcm_s16le','-threads','1',str(output)],90)
            normalized=json.loads(s.run(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','wav','-show_format','-show_streams','-of','json',str(output)],90).stdout)
            stream=normalized['streams'][0];duration=_duration(normalized['format']['duration'])
            if stream.get('codec_name')!='pcm_s16le' or int(stream.get('sample_rate',0))!=48000 or int(stream.get('channels',0))!=2 or output.stat().st_size>24*1024*1024:raise ValueError('보이스오버 정규화 결과를 확인하세요.')
        except ValueError:raise
        except Exception as exc:raise ValueError('보이스오버을 읽지 못했습니다. 120초 이하 WAV·MP3·M4A 파일인지 확인하세요.') from exc
        sha=hashlib.sha256(output.read_bytes()).hexdigest()
        with s.LOCK:
            state=s.read_state();item=s.get_item(state,item_id)
            old=next((a for a in item.get('voiceover_assets',[]) if a.get('sha256')==sha or a.get('source_sha256')==source_sha),None)
            if old:
                asset_path(s,item_id,old);result=_snapshot(s,item);result['uploaded_voiceover_asset_id']=old['id'];return result
            if len(item.get('voiceover_assets',[]))>=20:raise ValueError('작업당 보이스오버는 20개까지 첨부할 수 있습니다.')
            ident=uuid.uuid4().hex[:16];folder=_owned_dir(s,item_id)/('voiceover-'+ident);folder.mkdir(parents=True,exist_ok=False)
            try:
                shutil.copyfile(output,folder/'source.wav')
                asset={'id':ident,'name':name,'duration':duration,'url':f'/media/{item_id}/voiceover-{ident}/source.wav','sha256':sha,
                    'source_sha256':source_sha,'bytes':output.stat().st_size,'sample_rate':48000,'channels':2,'codec':'pcm_s16le',
                    'provenance':'user_selected_local_file','created_at':s.now()}
                item.setdefault('voiceover_assets',[]).append(asset);s.write_state(state)
            except Exception:
                shutil.rmtree(folder,ignore_errors=True);raise
            result=_snapshot(s,item);result['uploaded_voiceover_asset_id']=ident;return result


def settings(item,value):
    """Validate user controls without accepting a filesystem path or media URL."""
    if value is None:return None
    if not isinstance(value,dict) or set(value)-{'asset_id','start','gain'}:raise ValueError('보이스오버 설정을 확인하세요.')
    ident=value.get('asset_id')
    if ident in (None,''):return None
    if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{16}',ident) or not any(a.get('id')==ident for a in item.get('voiceover_assets',[])):raise ValueError('이 작업에 첨부한 보이스오버를 선택하세요.')
    result={'asset_id':ident}
    for key,default,maximum in [('start',0,120),('gain',1,2)]:
        number=value.get(key,default)
        if isinstance(number,bool) or not isinstance(number,(int,float)) or not math.isfinite(number) or not 0<=number<=maximum:raise ValueError('보이스오버 시작 시각·음량을 확인하세요.')
        result[key]=float(number)
    return result

def resolve(s,item,total):
    config=settings(item,item.get('voiceover'))
    if not config:return None
    if config['start']>=total:raise ValueError('보이스오버 시작은 최종 영상 길이보다 짧아야 합니다.')
    asset=next(a for a in item['voiceover_assets'] if a['id']==config['asset_id'])
    path=asset_path(s,item['id'],asset)
    import rendering
    sha=rendering.file_sha256(path)
    if sha!=asset.get('sha256'):raise ValueError('보이스오버 파일이 변경되었습니다. 다시 가져오세요.')
    return {**config,'path':str(path),'sha256':sha}
