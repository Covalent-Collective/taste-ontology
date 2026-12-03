"""Read-only, bounded Obsidian material suggestions. Notes are data, never commands."""
import hashlib,json,os,re,sys,unicodedata,time
from pathlib import Path,PurePosixPath
from urllib.parse import urlencode,urlsplit,quote
MAX_NOTE_BYTES=65536
MAX_NOTES=300
MAX_SCAN_BYTES=8*1024*1024
MAX_SELECTIONS=6
EXCERPT_CHARS=500
FOLDERS={'03-Insights':{'insight'},'04-Reels':{'reel','carousel'},'01-Ontology':{'concept'},'05-Taste':{'taste-profile'}}

def normal(value):return unicodedata.normalize('NFC',str(value)).casefold()
def registry_path():
    if sys.platform=='darwin':return Path.home()/'Library/Application Support/obsidian/obsidian.json'
    if os.name=='nt':return Path(os.environ.get('APPDATA',str(Path.home()/'AppData/Roaming')))/'obsidian/obsidian.json'
    return Path(os.environ.get('XDG_CONFIG_HOME',str(Path.home()/'.config')))/'obsidian/obsidian.json'
def _vaults():
    values=[];explicit=os.environ.get('MOA_TASTE_VAULT')
    if explicit:values.append((explicit,'configuration'))
    try:
        with registry_path().open('rb') as stream:raw=stream.read(131073)
        if len(raw)<=131072:
            data=json.loads(raw)
            entries=data.get('vaults',{}) if isinstance(data,dict) else {}
            for entry in list(entries.values())[:50] if isinstance(entries,dict) else []:
                if isinstance(entry,dict) and isinstance(entry.get('path'),str):values.append((entry['path'],'obsidian'))
    except (OSError,ValueError,TypeError):pass
    result={}
    for value,source in values[:50]:
        try:
            root=Path(value).expanduser().resolve();ident=hashlib.sha256(os.fsencode(str(root))).hexdigest()[:24]
            if ident not in result:result[ident]={'id':ident,'name':root.name or 'Obsidian vault','source':source,'available':root.is_dir(),'root':root}
        except (OSError,ValueError):continue
    return result

def vaults():
    rows=[{k:v for k,v in row.items() if k!='root'} for row in _vaults().values()]
    return {'vaults':rows,'read_only':True,'message':'Obsidian에 등록된 볼트를 직접 선택해 읽기 전용으로 연결하세요.' if rows else '등록된 Obsidian 볼트가 없습니다. Obsidian에서 볼트를 열거나 MOA_TASTE_VAULT를 설정하세요.'}
def _vault(ident):
    if not isinstance(ident,str):raise ValueError('볼트 식별자를 확인하세요.')
    found=_vaults().get(ident)
    if not found or not found['available']:raise ValueError('등록된 볼트를 찾을 수 없습니다. 연결할 볼트를 다시 선택하세요.')
    return found

def _relative(value):
    if not isinstance(value,str) or len(value)>700 or '\\' in value or '\x00' in value:raise ValueError('노트 경로를 확인하세요.')
    path=PurePosixPath(value)
    if path.as_posix()!=value or path.is_absolute() or len(path.parts)<2 or any(p in ('.','..') or p.startswith(('.','_')) for p in path.parts):raise ValueError('허용된 자료 노트만 읽을 수 있습니다.')
    if path.parts[0] not in FOLDERS or path.suffix.lower()!='.md':raise ValueError('자료 폴더의 Markdown 노트만 읽을 수 있습니다.')
    blocked={'templates','prompts','system','system-guidance','98-templates','99-prompts','bin'}
    if any(normal(p) in blocked for p in path.parts) or normal(path.stem) in {'agent','agents','readme','instructions','system','prompt','guide','pipeline'}:raise ValueError('시스템 지침·템플릿은 소재로 사용하지 않습니다.')
    return path

