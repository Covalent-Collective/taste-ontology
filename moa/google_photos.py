"""Local-member Google Photos Picker integration; credentials/tokens never enter project data.

Desktop OAuth + PKCE, an ephemeral loopback callback and in-memory access tokens.
Only Picker-selected media may be imported. No Library API or account-wide search.
"""
import base64
import hashlib
import http.client
import json
import math
import os
import re
import secrets
import socket
import stat
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from footage_flow import _PinnedHTTPS, _public_addresses

SCOPE = 'https://www.googleapis.com/auth/photospicker.mediaitems.readonly'
API = 'https://photospicker.googleapis.com/v1'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
MAX_ITEMS = 50
MAX_FILE = 200 * 1024 * 1024
MAX_BATCH = 1024 * 1024 * 1024
SETUP_MESSAGE = 'Google Photos Picker 설정이 필요합니다. 각 회원의 Google 계정으로 연결하거나, 지금은 파일·폴더 선택으로 가져오세요.'
_NETWORK_SLOTS = threading.BoundedSemaphore(2)


def _valid_url(url, media=False):
    if not isinstance(url, str) or len(url) > 16384 or any(ord(c) < 32 for c in url): raise ValueError('Google 응답 URL 형식을 확인하세요.')
    try: p = urlsplit(url); port = p.port
    except ValueError: raise ValueError('Google 응답 URL 형식을 확인하세요.')
    host_ok = bool(re.fullmatch(r'lh[0-9]+\.googleusercontent\.com', p.hostname or '')) if media else p.hostname in ('oauth2.googleapis.com', 'photospicker.googleapis.com')
    if p.scheme != 'https' or port not in (None,443) or p.username is not None or p.password is not None or p.fragment or not host_ok:
        raise ValueError('허용된 Google Photos 서버 주소가 아닙니다.')
    return p


def _request(method, url, data=None, token=None, media=False, maximum=1024*1024):
    """Pinned public-IP TLS; no proxy, redirect or bearer token forwarding."""
    p = _valid_url(url, media)
    if not _NETWORK_SLOTS.acquire(False): raise ValueError('다른 Google Photos 요청이 진행 중입니다. 잠시 후 다시 시도하세요.')
    conn = None
    watchdog = None
    try:
        address = _public_addresses(p.hostname)[0]
        conn = _PinnedHTTPS(p.hostname, address, 15)
        deadline = time.monotonic() + 90
        def expire():
            active = getattr(conn, 'deadline_socket', None) or conn.sock
            if active:
                try: active.shutdown(socket.SHUT_RDWR)
                except OSError: pass
        watchdog = threading.Timer(90, expire); watchdog.daemon = True; watchdog.start()
        headers = {'Accept-Encoding':'identity', 'Accept':'*/*' if media else 'application/json'}
        if token: headers['Authorization'] = 'Bearer ' + token
        if data is not None: headers['Content-Type'] = 'application/x-www-form-urlencoded' if p.hostname == 'oauth2.googleapis.com' else 'application/json'
        conn.request(method, p.path + ('?' + p.query if p.query else ''), body=data, headers=headers)
        response = conn.getresponse()
        if response.status == 401: raise ValueError('Google 연결이 만료되었습니다. 다시 연결하세요.')
        if response.status == 403: raise ValueError('Google Photos 권한 또는 API 설정을 확인하세요.')
        if response.status == 429: raise ValueError('Google Photos 요청 한도에 도달했습니다. 잠시 후 다시 시도하세요.')
        if response.status not in (200, 201, 204): raise ValueError('Google Photos 요청에 실패했습니다. 다시 선택하거나 파일로 가져오세요.')
        if response.getheader('Content-Encoding', 'identity').lower() != 'identity': raise ValueError('지원하지 않는 압축 응답입니다.')
        declared = response.getheader('Content-Length')
        if declared is not None:
            try: size = int(declared)
            except ValueError: raise ValueError('응답 크기를 확인하지 못했습니다.')
            if size < 0 or size > maximum: raise ValueError('선택한 파일이 가져오기 크기 제한을 초과했습니다.')
        content_type = response.getheader('Content-Type','').split(';')[0].lower()
        if media and content_type in ('text/html','application/json','application/xhtml+xml'): raise ValueError('미디어 파일 대신 페이지가 반환되었습니다.')
        chunks, count = [], 0
        while True:
            if time.monotonic() >= deadline: raise ValueError('Google Photos 요청 시간이 초과되었습니다.')
            block = getattr(response, 'read1', response.read)(min(65536, maximum-count+1))
            if not block: break
            count += len(block)
            if count > maximum: raise ValueError('선택한 파일이 가져오기 크기 제한을 초과했습니다.')
            chunks.append(block)
        if time.monotonic() >= deadline: raise ValueError('Google Photos 요청 시간이 초과되었습니다.')
        raw = b''.join(chunks)
        if media:
            if not raw: raise ValueError('선택한 미디어 파일이 비어 있습니다.')
            return raw
        try: result = json.loads(raw) if raw else {}
        except (ValueError, UnicodeError): raise ValueError('Google Photos 응답을 읽지 못했습니다.')
        if not isinstance(result,dict): raise ValueError('Google Photos 응답 형식을 확인하세요.')
        return result
    except (OSError, http.client.HTTPException):
        raise ValueError('Google Photos에 연결하지 못했습니다. 연결을 다시 확인하세요.')
    finally:
        if watchdog: watchdog.cancel()
        if conn: conn.close()
        _NETWORK_SLOTS.release()


