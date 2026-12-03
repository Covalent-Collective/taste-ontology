"""Measured audio landmarks, never semantic sound identification."""
import array
import math
import subprocess
import sys

RATE = 8000
WINDOW = RATE // 40
MAX_MARKERS = 24

def _db(amplitude):
    return 20 * math.log10(max(amplitude, 1) / 32768)

def measure(pcm):
    samples = array.array('h')
    samples.frombytes(pcm[:len(pcm) // 2 * 2])
    if sys.byteorder != 'little':
        samples.byteswap()
    if not samples:
        return {'status': 'empty', 'cues': []}
    rms = []
    for pos in range(0, len(samples), WINDOW):
        block = samples[pos:pos + WINDOW]
        rms.append(_db(math.sqrt(sum(v*v for v in block) / len(block))))
    peak = _db(max(abs(v) for v in samples))
    quiet = -50  # dBFS; this is a measurement threshold, not perceived silence
    result = {'status': 'silent' if peak < quiet else 'measured',
              'peak_dbfs': round(peak, 1), 'duration': round(len(samples)/RATE, 2),
              'quiet_pct': round(100 * sum(v < quiet for v in rms) / len(rms)),
              'cues': []}
    if result['status'] == 'silent':
        return result
    candidates = []
    for index, value in enumerate(rms):
        start = max(0, index - 4)
        previous = rms[start:index]
        baseline = sorted(previous)[len(previous)//2] if previous else -90
        rise = value - baseline
        if value >= -45 and rise >= 10:
            if not candidates or index - candidates[-1][0] >= 4:
                candidates.append((index, rise))
    result['cue_count'] = len(candidates)
    selected = sorted(sorted(candidates, key=lambda x: -x[1])[:MAX_MARKERS])
    result['cues'] = [{'time': round(i*WINDOW/RATE, 3), 'rise_db': round(r, 1)}
                      for i, r in selected]
    return result

def analyze(path, duration):
    try:
        completed = subprocess.run(
            ['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file,pipe',
             '-format_whitelist','mov,matroska,webm','-i',str(path),'-map','0:a:0',
             '-t',str(min(duration,600)),'-af','aresample=8000:async=1:first_pts=0',
             '-ac','1','-ar',str(RATE),'-f','s16le','pipe:1'],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45, check=True)
    except (subprocess.SubprocessError, OSError):
        raise ValueError('오디오를 읽지 못했어요. 소리가 들어 있는 MP4/MOV/WebM 파일을 확인하세요.')
    return measure(completed.stdout)