def _read(vault,relative):
    rel=_relative(relative);root=vault['root'];path=root.joinpath(*rel.parts)
    try:
        cursor=root
        for part in rel.parts:
            cursor=cursor/part
            if cursor.is_symlink():raise ValueError('심볼릭 링크 노트는 읽지 않습니다.')
        resolved=path.resolve(strict=True)
        if root not in resolved.parents or not resolved.is_file():raise ValueError('볼트 밖의 파일은 읽지 않습니다.')
        fd=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
        with os.fdopen(fd,'rb') as stream:
            before=os.fstat(stream.fileno());raw=stream.read(MAX_NOTE_BYTES+1)
            if not path.exists() or path.is_symlink() or path.resolve()!=resolved or path.stat().st_ino!=before.st_ino:raise ValueError('읽는 동안 노트가 바뀌었습니다. 다시 검색하세요.')
        if len(raw)>MAX_NOTE_BYTES:raise ValueError('이 노트는 읽기 한도 64KiB를 넘습니다.')
        text=raw.decode('utf-8-sig')
    except (OSError,UnicodeError) as exc:raise ValueError('노트를 읽지 못했습니다.') from exc
    return path,raw,text

def plain(value):
    value=re.sub(r'!\[([^\]]*)\]\([^)]*\)','',str(value))
    value=re.sub(r'\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]',lambda m:m[2] or m[1],value)
    value=re.sub(r'\[([^\]]+)\]\([^)]*\)',r'\1',value)
    value=re.sub(r'<[^>]*>','',value)
    return re.sub(r'\s+',' ',value).strip(' #*`\t\r\n')
def _value(value):return value.strip().strip('"\'').strip()
def parse(text):
    meta={};body=text
    if text.startswith('---\n') or text.startswith('---\r\n'):
        match=re.match(r'^---\r?\n(.*?)\r?\n---(?:\r?\n|$)',text,re.S)
        if match:
            current=None
            for line in match[1].splitlines():
                found=re.match(r'^([\w-]+):\s*(.*)$',line)
                if found:current=found[1];meta[current]=_value(found[2])[:2000]
                elif current and re.match(r'^\s+-\s+',line):meta[current]+=' '+_value(re.sub(r'^\s+-\s+','',line))
            body=text[match.end():]
    body=re.sub(r'```.*?```|~~~.*?~~~','',body,flags=re.S)
    heading=re.search(r'^#\s+(.+)$',body,re.M)
    return meta,body,plain(meta.get('title') or (heading[1] if heading else ''))[:180]
def tokens(value):return {v for v in re.findall(r'[\w가-힣]{2,}',normal(value)) if v not in {'the','and','with','this','that','insight','concept','reel','carousel','taste','profile'}}
def _links(body):return {normal(m.split('|')[0].split('#')[0].split('/')[-1]) for m in re.findall(r'\[\[([^\]]+)\]\]',body)}
def _url(value):
    try:
        parsed=urlsplit(value)
        return value[:2000] if parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password else None
    except ValueError:return None

