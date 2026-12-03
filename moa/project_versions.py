"""Independent local workroom versions, never edits the source workroom."""
import copy,re,shutil,tempfile,uuid,json,hashlib
from pathlib import Path
from types import SimpleNamespace
import editing,rendering,sound_assets,voiceover

def title(value):
    if not isinstance(value,str) or not value.strip() or len(value)>160:raise ValueError('작업 이름을 1~160자로 입력하세요.')
    return value.strip()

def own_project(s,state,ident):
    item=s.get_item(state,ident)
    if item.get('project',{}).get('kind')!='screen_demo':raise ValueError('내 작업실의 프로젝트만 버전으로 저장할 수 있습니다.')
    return item

def rename(s,ident,payload):
    name=title(payload.get('title'))
    with s.LOCK:
        state=s.read_state();item=own_project(s,state,ident);item['title']=name
        item['project']['updated_at']=s.now();s.write_state(state);return item

def clone(s,ident,payload):
    name=title(payload.get('title'));request_id=payload.get('request_id')
    if request_id is not None and (not isinstance(request_id,str) or not re.fullmatch(r'[a-zA-Z0-9-]{8,80}',request_id)):raise ValueError('버전 요청 식별자가 올바르지 않습니다.')
    fingerprint=hashlib.sha256(json.dumps({k:v for k,v in payload.items() if k!='request_id'},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with s.LOCK:
        state=s.read_state();source=s.get_item(state,ident)
        legacy=not source.get('project')
        if legacy and (payload.get('from_reference') is not True or not (source.get('script') or source.get('timeline',{}).get('rows'))):raise ValueError('기존 레퍼런스 작업을 명시적으로 복사해 주세요.')
        if not legacy:own_project(s,state,ident)
        if request_id:
            existing=next((i for i in state['items'] if i.get('project',{}).get('version_source_id',i.get('project',{}).get('parent_id'))==ident and i.get('project',{}).get('version_request_id')==request_id),None)
            if existing:
                if existing['project'].get('version_request_fingerprint')!=fingerprint:raise ValueError('이 요청은 이미 다른 내용으로 저장됐습니다. 새 버전 요청으로 다시 시도하세요.')
                return existing
        fresh=uuid.uuid4().hex[:16]
        while any(i['id']==fresh for i in state['items']):fresh=uuid.uuid4().hex[:16]
        item=copy.deepcopy(source);item.update(id=fresh,title=name,created_at=s.now())
        for key in list(item):
            if key.endswith('_versions') or key in ('render','archived'):item.pop(key,None)
        if legacy:
            duration=editing.duration(source)
            item['project']={'kind':'screen_demo','duration':duration,'reference':{'id':ident,'title':source.get('title',''),'url':source.get('url'),'source_sha256':editing.checksum(source),'timing_basis':'legacy_saved_work'},'legacy_work_from':ident}
            item.update(url=None,shortcode='',analysis={'text':s.analyze_text(''),'video':{'status':'missing','frames':[],'cuts':[]},'audio':{'status':'not_analyzed'}},evidence=[])
            for key in ('video_url','storyboard','transcript','reference_captions'):item.pop(key,None)
        root=fresh if legacy else source['project'].get('version_root_id',ident)
        number=max((int(i.get('project',{}).get('version_number',1)) for i in state['items'] if i.get('project',{}).get('version_root_id',i['id'])==root),default=0 if legacy else 1)+1
        item['project'].update(parent_id=None if legacy else ident,version_source_id=ident,version_root_id=root,version_number=number,updated_at=s.now())
        if request_id:item['project'].update(version_request_id=request_id,version_request_fingerprint=fingerprint)
        draft=payload.get('draft')
        if draft is not None:
            if not isinstance(draft,dict) or set(draft)-{'rows','script','story','voiceover','video_type','project_duration','expected_owned_source'}:raise ValueError('새 버전의 편집 내용을 확인하세요.')
            if 'voiceover' in draft:item['voiceover']=voiceover.settings(item,draft['voiceover'])
            if 'story' in draft:
                story=draft['story']
                if not isinstance(story,str) or len(story)>8000:raise ValueError('원래 이야기는 8,000자 이하로 입력하세요.')
                previous=item['project'].get('story')
                if previous is not None and previous!=story:item['project'].setdefault('story_versions',[]).append({'story':previous,'saved_at':s.now()})
                item['project']['story']=story
            script=draft.get('script')
            if script is not None:
                if not isinstance(script,dict):raise ValueError('대본 형식을 확인하세요.')
                for key in ('original','adaptation'):
                    if not isinstance(script.get(key,''),str) or len(script.get(key,''))>20000:raise ValueError('대본은 20,000자 이하로 입력하세요.')
                source_type=script.get('source_type','user_provided')
                if source_type not in ('user_provided','caption_copy','local_transcript'):raise ValueError('대본 출처를 확인하세요.')
                item['script']={'original':script.get('original',''),'adaptation':script.get('adaptation',''),'source_type':source_type,'updated_at':s.now()}
            rows=draft.get('rows',item.get('timeline',{}).get('rows',[]))
        else:rows=item.get('timeline',{}).get('rows',[])
        # Reuse the existing validator against an in-memory store: no old project writes.
        validation_item=copy.deepcopy(item);validation_item['id']=ident
        memory={'items':[validation_item],'plans':[]}
        def write(value):memory.clear();memory.update(value)
        shadow=SimpleNamespace(DATA=s.DATA,ROOT=s.ROOT,LOCK=s.LOCK,now=s.now,get_item=s.get_item,read_state=lambda:copy.deepcopy(memory),write_state=write)
        controls={key:copy.deepcopy(draft[key]) for key in ('video_type','project_duration','expected_owned_source','voiceover') if draft and key in draft}
        editing.save(shadow,ident,'timeline',{'rows':copy.deepcopy(rows),**controls})
        item=memory['items'][0];item['id']=fresh;item.pop('timeline_versions',None)
        files=[];total=0
        for asset in item.get('footage',[]):
            source_asset=next(f for f in source.get('footage',[]) if f['id']==asset['id'])
            path=rendering.asset_path(s,ident,source_asset);relative=Path(path.parent.name)/path.name
            files.append((path,relative));total+=path.stat().st_size
            asset['url']=f'/media/{fresh}/{relative.as_posix()}'
            if source_asset.get('thumbnail_url'):
                expected=f'/media/{ident}/{path.parent.name}/thumbnail.png'
                if source_asset['thumbnail_url']!=expected:raise ValueError('미리보기 파일 경로를 확인하세요.')
                thumb=path.parent/'thumbnail.png'
                if not thumb.is_file() or thumb.is_symlink():raise ValueError('미리보기 파일이 없습니다.')
                relative=Path(path.parent.name)/'thumbnail.png';files.append((thumb,relative));total+=thumb.stat().st_size
                asset['thumbnail_url']=f'/media/{fresh}/{relative.as_posix()}'
        for asset in item.get('sound_assets',[]):
            original=next(a for a in source.get('sound_assets',[]) if a['id']==asset['id'])
            path=sound_assets.asset_path(s,ident,original);relative=Path(path.parent.name)/path.name
            files.append((path,relative));total+=path.stat().st_size
            asset['url']=f'/media/{fresh}/{relative.as_posix()}'
        for asset in item.get('voiceover_assets',[]):
            original=next(a for a in source.get('voiceover_assets',[]) if a['id']==asset['id'])
            path=voiceover.asset_path(s,ident,original);relative=Path(path.parent.name)/path.name
            files.append((path,relative));total+=path.stat().st_size
            asset['url']=f'/media/{fresh}/{relative.as_posix()}'
        if shutil.disk_usage(s.DATA).free<total+64*1024*1024:raise ValueError('독립된 미디어 사본을 만들 디스크 공간이 부족합니다.')
        if total>rendering.MAX_UNIQUE_INPUT_BYTES:raise ValueError('버전으로 복사할 내 미디어는 합계 2GiB 이하만 지원합니다.')
        target=s.DATA/'media'/fresh
        with tempfile.TemporaryDirectory(prefix='version-',dir=s.DATA) as tmp:
            stage=Path(tmp)/'media';stage.mkdir()
            for original,relative in files:
                dest=stage/relative;dest.parent.mkdir(exist_ok=True,parents=True)
                before=rendering.file_sha256(original);shutil.copyfile(original,dest)
                if before!=rendering.file_sha256(dest):raise ValueError('복사 중 미디어가 바뀌었습니다. 다시 시도하세요.')
            target.parent.mkdir(exist_ok=True,parents=True)
            if target.exists():raise ValueError('새 작업 폴더가 이미 있습니다. 다시 시도하세요.')
            stage.rename(target)
            try:state['items'].append(item);s.write_state(state)
            except Exception:
                shutil.rmtree(target);raise
        return item
