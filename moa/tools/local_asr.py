#!/usr/bin/env python3
"""Offline audio-only transcription. Setup/download is deliberately separate."""
import argparse
import shutil
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / 'models/faster-whisper-small'
LIMITS = ['Machine-generated speech recognition, not a verified verbatim transcript.',
          'Word and segment times are approximate; review against source audio.',
          'Music, overlapping voices, accents, names and short clips may cause errors or omitted speech.',
          'Language is detected or explicitly selected, not translated. No OCR or caption text is used.']


def no_network(*args, **kwargs):
    raise RuntimeError('Network access is disabled during local transcription')


def fail_timeout(signum, frame):
    raise TimeoutError('Local transcription exceeded 600 seconds')


def bounded(value, duration):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError('ASR returned a non-finite timestamp')
    return round(max(0., min(duration, value)), 3)


def transcribe(path, language='auto'):
    started = time.monotonic()
    if language not in ('auto', 'ko', 'en'):
        raise ValueError('Language must be auto, ko or en')
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file() or path.stat().st_size > 200 * 1024 * 1024:
        raise ValueError('Expected a local media file no larger than 200 MB')
    for name in ('model.bin', 'config.json', 'tokenizer.json', 'vocabulary.txt'):
        if not (MODEL / name).is_file():
            raise RuntimeError('Local ASR model is missing; setup is required. Runtime does not download models.')
    # No network protocol or playlist input reaches a decoder. Decode to PCM in a
    # bounded subprocess, then pass an in-memory array to the ASR library.
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    args = [ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe',
            '-format_whitelist', 'mov,matroska,webm,mp3,wav,flac,ogg,aac', '-i', str(path),
            '-map', '0:a:0', '-t', '601', '-vn', '-ac', '1', '-ar', '16000',
            '-f', 's16le', 'pipe:1']
    decoded = subprocess.run(args, capture_output=True, timeout=90)
    if decoded.returncode:
        raise ValueError('Audio decoding failed or media has no audio track: ' + decoded.stderr.decode(errors='replace')[-600:])
    duration = len(decoded.stdout) / 32000
    if not 0 < duration <= 600:
        raise ValueError('Audio duration must be greater than zero and no more than 600 seconds')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
    socket.create_connection = no_network
    socket.socket.connect = no_network
    socket.socket.connect_ex = no_network
    socket.getaddrinfo = no_network
    import numpy as np
    from faster_whisper import WhisperModel
    audio = np.frombuffer(decoded.stdout, dtype=np.int16).astype(np.float32) / 32768.
    model = WhisperModel(str(MODEL), device='cpu', compute_type='int8', cpu_threads=4,
                         num_workers=1, local_files_only=True)
    iterator, info = model.transcribe(audio, language=None if language == 'auto' else language,
                                     task='transcribe', beam_size=5, word_timestamps=True,
                                     vad_filter=True, condition_on_previous_text=False)
    segments = []
    for s in iterator:
        start, end = bounded(s.start, duration), bounded(s.end, duration)
        text = s.text.strip()
        if not text or end <= start:
            continue
        words = []
        for w in s.words or []:
            ws, we = max(start, bounded(w.start, duration)), min(end, bounded(w.end, duration))
            if we > ws:
                words.append(dict(start=ws, end=we, word=w.word, probability=round(float(w.probability), 5)))
        segments.append(dict(start=start, end=end, text=text, words=words,
                             avg_logprob=round(float(s.avg_logprob), 5),
                             no_speech_probability=round(float(s.no_speech_prob), 5)))
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    manifest = json.loads((ROOT / 'tools/asr_model_manifest.json').read_text())
    return dict(status='completed', source_sha256=h.hexdigest(), language=info.language, requested_language=language,
                language_probability=round(float(info.language_probability), 5),
                engine='faster-whisper 1.2.1 / CTranslate2 CPU int8', model='small (multilingual)',
                segments=segments, text=' '.join(s['text'] for s in segments),
                duration_seconds=round(duration, 3), elapsed_seconds=round(time.monotonic()-started, 3),
                provenance=dict(source='local_audio_asr', source_sha256=h.hexdigest(),
                                model_repository=manifest['repo'], model_revision=manifest['revision'],
                                inference='offline', task='transcribe', verified_by_human=False,
                                generated_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())),
                limits=LIMITS + ([] if segments else ['No speech was recognized; this is not proof that no speech exists.']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True)
    parser.add_argument('--language', default='auto')
    args = parser.parse_args()
    signal.signal(signal.SIGALRM, fail_timeout)
    signal.alarm(600)
    try:
        result = transcribe(args.input, args.language)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as exc:
        print(json.dumps(dict(status='error', error=str(exc), error_type=type(exc).__name__,
                              segments=[], text='', limits=LIMITS), ensure_ascii=False))
        return 1
    finally:
        signal.alarm(0)

if __name__ == '__main__':
    sys.exit(main())