def _note(vault,path):
    absolute,raw,text=_read(vault,path);meta,body,title=parse(text);kind=normal(meta.get('type',''))
    if not kind and PurePosixPath(path).parts[0]=='04-Reels':kind='reel'
    if kind not in FOLDERS[PurePosixPath(path).parts[0]]:raise ValueError('소재로 분류된 노트가 아닙니다.')
    title=title or PurePosixPath(path).stem
    excerpt_section=None;excerpt_body=body
    headings=list(re.finditer(r'(?m)^#{1,6}\s+(.+)$',body))
    for index,heading in enumerate(headings):
        label=plain(heading[1])
        if any(term in label for term in ('왜 이게 인사이트인가','핵심','요약')):
            candidate=body[heading.end():headings[index+1].start() if index+1<len(headings) else len(body)]
            if plain(candidate):excerpt_section=label[:120];excerpt_body=candidate;break
    clean='\n'.join(line for line in excerpt_body.splitlines() if not line.lstrip().startswith('#'))
    excerpt=plain(clean)[:EXCERPT_CHARS]
    record={'vault_id':vault['id'],'vault_name':vault['name'],'path':path,'sha256':hashlib.sha256(raw).hexdigest(),'title':title,'type':kind,'person':plain(meta.get('person') or meta.get('author') or meta.get('owner') or '기록 없음')[:160],'status':plain(meta.get('status') or '기록 없음')[:120],'tags':plain(meta.get('tags',''))[:300],'axes':plain(meta.get('axes',''))[:300],'source_url':_url(meta.get('source_url','')),'timecode':plain(meta.get('timecode',''))[:100],'excerpt':excerpt,'excerpt_section':excerpt_section,'source_kind':'existing_draft' if kind in ('reel','carousel') else 'recorded_material','obsidian_url':'obsidian://open?'+urlencode({'path':str(absolute),'paneType':'tab'},quote_via=quote)}
    return record,meta,body,len(raw)

def _scan(vault):
    notes=[];profiles=[];scanned=0;total=0;entries=0;limited=False;read_errors=0;limit_reason=None
    deadline=time.monotonic()+2
    pending=[(vault['root']/folder,0) for folder in reversed(FOLDERS)]
    while pending and not limited:
        directory,depth=pending.pop()
        if directory.is_symlink() or not directory.is_dir():continue
        try:
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    entries+=1
                    if entries>2000 or time.monotonic()>deadline:
                        limited=True;limit_reason='entries' if entries>2000 else 'time';break
                    if entry.name.startswith(('.', '_')) or entry.is_symlink():continue
                    if entry.is_dir(follow_symlinks=False):
                        if normal(entry.name) in {'prompts','templates','system','98-templates','99-prompts','bin'}:continue
                        if depth>=5:limited=True;limit_reason='depth';continue
                        pending.append((Path(entry.path),depth+1));continue
                    if not entry.name.lower().endswith('.md'):continue
                    scanned+=1
                    if scanned>MAX_NOTES:limited=True;limit_reason='notes';break
                    path=Path(entry.path).relative_to(vault['root']).as_posix()
                    try:record,meta,body,size=_note(vault,path)
                    except ValueError as exc:
                        if isinstance(exc.__cause__,OSError):read_errors+=1
                        continue
                    if total+size>MAX_SCAN_BYTES:limited=True;limit_reason='bytes';break
                    total+=size
                    if record['type']=='taste-profile':profiles.append((record,meta,body))
                    else:notes.append((record,meta,body))
        except OSError:read_errors+=1;continue
    return notes,profiles,limited,{'read_errors':read_errors,'limit_reason':limit_reason}