def _seconds(value, default):
    try:
        n = float(str(value).removesuffix('s'))
        if math.isfinite(n) and n >= 0: return n
    except (ValueError,TypeError): pass
    return default


def _config():
    filename = os.environ.get('MOA_GOOGLE_PHOTOS_CLIENT_FILE')
    if not filename: return None
    path = Path(filename).expanduser().resolve()
    if Path(__file__).resolve().parent in path.parents: raise ValueError('Google OAuth 설정은 프로젝트 폴더 밖에 보관하세요.')
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 16384: raise ValueError('OAuth 설정 파일을 확인하세요.')
        if os.name == 'posix' and info.st_mode & 0o077: raise ValueError('OAuth 설정 파일 권한을 600으로 제한하세요.')
        value = json.loads(path.read_text()).get('installed')
    except (OSError,ValueError,AttributeError): raise ValueError('Desktop OAuth 설정 파일과 권한을 확인하세요.')
    if not isinstance(value,dict) or not re.fullmatch(r'[A-Za-z0-9_.-]+\.apps\.googleusercontent\.com', value.get('client_id','')):
        raise ValueError('Google Desktop 앱 OAuth client ID가 필요합니다.')
    return {'client_id':value['client_id'], 'client_secret':value.get('client_secret','')}


class PickerManager:
    def __init__(self, config_loader=_config, transport=_request, clock=time.monotonic):
        self.config_loader, self.transport, self.clock = config_loader, transport, clock
        self.lock = threading.RLock()
        self.token = None; self.token_until = 0; self.pending = None; self.sessions = {}; self.listener = None; self.auth_error = None; self.generation = 0

    def status(self):
        try: configured = bool(self.config_loader()); error = None
        except ValueError as e: configured = False; error = str(e)
        with self.lock:
            return {'configured':configured, 'connected':bool(self.token and self.clock() < self.token_until),
                    'auth_pending':bool(self.pending and self.clock() < self.pending['expires']),
                    'setup_message':error or (SETUP_MESSAGE if not configured else '선택한 사진·영상만 이 컴퓨터로 복사합니다. 영상은 Google 변환본입니다.'),
                    'error':self.auth_error, 'local_account_only':True}

    def disconnect(self):
        with self.lock:
            self.token = None; self.token_until = 0; self.pending = None; self.sessions.clear(); self.auth_error = None; self.generation += 1
            listener, self.listener = self.listener, None
        if listener:
            def stop(): listener.shutdown(); listener.server_close()
            threading.Thread(target=stop,daemon=True).start()
        return self.status()

    def begin_auth(self):
        # Keep disconnect, listener allocation, and publication one atomic operation.
        with self.lock:
            return self._begin_auth()

    def _begin_auth(self):
        config = self.config_loader()
        if not config: raise ValueError(SETUP_MESSAGE)
        self.disconnect()
        manager = self
        class Callback(BaseHTTPRequestHandler):
            def setup(self):
                self.request.settimeout(10)
                super().setup()
            def handle(self):
                try: super().handle()
                except (ConnectionError, TimeoutError): pass  # Closed/idle local callbacks are routine.
            def log_message(self, *args): pass  # OAuth codes/state must never reach access logs.
            def do_GET(self):
                expected_host = '127.0.0.1:' + str(self.server.server_port)
                if self.headers.get('Host') != expected_host or self.client_address[0] != '127.0.0.1' or urlsplit(self.path).path != '/oauth/callback':
                    self.send_error(400); return
                params = parse_qs(urlsplit(self.path).query)
                try:
                    if any(len(v)!=1 for v in params.values()): raise ValueError('중복 OAuth 응답입니다.')
                    manager.complete_auth(params.get('state',[''])[0], params.get('code',[''])[0], bool(params.get('error')))
                    body = 'Google Photos 연결을 마쳤습니다. 모아 작업방으로 돌아가세요.'.encode()
                    status = 200
                except ValueError:
                    body = 'Google Photos 연결을 완료하지 못했습니다. 모아에서 다시 연결하세요.'.encode(); status = 400
                self.send_response(status); self.send_header('Content-Type','text/plain; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
        listener = ThreadingHTTPServer(('127.0.0.1',0), Callback)
        state, verifier, attempt = secrets.token_urlsafe(32), secrets.token_urlsafe(48), secrets.token_urlsafe(18)
        redirect = f'http://127.0.0.1:{listener.server_port}/oauth/callback'
        with self.lock:
            self.listener = listener
            self.pending = {'state':state,'verifier':verifier,'attempt':attempt,'redirect':redirect,'config':config,'expires':self.clock()+600,'generation':self.generation,'listener':listener}
        threading.Thread(target=listener.serve_forever,daemon=True).start()
        def expire():
            with self.lock:
                if self.pending and self.pending['attempt']==attempt: self.disconnect()
        timer = threading.Timer(600,expire); timer.daemon = True; timer.start()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        query = {'client_id':config['client_id'],'redirect_uri':redirect,'response_type':'code','scope':SCOPE,
                 'state':state,'code_challenge':challenge,'code_challenge_method':'S256','access_type':'online','prompt':'select_account consent'}
        return {'authorization_url':'https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(query),'attempt_id':attempt}

    def complete_auth(self, state, code, denied=False):
        with self.lock:
            pending = self.pending
            if not pending or not isinstance(state,str) or not state.isascii() or len(state)>200 or self.clock() >= pending['expires'] or not secrets.compare_digest(state, pending['state']): raise ValueError('OAuth 요청이 만료되었거나 일치하지 않습니다.')
            self.pending = None  # Consume once before making any token request.
        try:
            if denied or not isinstance(code,str) or not code or len(code)>4096: raise ValueError('Google 연결이 취소되었습니다.')
            fields = {'client_id':pending['config']['client_id'],'code':code,'code_verifier':pending['verifier'],
                      'redirect_uri':pending['redirect'],'grant_type':'authorization_code'}
            if pending['config'].get('client_secret'): fields['client_secret'] = pending['config']['client_secret']
            result = self.transport('POST',TOKEN_URL,data=urlencode(fields).encode())
            token = result.get('access_token')
            if not isinstance(token,str) or not token or len(token)>8192 or not token.isascii() or any(ord(c)<32 for c in token) or result.get('token_type','').lower()!='bearer': raise ValueError('Google 인증 응답을 확인하세요.')
            if SCOPE not in str(result.get('scope','')).split(): raise ValueError('Google Photos 선택 권한이 승인되지 않았습니다.')
            expiry = min(3600,_seconds(result.get('expires_in'),0))
            if expiry <= 30: raise ValueError('Google 연결 시간이 만료되었습니다.')
            with self.lock:
                if self.generation != pending['generation']: raise ValueError('이전 Google 연결 요청이 취소되었습니다.')
                self.token = token; self.token_until = self.clock()+expiry-15; self.auth_error = None
        except ValueError as e:
            with self.lock:
                if self.generation == pending['generation']: self.auth_error = str(e)
            raise
        finally:
            with self.lock:
                listener = pending.get('listener')
                if self.listener is listener: self.listener = None
            if listener:
                def stop(): listener.shutdown(); listener.server_close()
                threading.Thread(target=stop,daemon=True).start()

    def _access(self):
        if not self.token or self.clock() >= self.token_until: raise ValueError('Google Photos에 먼저 연결하세요.')
        return self.token

    def _session(self, ident, project_id):
        value = self.sessions.get(ident)
        if not value or value['project_id'] != project_id: raise ValueError('이 작업방의 Google 선택 세션이 아닙니다.')
        if self.clock() >= value['expires']: self.sessions.pop(ident,None); raise ValueError('선택 세션이 만료되었습니다. 다시 선택하세요.')
        self._access()
        return value

    def _update(self, session, response):
        config = response.get('pollingConfig') or {}
        now = self.clock()
        interval = max(1,_seconds(config.get('pollInterval'),session.get('poll_interval',5)))
        session['poll_interval'] = interval
        session['next_poll'] = now + interval
        session['expires'] = min(session['expires'],now+_seconds(config.get('timeoutIn'),900)) if not response.get('mediaItemsSet') else session['expires']
        session['ready'] = response.get('mediaItemsSet') is True
        expiry = response.get('expireTime')
        if expiry:
            try: session['expires'] = min(session['expires'],now+max(0,datetime.fromisoformat(expiry.replace('Z','+00:00')).timestamp()-time.time()))
            except (ValueError,TypeError): pass

    def _public(self, ident, value):
        return {'session_id':ident,'picker_uri':value['picker_uri'],'ready':value['ready'],
                'poll_after':max(1,math.ceil(value['next_poll']-self.clock())),
                'media':[self._metadata(m) for m in value.get('media',{}).values()]}

    @staticmethod
    def _metadata(item):
        media = item.get('mediaFile') or {}
        return {'id':item.get('id'),'name':str(media.get('filename',''))[:200], 'type':item.get('type'),
                'transcoded_video':item.get('type')=='VIDEO','imported':bool(item.get('_imported'))}

    def create_session(self, project_id):
        if not isinstance(project_id,str) or not re.fullmatch(r'[a-f0-9]{16}',project_id): raise ValueError('작업방 ID를 확인하세요.')
        with self.lock:
            token = self._access()
            self.sessions = {key:value for key,value in self.sessions.items() if value['expires']>self.clock()}
            if len(self.sessions)>=8: raise ValueError('열린 선택 세션이 많습니다. 연결을 해제한 후 다시 시도하세요.')
            result = self.transport('POST',API+'/sessions',token=token,data=json.dumps({'pickingConfig':{'maxItemCount':str(MAX_ITEMS)}}).encode())
            google_id, uri = result.get('id'), result.get('pickerUri')
            if not isinstance(google_id,str) or not google_id or len(google_id)>512: raise ValueError('Google 선택 세션을 만들지 못했습니다.')
            p = urlsplit(uri or '')
            if p.scheme!='https' or p.hostname!='photos.google.com' or p.username is not None or p.port not in (None,443) or p.fragment: raise ValueError('Google 선택 화면 주소를 확인하세요.')
            ident = secrets.token_urlsafe(24)
            value = {'google_id':google_id,'project_id':project_id,'picker_uri':uri,'expires':self.clock()+900,'ready':False,'next_poll':self.clock(),'media':{}}
            self._update(value,result); self.sessions[ident]=value
            return self._public(ident,value)

    def poll_session(self, ident, project_id):
        with self.lock:
            value = self._session(ident,project_id)
            if not value['ready'] and self.clock() < value['next_poll']: return self._public(ident,value)
            if not value['ready']:
                result = self.transport('GET',API+'/sessions/'+quote(value['google_id'],safe=''),token=self._access())
                self._update(value,result)
            pending_video = any(not item.get('_imported') and item.get('type')=='VIDEO' and (item.get('mediaFile',{}).get('mediaFileMetadata') or {}).get('videoMetadata',{}).get('processingStatus')=='PROCESSING' for item in value['media'].values())
            if value['ready'] and (not value['media'] or pending_video) and self.clock() >= value.get('next_media_poll',0):
                media, page, seen = {}, '', set()
                for _ in range(10):
                    query = {'sessionId':value['google_id'],'pageSize':'100'}
                    if page: query['pageToken']=page
                    result = self.transport('GET',API+'/mediaItems?'+urlencode(query),token=self._access())
                    items = result.get('mediaItems',[])
                    if not isinstance(items,list): raise ValueError('선택 미디어 목록 형식을 확인하세요.')
                    for item in items:
                        if not isinstance(item,dict) or not isinstance(item.get('id'),str): raise ValueError('선택 미디어 형식을 확인하세요.')
                        media[item['id']]=item
                        if len(media)>MAX_ITEMS: raise ValueError('한 번에 50개 이하로 선택하세요.')
                    page = result.get('nextPageToken','')
                    if not page: break
                    if not isinstance(page,str) or len(page)>4096 or page in seen: raise ValueError('선택 목록 페이지를 확인하세요.')
                    seen.add(page)
                else: raise ValueError('선택 목록 페이지 수가 너무 많습니다.')
                for key, old in value['media'].items():
                    if old.get('_imported'):
                        media.setdefault(key,old)['_imported']=True
                value['media']=media
                value['next_media_poll']=self.clock()+value.get('poll_interval',5)
                value['next_poll']=value['next_media_poll']
            return self._public(ident,value)

    def import_selection(self, ident, project_id, media_ids, attach_callback):
        if not isinstance(media_ids,list) or not 1<=len(media_ids)<=MAX_ITEMS or any(not isinstance(i,str) for i in media_ids) or len(set(media_ids))!=len(media_ids): raise ValueError('가져올 미디어를 1~50개 선택하세요.')
        report = {'imported':[],'failed':[],'already_imported':[],'video_notice':'영상은 Google에서 제공하는 고화질 변환본이며 원본 파일과 다를 수 있습니다.'}
        total = 0; deadline = self.clock()+300
        with self.lock:
            value = self._session(ident,project_id)
            if not value['ready'] or any(i not in value['media'] for i in media_ids): raise ValueError('Picker에서 완료한 선택 목록의 미디어만 가져올 수 있습니다.')
            for media_id in media_ids:
                item = value['media'][media_id]
                if item.get('_imported'): report['already_imported'].append(media_id); continue
                try:
                    if self.clock() >= deadline: raise ValueError('가져오기 시간이 초과되었습니다. 남은 파일을 다시 선택하세요.')
                    self._session(ident,project_id)
                    file = item.get('mediaFile') or {}; kind = item.get('type')
                    if kind not in ('PHOTO','VIDEO'): raise ValueError('지원하지 않는 미디어 종류입니다.')
                    if kind=='VIDEO' and (file.get('mediaFileMetadata') or {}).get('videoMetadata',{}).get('processingStatus')!='READY': raise ValueError('Google에서 영상 처리 중입니다. 잠시 후 선택 완료 확인을 다시 누른 뒤 가져오세요.')
                    base = file.get('baseUrl'); _valid_url(base,media=True)
                    raw = self.transport('GET',base+('=dv' if kind=='VIDEO' else '=d'),token=self._access(),media=True,maximum=min(MAX_FILE,MAX_BATCH-total))
                    total += len(raw)
                    if total>MAX_BATCH: raise ValueError('한 번에 가져올 합계는 1GB 이하입니다.')
                    filename = str(file.get('filename') or ('google-video.mp4' if kind=='VIDEO' else 'google-photo.jpg'))
                    filename = filename.replace('\\','/').split('/')[-1]
                    filename = ''.join(c for c in filename if ord(c)>=32)[:180]
                    if kind=='VIDEO': filename = Path(filename).stem + '.mp4'
                    result = attach_callback(raw,filename)
                    item['_imported']=True
                    report['imported'].append({'id':media_id,'name':filename,'bytes':len(raw),'transcoded_video':kind=='VIDEO'})
                except ValueError as e: report['failed'].append({'id':media_id,'message':str(e)})
        return report


_MANAGER = PickerManager()
def get_manager(): return _MANAGER
