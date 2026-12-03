"""Explicit, reversible draft footage assignment and bounded direct-file import.

No semantic/video analysis is implied. Folder selection remains in the browser;
only explicitly uploaded assets are considered. This module does not save state.
"""
import copy
import http.client
import ipaddress
import math
import re
import socket
import ssl
import time
import threading
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

MAX_BYTES = 200 * 1024 * 1024
EXTENSIONS = {'.mp4', '.mov', '.webm', '.jpg', '.jpeg', '.png', '.webp'}
FETCH_SLOTS = threading.BoundedSemaphore(2)


def _number(value):
    if isinstance(value, bool): raise ValueError('유효한 영상 길이가 필요합니다.')
    try: result = float(value)
    except (TypeError, ValueError): raise ValueError('유효한 영상 길이가 필요합니다.')
    if not math.isfinite(result) or result < 0: raise ValueError('유효한 영상 길이가 필요합니다.')
    return result


def guide(value, footage_id):
    """Persist guide decisions only while their associated media is selected."""
    if value is None: return None
    if not isinstance(value, dict): raise ValueError('영상 대체 안내 형식을 확인하세요.')
    if set(value) - {'status', 'reason', 'assigned_footage_id'}: raise ValueError('지원하지 않는 영상 안내입니다.')
    status = value.get('status')
    if status not in ('needs_replacement', 'dismissed', 'confirmed'): raise ValueError('영상 안내 상태를 확인하세요.')
    assigned = value.get('assigned_footage_id')
    if not isinstance(assigned, str) or not assigned or len(assigned) > 80: raise ValueError('안내의 푸티지를 확인하세요.')
    if assigned != footage_id: return None  # A manual media replacement retires the old guide.
    reason = value.get('reason', '')
    if not isinstance(reason, str) or len(reason) > 500: raise ValueError('영상 안내 설명은 500자 이하입니다.')
    return {'status': status, 'reason': reason, 'assigned_footage_id': assigned}


def dismiss(row):
    """Return a copy with only the replacement guide dismissed, never remove a shot."""
    result = copy.deepcopy(row)
    current = guide(result.get('footage_guide'), result.get('footage_id'))
    if current:
        current['status'] = 'dismissed'
        result['footage_guide'] = current
    return result


def _tokens(text):
    return set(re.findall(r'[^\W_]{2,}', str(text).casefold(), re.UNICODE))


def propose(rows, footage):
    """Fill only empty scenes with usable uploaded media, returning a reviewable draft."""
    if not isinstance(rows, list) or len(rows) > 120: raise ValueError('1~120개 장면으로 초안을 만드세요.')
    if not isinstance(footage, list) or len(footage) > 1000: raise ValueError('푸티지 목록을 확인하세요.')
    assets = []
    seen = set()
    for f in footage:
        if not isinstance(f, dict) or not isinstance(f.get('id'), str) or f['id'] in seen: raise ValueError('푸티지 ID를 확인하세요.')
        seen.add(f['id'])
        if f.get('kind', 'video') not in ('image', 'video'): continue
        duration = None if f.get('kind') == 'image' else _number(f.get('duration'))
        assets.append((f, duration, _tokens(PurePosixPath(str(f.get('name', ''))).stem)))
    output = copy.deepcopy(rows)
    assigned, unchanged, missing = [], [], []
    usage = {f['id']: 0 for f, _, _ in assets}
    for r in output:
        if not isinstance(r, dict): raise ValueError('장면 형식을 확인하세요.')
        if r.get('footage_id'):
            unchanged.append(r.get('id'))
            if r['footage_id'] in usage: usage[r['footage_id']] += 1
            continue
        length = _number(r.get('end')) - _number(r.get('start'))
        if length < 1 / 30: raise ValueError('장면은 1프레임 이상이어야 합니다.')
        words = _tokens(' '.join(str(r.get(k, '')) for k in ('shot_plan', 'adaptation', 'observation')))
        eligible = [(f, duration, sorted(words & tokens)) for f, duration, tokens in assets if duration is None or duration + 1e-6 >= length]
        if not eligible:
            missing.append({'scene_id': r.get('id'), 'reason': '장면 길이를 채울 내 영상이나 사진이 없습니다.'})
            continue
        f, duration, matches = min(eligible, key=lambda a: (-len(a[2]), usage[a[0]['id']], a[0]['id']))
        usage[f['id']] += 1
        r.update(footage_id=f['id'], source_in=None if duration is None else 0, source_out=None if duration is None else length)
        reason = ('파일명 단서: ' + ', '.join(matches[:8]) if matches else '업로드한 자료를 사용 횟수 순으로 임시 배치했습니다.') + ' 실제 화면 내용은 확인하지 않았습니다.'
        r['footage_guide'] = {'status': 'needs_replacement', 'reason': reason, 'assigned_footage_id': f['id']}
        assigned.append({'scene_id': r.get('id'), 'footage_id': f['id'], 'basis': 'filename_tokens' if matches else 'least_used', 'matches': matches})
    return {'rows': output, 'assigned': assigned, 'unchanged': unchanged, 'missing': missing,
            'method': 'filename_tokens_then_least_used_not_visual_analysis',
            'message': '내 자료로 만든 임시 배치입니다. 실제 화면을 확인한 후 적용하세요. 안내를 넘겨도 영상과 장면은 유지됩니다.'}