def recommend(payload):
    if not isinstance(payload,dict):raise ValueError('추천 요청을 확인하세요.')
    vault=_vault(payload.get('vault_id'));query=payload.get('query','');limit=payload.get('limit',5)
    if not isinstance(query,str) or len(query)>1000 or isinstance(limit,bool) or not isinstance(limit,int) or not 1<=limit<=8:raise ValueError('검색어는 1,000자 이하, 추천 수는 1~8개입니다.')
    notes,profiles,limited,diagnostics=_scan(vault);wanted=tokens(query);profile_tokens=set();profile_info=[]
    for record,meta,body in profiles[:2]:
        # Only explicitly named positive/axis sections. Repellents are never positive weights.
        sections=re.split(r'(?m)^##\s+',body)
        positive=' '.join(section for section in sections[1:] if re.match(r'(?:계속 끌리는 것.*Attractors|확정된 축)',section))
        profile_tokens|=tokens(meta.get('axes','')+' '+positive)
        profile_info.append({'title':record['title'],'path':record['path'],'owner':plain(meta.get('owner','기록 없음'))[:160],'basis':'명시된 축·Attractors만 관련어 연결에 사용; 현재 회원의 취향으로 단정하지 않음'})
    inbound={normal(PurePosixPath(r['path']).stem):0 for r,_,_ in notes}
    for _,_,body in notes:
        for link in _links(body):
            if link in inbound:inbound[link]+=1
    ranked=[]
    for record,meta,body in notes:
        score={'insight':3,'reel':1,'carousel':1,'concept':2}[record['type']];reasons=[]
        for label,value,weight in [('제목',record['title'],4),('태그·축',meta.get('tags','')+' '+meta.get('axes',''),3),('개념·인물',meta.get('concept','')+' '+meta.get('myth','')+' '+(meta.get('person') or meta.get('author') or ''),2),('본문',body,1)]:
            hits=sorted(term for term in wanted if term in normal(value))[:5]
            if hits:score+=weight*len(hits);reasons.append(label+' 일치: '+', '.join(hits))
        linked=sorted(link for link in _links(body) if any(term in link for term in wanted))[:3]
        if linked:score+=2*len(linked);reasons.append('연결 노트 일치: '+', '.join(linked))
        profile_hits=sorted(profile_tokens & tokens(meta.get('axes','')+' '+meta.get('tags','')))[:3]
        if profile_hits:score+=1;reasons.append('볼트 프로필의 명시 축·Attractors 관련어: '+', '.join(profile_hits))
        backlinks=inbound.get(normal(PurePosixPath(record['path']).stem),0)
        if backlinks:score+=min(backlinks,3)*.25;reasons.append(f'허용된 자료 노트 {backlinks}개에서 연결됨')
        if any(word in record['status'] for word in ('미검증','미정','미기록','unverified')):score-=1
        if not reasons:reasons=['소재 폴더의 기록 후보 · 검색 관련성이 확인된 것은 아닙니다.']
        record.update(reasons=reasons,backlink_count=backlinks,profile_owner=profile_info[0]['owner'] if profile_info else None)
        ranked.append((score,normal(record['title']),record))
    ranked.sort(key=lambda x:(-x[0],x[1]))
    return {'vault':{'id':vault['id'],'name':vault['name']},'candidates':[r for _,_,r in ranked[:limit]],'profiles':profile_info,'read_only':True,'scan_limited':limited,'scan_diagnostics':diagnostics,'indexed_notes':len(notes),'notice':'볼트 기록은 참고 소재입니다. 작성자·인물의 말이나 경험을 내 경험으로 옮기지 말고, 읽은 뒤 내 경험을 직접 써 주세요. 추천은 키워드·연결 기반이며 사실 검증이나 AI 분석이 아닙니다.'}

def snapshot_selections(values):
    if values is None:return []
    if not isinstance(values,list) or len(values)>MAX_SELECTIONS:raise ValueError('참고 소재는 최대 6개입니다.')
    out=[];seen=set()
    for value in values:
        if not isinstance(value,dict) or not {'vault_id','path','sha256'}<=set(value) or set(value)-{'vault_id','path','sha256','section_id'}:raise ValueError('선택한 소재의 출처 식별자를 확인하세요.')
        vault=_vault(value['vault_id']);record,_,_,_=_note(vault,value['path'])
        if record['type']=='taste-profile':raise ValueError('취향 프로필은 편집 기준이며 소재로 복사하지 않습니다.')
        if value['sha256']!=record['sha256']:raise ValueError('선택한 노트가 변경되었습니다. 다시 검색하고 선택해 주세요.')
        key=(record['vault_id'],record['path'])
        if key in seen:continue
        seen.add(key);record.pop('obsidian_url',None)
        if 'section_id' in value:
            section=next((s for s in draft(value)['sections'] if s['id']==value['section_id'] and s['importable']),None)
            if not section:raise ValueError('선택한 원고 절을 다시 확인하세요.')
            record.update(section_id=section['id'],excerpt_section=section['label'],excerpt=plain(section['text'])[:EXCERPT_CHARS])
        out.append(record)
    return out

