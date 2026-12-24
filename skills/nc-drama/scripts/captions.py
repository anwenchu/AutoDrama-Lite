"""Build SRT and styled ASS from dialogue windows or narration word boundaries on the final edit timeline."""
import math
from pathlib import Path
import re
from speech import rendered_words


def ass_text(text):
    return text.replace('\\', '＼').replace('{', '｛').replace('}', '｝').replace('\n', ' ')



def _phrases(text, limit):
    """Break long lines at nearby phrase or word boundaries, keeping punctuation."""
    text = ' '.join(text.split())
    while len(text) > limit:
        span = min(limit, (len(text) + 1)//2 if len(text) < 2*limit else limit)
        breaks = [m.end() for m in re.finditer(r'[，。！？、；：,.!?…\s]', text[:limit])
                  if m.end() >= limit//3]
        cut = min(breaks, key=lambda n: abs(n-span)) if breaks else span
        if cut>1 and text[cut] in '，。！？、；：,.!?…':
            cut -= 1
        yield text[:cut].strip()
        text = text[cut:].strip()
    if text:
        yield text


def _reveal(beats, text, cue):
    """Use an authored pause only where the selected take has no measured boundary."""
    if not isinstance(cue, dict):
        return
    word, delay = cue.get('word'), cue.get('after')
    if not isinstance(word, str) or not word or text.count(word) != 1 or type(delay) not in (int, float):
        return
    index, at = text.index(word), beats[0][1] + delay
    for i, ((lo, begin), (hi, end)) in enumerate(zip(beats, beats[1:])):
        if lo < index < hi and begin < at < end:
            beats.insert(i+1, (index, at))
            return


def dialogue_events(shots, manifest, limit, *, speech_only=False):
    """Line windows are in source seconds. Place them on the actual cut timeline."""
    by_id = {shot['id']:shot for shot in shots}
    offset = 0.
    for clip in manifest:
        length = clip['duration']
        start = clip.get('audio_in', clip.get('in', 0))
        at, offset = offset, offset+length
        if clip.get('placeholder') or 'missing_audio' in clip.get('risks', ()):
            continue
        script = by_id.get(clip.get('shot'), {}).get('dialogue') or []
        heard = (clip.get('decision') or {}).get('lines') or []
        for i, line in enumerate(script):
            if not isinstance(line, dict) or not isinstance(line.get('text'), str):
                continue
            timing = heard[i] if len(heard)==len(script) else {}
            try:
                a = float(timing.get('start', line.get('at')))
                b = float(timing.get('end', line.get('until')))
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(a) and math.isfinite(b) and a < b and b > start and a < start+length):
                continue
            # Measurements follow the selected cut, while written/heard windows
            # are on the source clock. Never offset a measured beat twice.
            measured = (clip.get('dialogue_edit') or {}).get('lines') or []
            sync = measured[i] if len(measured)==len(script) else None
            if speech_only:
                # Hidden captions are still audible. Measured times already belong to this cut.
                begin, end = (sync['starts'][0][1], sync['end']) if sync and sync.get('starts') else (
                    max(a-start, 0), min(b-start, length))
                yield at + begin, at + end
                continue
            text = timing.get('caption', line.get('caption', line['text']))
            if text is False or text == '':
                continue
            if not isinstance(text, str):
                text = line['text']
            # Measured phrase indexes belong to the original words only.
            if sync and text == line['text']:
                beats = sync['starts'] + [[len(text), sync['end']]]
            else:
                beats = [(0, max(a-start,0)), (len(text), min(b-start,length))]
            if text == line['text']:
                _reveal(beats, text, line.get('caption_reveal'))
            for (lo, begin), (hi, end) in zip(beats, beats[1:]):
                parts = list(_phrases(text[lo:hi], limit))
                weight = sum(map(len, parts))
                elapsed = 0
                for part in parts:
                    if not part:
                        continue
                    left = round((at+begin+(end-begin)*elapsed/weight)*1000)
                    elapsed += len(part)
                    right = round((at+begin+(end-begin)*elapsed/weight)*1000)
                    if right > left:
                        yield left, right, part


def make_subtitles(root, p, shots, manifest, output_stem):
    import pysubs2
    subs = pysubs2.SSAFile()
    subs.info.update(PlayResX=str(p['width']), PlayResY=str(p['height']), WrapStyle='2')
    cfg = p.get('subtitles', {})
    font = cfg.get('font', 'PingFang SC')
    # CoreText may expose PingFang in the UI but not to sandboxed libass.
    if font == 'PingFang SC' and Path('/System/Library/Fonts/Hiragino Sans GB.ttc').is_file():
        font = 'Hiragino Sans GB'
    subs.styles['Default'] = pysubs2.SSAStyle(fontname=font,
        fontsize=cfg.get('font_size', 38), alignment=pysubs2.Alignment.BOTTOM_CENTER, marginv=int(p['height'] * .08),
        outline=2, shadow=0, primarycolor=pysubs2.Color(255, 255, 255))
    limit = int(cfg.get('max_chars', 16))
    if not 4 <= limit <= 40:
        raise ValueError('subtitles.max_chars 需为 4–40')
    if p.get('audio_mode') == 'native':
        style = subs.styles['Default']
        style.fontsize = cfg.get('font_size') or round(min(p['width'], p['height'])*.052)
        style.outline = max(1.5, style.fontsize*.056)
        style.shadow = max(.5, style.fontsize*.023)
        # Reserve space on portrait videos for the player's edge controls.
        limit = min(limit, max(4, int(p['width']*.88 / style.fontsize)))
        for start, end, text in dialogue_events(shots, manifest, limit):
            subs.append(pysubs2.SSAEvent(start=start, end=end, text=ass_text(text)))
        if not subs.events:
            return None, None
    offset = 0
    by_id = {s['id']: s for s in shots}
    for clip in manifest:
        if 'shot' not in clip:
            continue
        s = by_id[clip['shot']]
        if p.get('audio_mode') != 'native' and s.get('narration'):
            # Reuse the same measured schedule as the audio mixer; no guessed subtitle shifts.
            words = rendered_words(root, p, s, clip['duration'])
            lead = 0
            english = p.get('locale', '').startswith('en') or s.get('voice', p.get('tts', {}).get('voice', '')).startswith('en-')
            separator = ' ' if english else ''
            group = []
            def emit():
                if not group:
                    return
                text = separator.join(w['text'] for w in group)
                # Word boundaries supply measured times; splitting is by semantic token, not invented per-character times.
                safe = ass_text(text)
                for keyword in sorted(s.get('highlights', []), key=len, reverse=True):
                    if keyword and ass_text(keyword) in safe:
                        safe = safe.replace(ass_text(keyword), '{\\c&H00FFFF&}' + ass_text(keyword) + '{\\c&HFFFFFF&}')
                start = round((offset + lead + group[0]['start']) * 1000)
                end = round((offset + lead + group[-1]['end']) * 1000)
                subs.append(pysubs2.SSAEvent(start=start, end=end, text=safe))
            for word in words:
                if group and (len(separator.join(w['text'] for w in group + [word])) > limit or word['start'] - group[-1]['end'] > .5):
                    emit()
                    group = []
                group.append(word)
                if re.search(r'[。！？!?；;]$', word['text']):
                    emit()
                    group = []
            emit()
        offset += clip['duration']
    ass = Path(str(output_stem)+'.ass')
    srt = Path(str(output_stem)+'.srt')
    subs.save(str(ass))
    subs.save(str(srt))
    return ass, srt
