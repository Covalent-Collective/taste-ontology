"""Read-only proposals from the selected, project-owned speaking video.

Uses the already installed offline Whisper worker. Never rewrites the user's
script/timeline, downloads a model, or borrows reference audio.
"""
import copy
import json
import math
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path

import caption_timing
import editing
import rendering

_SLOT = threading.BoundedSemaphore(1)
LIMIT = 200 * 1024 * 1024
NOTICE = '내 영상의 음성을 로컬 ASR로 인식했습니다. 인식 문구와 단어 시점은 추정이므로 원음과 비교해 확인하세요.'


def _time(value, duration):
    if isinstance(value, bool): raise ValueError('음성 인식 시간 형식이 올바르지 않습니다.')
    try: value = float(value)
    except (ValueError, TypeError): raise ValueError('음성 인식 시간 형식이 올바르지 않습니다.')
    if not math.isfinite(value): raise ValueError('음성 인식 시간 형식이 올바르지 않습니다.')
    return min(duration, max(0., value))


def _same_text(a, b):
    return re.sub(r'\s+', '', a) == re.sub(r'\s+', '', b)


def build_proposal(raw, *, footage_id, source_sha256, duration, caption_style=None):
    """Pure conversion. ASR word intervals are absolute times in the owned video."""
    if not isinstance(raw, dict) or raw.get('status') != 'completed' or raw.get('source_sha256') != source_sha256:
        raise ValueError('촬영 영상과 음성 인식 결과가 일치하지 않습니다.')
    if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not math.isfinite(duration) or not 1/30 <= duration <= 120:
        raise ValueError('내 촬영 영상은 1프레임 이상 120초 이하로 가져오세요.')
    style = editing.caption_style(caption_style)
    segments = raw.get('segments')
    if not isinstance(segments, list) or len(segments) > 1200: raise ValueError('음성 인식 구간 형식을 확인하세요.')
    cues, transcript, warnings = [], [], [NOTICE]
    estimated, adjusted = False, False
    last_end = 0.
    for segment in segments:
        if not isinstance(segment, dict): raise ValueError('음성 인식 구간 형식을 확인하세요.')
        text = segment.get('text', '')
        if not isinstance(text, str) or len(text) > 4000: raise ValueError('음성 인식 문장이 너무 깁니다.')
        if not text.strip(): continue
        start, end = _time(segment.get('start'), duration), _time(segment.get('end'), duration)
        if start < last_end: start = last_end; adjusted = True
        if end <= start: raise ValueError('음성 인식 구간이 겹치거나 비어 있습니다. 원음을 확인하고 다시 실행하세요.')
        words = segment.get('words') or []
        valid_words = isinstance(words, list) and bool(words) and len(words) <= 4000 and all(isinstance(w, dict) and isinstance(w.get('word'), str) for w in words)
        word_text = ''.join(w['word'] for w in words) if valid_words else ''
        current = None
        if valid_words and _same_text(word_text, text):
            for word in words:
                value = word['word']
                if not value.strip(): continue
                raw_a, raw_b = _time(word.get('start'), duration), _time(word.get('end'), duration)
                a = max(start, last_end, raw_a)
                b = min(end, raw_b)
                if a != float(word.get('start')) or b != float(word.get('end')): adjusted = True
                if b <= a:
                    valid_words = False; break
                if current and (a-current['end'] >= .35 or caption_timing._units(current['text']+value) > 28 or re.search(r'[.!?。！？][\"\'”’)]*\s*$', current['text'])):
                    cues.append(current); current = None
                if current is None: current = {'start':a,'end':b,'text':value,'caption_style':copy.deepcopy(style)}
                else: current['end'] = b; current['text'] += value
                last_end = b
            if valid_words and current: cues.append(current)
        else: valid_words = False
        if not valid_words:
            # A malformed/partial word list never gets advertised as word-aligned.
            while cues and cues[-1]['start'] >= start: cues.pop()
            estimated = True
            proposed = caption_timing.plan([{'start':start,'end':end,'adaptation':text,'caption_style':style}])
            for cue in proposed['rows'][0]['caption_cues']:
                cues.append(dict(cue,start=start+cue['start'],end=start+cue['end']))
            warnings.extend(proposed['warnings'][1:])
            last_end = end
        else:
            last_end = max(last_end, end)
        transcript.append({'start':start,'end':end,'text':text})
    if not cues: raise ValueError('영상에서 발화를 인식하지 못했습니다. 음성이 있는 촬영 영상을 선택하세요.')
    if estimated: warnings.append('일부 구간은 유효한 단어 시점이 없어 해당 발화 구간 안에서 읽기 길이로 자막 시간을 추정했습니다.')
    if adjusted: warnings.append('겹치거나 영상 범위를 벗어난 ASR 시점 경계를 조정했습니다. 원음과 자막 시작을 확인하세요.')
    # Partition only when storage limits demand it; the video remains continuous,
    # source_in + elapsed == original video time, including all silent gaps.
    groups, group = [], []
    for cue in cues:
        if group and (len(group) >= 60 or sum(len(x['text'])+1 for x in group)+len(cue['text']) > 4000):
            groups.append(group); group = []
        group.append(cue)
    if group: groups.append(group)
    rows, start = [], 0.
    for index, group in enumerate(groups):
        end = groups[index+1][0]['start'] if index+1 < len(groups) else duration
        row_cues = [dict(cue,start=cue['start']-start,end=cue['end']-start) for cue in group]
        editing.caption_cues(row_cues,end-start)
        rows.append({'id':f'talking-{index+1}', 'start':start, 'end':end, 'footage_id':footage_id,
                     'source_in':start, 'source_out':end, 'adaptation':' '.join(c['text'].strip() for c in group),
                     'caption_style':copy.deepcopy(style), 'caption_cues':row_cues,
                     'caption_animation':'none', 'visual_motion':'none', 'sound_effect':'none'})
        start = end
    return {'rows':rows, 'transcript':{'segments':transcript,'text':'\n'.join(x['text'] for x in transcript),
            'source_sha256':source_sha256,'provenance':{'source':'own_footage_local_asr','engine':raw.get('engine'),
            'model':raw.get('model'),'language':raw.get('language'),'verified_by_human':False}},
            'warnings':list(dict.fromkeys(warnings)), 'timing':'mixed_asr_estimated' if estimated else 'asr_word_times',
            'speech_aligned':not estimated,'source':{'footage_id':footage_id,'sha256':source_sha256,'duration':duration},
            'original_draft_preserved':True}