def parse_media_url(url):
    if not isinstance(url, str) or len(url) > 4096 or any(ord(c) < 32 for c in url): raise ValueError('직접 미디어 링크를 확인하세요.')
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError: raise ValueError('직접 미디어 링크를 확인하세요.')
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None or parsed.password is not None or port not in (None, 443):
        raise ValueError('인증 정보 없는 HTTPS 직접 파일 링크만 지원합니다.')
    name = PurePosixPath(unquote(parsed.path)).name
    if PurePosixPath(name).suffix.lower() not in EXTENSIONS or '\\' in name or len(name) > 200 or any(ord(c) < 32 for c in name):
        raise ValueError('MP4·MOV·WebM·JPG·PNG·WebP 직접 파일 링크만 지원합니다. 공유 폴더는 내려받은 뒤 폴더 선택으로 가져오세요.')
    if '%' in parsed.hostname or parsed.hostname.endswith('.local') or parsed.hostname == 'localhost': raise ValueError('공개 인터넷 파일 링크만 지원합니다.')
    return parsed, name


def _public_addresses(host):
    try: addresses = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)))
    except OSError: raise ValueError('파일 링크의 서버를 찾지 못했습니다.')
    if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
        raise ValueError('내부 네트워크 주소는 가져올 수 없습니다.')
    return addresses


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address, timeout):
        super().__init__(host, port=443, timeout=timeout, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            self.deadline_socket = self.sock
        except Exception:
            raw.close()
            raise


def fetch_media(url, maximum=MAX_BYTES):
    """Fetch one user-supplied public HTTPS media file. No redirect/auth/folder crawl."""
    parsed, name = parse_media_url(url)
    address = _public_addresses(parsed.hostname)[0]
    if not FETCH_SLOTS.acquire(blocking=False): raise ValueError('다른 파일을 가져오는 중입니다. 잠시 후 다시 시도하세요.')
    connection = _PinnedHTTPS(parsed.hostname, address, 15)
    deadline = time.monotonic() + 90
    def expire():
        active = getattr(connection, 'deadline_socket', None) or connection.sock
        if active:
            try: active.shutdown(socket.SHUT_RDWR)
            except OSError: pass
    watchdog = threading.Timer(90, expire)
    watchdog.daemon = True
    watchdog.start()
    try:
        target = parsed.path or '/'
        if parsed.query: target += '?' + parsed.query
        connection.request('GET', target, headers={'Accept-Encoding': 'identity', 'User-Agent': 'MoaLocalMediaImport/1.0'})
        response = connection.getresponse()
        if response.status != 200: raise ValueError('파일에 직접 연결되지 않았습니다. 로그인·리디렉션·공유 폴더 링크는 지원하지 않습니다.')
        content_type = response.getheader('Content-Type', '').split(';')[0].strip().lower()
        if content_type in ('text/html', 'application/json', 'application/xhtml+xml'): raise ValueError('영상·이미지 파일이 아닌 페이지가 반환되었습니다.')
        encoding = response.getheader('Content-Encoding', 'identity').lower()
        if encoding != 'identity': raise ValueError('압축 응답은 지원하지 않습니다.')
        length = response.getheader('Content-Length')
        if length is not None:
            try: total = int(length)
            except ValueError: raise ValueError('파일 크기를 확인하지 못했습니다.')
            if total <= 0 or total > maximum: raise ValueError('가져올 파일은 200MB 이하만 지원합니다.')
        chunks, count = [], 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise ValueError('파일 가져오기 제한 시간을 초과했습니다.')
            if connection.sock: connection.sock.settimeout(min(15, remaining))
            block = getattr(response, 'read1', response.read)(min(64 * 1024, maximum - count + 1))
            if not block: break
            count += len(block)
            if count > maximum: raise ValueError('가져올 파일은 200MB 이하만 지원합니다.')
            chunks.append(block)
        if time.monotonic() >= deadline: raise ValueError('파일 가져오기 제한 시간을 초과했습니다.')
        if not count: raise ValueError('빈 파일입니다.')
        return b''.join(chunks), name
    except (OSError, http.client.HTTPException):
        raise ValueError('파일을 가져오지 못했습니다. 직접 파일 링크를 확인하세요.')
    finally:
        watchdog.cancel()
        connection.close()
        FETCH_SLOTS.release()