def present_saved(values):
    out=[]
    for value in (values or [])[:MAX_SELECTIONS]:
        row=dict(value);row['available']=False
        try:
            vault=_vault(row.get('vault_id'));record,_,_,_=_note(vault,row.get('path'))
            row['obsidian_url']=record['obsidian_url'];row['available']=True;row['source_changed']=record['sha256']!=row.get('sha256')
        except (ValueError,TypeError):pass
        out.append(row)
    return out


def drafts(payload):
    if not isinstance(payload,dict):raise ValueError('원고 목록 요청을 확인하세요.')
    vault=_vault(payload.get('vault_id'));notes,_,limited,diagnostics=_scan(vault)
    rows=[record for record,_,_ in notes if record['path'].startswith(('03-Insights/','04-Reels/'))]
    rows.sort(key=lambda r:normal(r['path']))
    return {'drafts':rows,'scan_limited':limited,'scan_diagnostics':diagnostics}

def draft(payload):
    if not isinstance(payload,dict):raise ValueError('원고 요청을 확인하세요.')
    vault=_vault(payload.get('vault_id'));path=payload.get('path')
    folder=_relative(path).parts[0]
    if folder not in ('03-Insights','04-Reels'):raise ValueError('03-Insights 소재 또는 04-Reels 원고를 선택하세요.')
    insight=folder=='03-Insights'
    record,_,_,_=_note(vault,path)
    _,raw,text=_read(vault,path)
    if hashlib.sha256(raw).hexdigest()!=record['sha256']:raise ValueError('원고가 변경되었습니다. 다시 선택하세요.')
    if payload.get('sha256')!=record['sha256']:raise ValueError('원고가 변경되었습니다. 목록을 다시 불러오세요.')
    body=re.sub(r'^---\r?\n.*?\r?\n---(?:\r?\n|$)','',text,count=1,flags=re.S)
    masked=re.sub(r'(?m)^```[^\n]*\n.*?^```\s*$',lambda m:''.join('\n' if c=='\n' else ' ' for c in m[0]),body,flags=re.S)
    headings=list(re.finditer(r'(?m)^(#{1,6})\s+(.+)$',masked));sections=[]
    for index,heading in enumerate(headings):
        label=plain(heading[2])
        terms=('왜 이게 인사이트인가','핵심','요약') if insight else ('자막 스크립트','컷별 원고','가편집')
        if not any(term in label for term in terms) or len(heading[1])>2:continue
        end=next((h.start() for h in headings[index+1:] if len(h[1])<=len(heading[1])),len(body))
        source=body[heading.end():end].strip()
        blocks=re.findall(r'(?m)^```[^\n]*\n(.*?)^```\s*$',source,re.S)
        content=source if insight else ('\n\n'.join(block.strip() for block in blocks).strip() if blocks else source)
        if not content:continue
        sections.append({'id':str(index),'label':label,'text':content,'structured':bool(blocks),'importable':(insight or bool(blocks)) and len(content)<=8000,'method':'선택한 인사이트 절의 기존 문장을 그대로 불러옵니다. 참고 자료이며 내 경험이나 검증된 사실로 바꾸지 않습니다.' if insight else '코드 블록 안 원고를 순서대로 연결. 시간·장면 지시·문구는 그대로 유지.' if blocks else '구분된 원고 블록이 없어 원문만 보여 줍니다. 필요한 부분을 직접 골라 이야기 칸에 붙여넣으세요.'})
    if not sections:sections=[{'id':'raw','label':'원문 확인','text':body[:16000],'truncated':len(body)>16000,'structured':False,'importable':False,'method':'원고 절을 식별하지 못했습니다. 원문 앞부분 최대 16,000자를 표시합니다. 필요한 부분을 직접 선택하세요.'}]
    return {'source':record,'sections':sections}