def propose(s, item_id, payload):
    """Bounded offline work; returns a proposal only. Caller handles review/apply/undo."""
    if not isinstance(payload, dict): raise ValueError('촬영 영상 선택을 확인하세요.')
    language = payload.get('language','auto')
    if language not in ('auto','ko','en'): raise ValueError('언어는 auto, ko, en 중 선택하세요.')
    with s.LOCK:
        item = copy.deepcopy(s.get_item(s.read_state(),item_id))
        asset = next((a for a in item.get('footage',[]) if a.get('id') == payload.get('footage_id')),None)
        if not asset or asset.get('kind','video') != 'video': raise ValueError('이 작업실에 업로드한 내 촬영 영상을 선택하세요.')
        source = rendering.asset_path(s,item_id,asset)
        style = payload.get('caption_style')
        if style is None:
            previous = (item.get('timeline') or {}).get('rows') or []
            style = previous[0].get('caption_style') if previous else None
        editing.caption_style(style)
    if not _SLOT.acquire(False): raise ValueError('다른 촬영 영상의 음성을 분석 중입니다. 완료 후 다시 실행하세요.')
    try:
        if source.stat().st_size > LIMIT: raise ValueError('촬영 영상은 200MB 이하로 가져오세요.')
        executable, helper = s.ROOT/'.venv-asr/bin/python', s.ROOT/'tools/local_asr.py'
        if not executable.is_file() or not helper.is_file() or not all((s.ROOT/'models/faster-whisper-small'/n).is_file() for n in ('model.bin','config.json','tokenizer.json','vocabulary.txt')):
            raise ValueError('설치된 로컬 음성 인식 환경이 필요합니다. 이 작업은 모델을 다운로드하지 않습니다.')
        with tempfile.TemporaryDirectory(prefix='moa-own-speech-') as folder:
            local = Path(folder)/'source.mp4'
            with source.open('rb') as reader, local.open('wb') as writer:
                count = 0
                while True:
                    chunk = reader.read(1024*1024)
                    if not chunk: break
                    count += len(chunk)
                    if count > LIMIT: raise ValueError('촬영 영상은 200MB 이하로 가져오세요.')
                    writer.write(chunk)
            digest = rendering.file_sha256(local)
            if asset.get('sha256') != digest: raise ValueError('저장된 촬영 영상과 현재 파일이 다릅니다. 다시 업로드하세요.')
            if payload.get('source_sha256') and payload['source_sha256'] != digest: raise ValueError('선택한 촬영 영상이 바뀌었습니다. 다시 선택하세요.')
            probe = json.loads(s.run(['ffprobe','-v','error','-protocol_whitelist','file,pipe','-format_whitelist','mov,matroska,webm','-show_streams','-show_format','-of','json',str(local)],30).stdout)
            if not any(x.get('codec_type')=='audio' for x in probe.get('streams',[])): raise ValueError('선택한 촬영 영상에 오디오 트랙이 없습니다.')
            duration = float(probe.get('format',{}).get('duration',0))
            if not math.isfinite(duration) or not 1/30 <= duration <= 120: raise ValueError('내 촬영 영상은 1프레임 이상 120초 이하로 가져오세요.')
            env = dict(os.environ,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')
            completed = subprocess.run([str(executable),str(helper),'--input',str(local),'--language',language],capture_output=True,timeout=240,env=env)
            try: raw = json.loads(completed.stdout)
            except (ValueError,UnicodeError): raise ValueError('로컬 음성 인식 결과를 읽지 못했습니다.')
            if completed.returncode: raise ValueError('로컬 음성 인식에 실패했습니다. 설치 환경과 촬영 영상의 음성을 확인하세요.')
            result = build_proposal(raw,footage_id=asset['id'],source_sha256=digest,duration=duration,caption_style=style)
        with s.LOCK:
            current = s.get_item(s.read_state(),item_id)
            current_asset = next((a for a in current.get('footage',[]) if a.get('id')==asset['id']),None)
            if not current_asset or rendering.asset_path(s,item_id,current_asset) != source or rendering.file_sha256(source) != digest:
                raise ValueError('분석 중 촬영 영상이 바뀌었습니다. 새 영상을 다시 선택하세요.')
        return result
    except subprocess.TimeoutExpired: raise ValueError('촬영 영상 음성 분석이 4분 제한을 넘었습니다. 영상을 짧게 나눠 다시 실행하세요.')
    except (OSError,subprocess.CalledProcessError): raise ValueError('로컬 촬영 영상을 읽지 못했습니다. 파일과 음성을 확인하세요.')
    finally: _SLOT.release()
