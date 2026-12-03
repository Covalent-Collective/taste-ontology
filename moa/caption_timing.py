"""Pure, lossless caption chunk proposals. Timing is estimated, never ASR alignment."""
import copy
import math
import re
import unicodedata

MAX_CUES = 60
DISPLAY_UNITS = 28  # Roughly fourteen wide Korean characters or 28 Latin characters.
TIMING_NOTICE = '자막 시간은 글의 읽기 길이로 나눈 추정값입니다. 실제 음성과 자동 정렬한 결과가 아닙니다.'


def _glyphs(text):
    """Keep combining marks, variation selectors and joined emoji with their base."""
    groups = []
    for char in text:
        if groups and (unicodedata.combining(char) or unicodedata.category(char).startswith('M') or char == '\u200d' or groups[-1].endswith('\u200d') or '\U0001f3fb' <= char <= '\U0001f3ff'):
            groups[-1] += char
        else:
            groups.append(char)
    return groups


def _units(text):
    return sum(2 if unicodedata.east_asian_width(g[0]) in ('W', 'F') else 1 for g in _glyphs(text) if not g.isspace())


def _split(text):
    # Original whitespace is carried with each token, including leading/trailing whitespace.
    tokens = re.findall(r'\s+|\S+\s*', text)
    pieces = []
    broke_word = False
    for token in tokens:
        if _units(token) <= DISPLAY_UNITS:
            pieces.append(token)
            continue
        broke_word = True
        current = ''
        for glyph in _glyphs(token):
            if current and _units(current + glyph) > DISPLAY_UNITS:
                pieces.append(current)
                current = ''
            current += glyph
        if current:
            pieces.append(current)
    chunks, current = [], ''
    for piece in pieces:
        if current.strip() and _units(current + piece) > DISPLAY_UNITS:
            chunks.append(current)
            current = ''
        current += piece
        if current.strip() and re.search(r'[.!?。！？][\"\'”’)]*\s*$', current):
            chunks.append(current)
            current = ''
    if current:
        if current.strip(): chunks.append(current)
        elif chunks: chunks[-1] += current
    return chunks, broke_word


def _merge(chunks, maximum):
    # Join adjacent pieces only, so concatenating cue texts reconstructs the input exactly.
    chunks = list(chunks)
    while len(chunks) > maximum:
        index = min(range(len(chunks)-1), key=lambda n: _units(chunks[n]) + _units(chunks[n+1]))
        chunks[index:index+2] = [chunks[index] + chunks[index+1]]
    return chunks


def plan(rows, *, replace_existing=False):
    """Return copied rows plus review warnings; do not read/write projects or media.

    Existing explicit cue lists (including an intentionally empty list) are unchanged
    unless replacement was explicitly requested. New callers should omit that field.
    Text spacing/punctuation are lossless: ''.join(cue['text']) == adaptation.
    """
    if not isinstance(rows, list) or len(rows) > 1200 or not isinstance(replace_existing, bool):
        raise ValueError('자막을 나눌 장면은 1,200개 이하의 목록으로 입력하세요.')
    output = copy.deepcopy(rows)
    warnings, generated, preserved = [], [], []
    for index, row in enumerate(output):
        if not isinstance(row, dict): raise ValueError('장면 형식을 확인하세요.')
        if 'caption_cues' in row and row['caption_cues'] is not None:
            if not isinstance(row['caption_cues'], list): raise ValueError('기존 자막 구간 형식을 확인하세요.')
            if not replace_existing:
                preserved.append(index)
                continue
        text = row.get('adaptation', '')
        if not isinstance(text, str) or len(text) > 4000: raise ValueError('장면 대본은 4,000자 이하의 문장이어야 합니다.')
        try:
            a, b = row['start'], row['end']
            if isinstance(a, bool) or isinstance(b, bool): raise ValueError()
            a, b = float(a), float(b)
            span = b-a
            if not math.isfinite(a) or not math.isfinite(b) or a < 0 or not 0 < span <= 600: raise ValueError()
        except (KeyError, ValueError, TypeError, OverflowError):
            raise ValueError('장면 시작과 끝은 0~600초 길이의 유효한 구간이어야 합니다.')
        if not text.strip(): continue
        chunks, broke_word = _split(text)
        maximum = min(MAX_CUES, max(1, math.floor(span / .5)))
        if len(chunks) > maximum:
            chunks = _merge(chunks, maximum)
            warnings.append(f'{index+1}번 장면: 짧은 표시 구간 또는 60개 제한 때문에 일부 문장을 묶었습니다. 장면을 늘리거나 대본을 줄여 확인하세요.')
        if broke_word:
            warnings.append(f'{index+1}번 장면: 긴 붙임말을 글자 경계에서 나눴습니다. 단어와 줄바꿈을 확인하세요.')
        if any(_units(c) > DISPLAY_UNITS * 2 for c in chunks):
            warnings.append(f'{index+1}번 장면: 두 줄보다 긴 자막이 생길 수 있습니다. 미리보기에서 확인하세요.')
        weights = [max(1, _units(c)) for c in chunks]
        total, consumed, previous = sum(weights), 0, 0.0
        cues = []
        for n, (chunk, weight) in enumerate(zip(chunks, weights)):
            consumed += weight
            end = span if n == len(chunks)-1 else span * consumed / total
            cues.append({'start':previous, 'end':end, 'text':chunk, 'caption_style':copy.deepcopy(row.get('caption_style') or {})})
            previous = end
        row['caption_cues'] = cues
        generated.append(index)
        if min(c['end']-c['start'] for c in cues) < .5:
            warnings.append(f'{index+1}번 장면: 0.5초보다 짧은 자막이 있습니다. 실제 읽기 속도를 확인하세요.')
        if row.get('caption_animation', 'none') != 'none':
            warnings.append(f'{index+1}번 장면: 장면 효과 설정은 보존했지만 현재 시간별 자막 렌더링은 페이드·상승 효과를 사용하지 않습니다.')
    if generated: warnings.insert(0, TIMING_NOTICE)
    return {'rows':output, 'warnings':warnings, 'generated_indices':generated, 'preserved_indices':preserved,
            'timing':'estimated_reading_units', 'speech_aligned':False}
