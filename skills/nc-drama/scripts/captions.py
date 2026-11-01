"""Build SRT and styled ASS from EdgeTTS word boundaries on the final edit timeline."""
import re
from common import read, local
from speech import checked_speech


def ass_text(text):
    return text.replace('\\', '＼').replace('{', '｛').replace('}', '｝').replace('\n', ' ')


def make_subtitles(root, p, shots, manifest, output_stem):
    import pysubs2
    subs = pysubs2.SSAFile()
    subs.info.update(PlayResX=str(p['width']), PlayResY=str(p['height']), WrapStyle='2')
    cfg = p.get('subtitles', {})
    subs.styles['Default'] = pysubs2.SSAStyle(fontname=cfg.get('font', 'PingFang SC'),
        fontsize=cfg.get('font_size', 38), alignment=pysubs2.Alignment.BOTTOM_CENTER, marginv=int(p['height'] * .08),
        outline=2, shadow=0, primarycolor=pysubs2.Color(255, 255, 255))
    limit = int(cfg.get('max_chars', 16))
    if not 4 <= limit <= 40:
        raise ValueError('subtitles.max_chars 需为 4–40')
    offset = 0
    by_id = {s['id']: s for s in shots}
    for clip in manifest:
        if 'shot' not in clip:
            continue
        s = by_id[clip['shot']]
        if s.get('narration'):
            meta = checked_speech(root, p, s)
            lead = float(p.get('tts', {}).get('lead_seconds', .2))
            if lead + meta['duration'] > clip['duration'] + .02:
                raise ValueError(s['id'] + ' 裁切后镜长放不下旁白，禁止截断声音')
            words = read(local(root, meta['words_file']))
            group = []
            def emit():
                if not group:
                    return
                text = ''.join(w['text'] for w in group)
                # Word boundaries supply measured times; splitting is by semantic token, not invented per-character times.
                safe = ass_text(text)
                for keyword in sorted(s.get('highlights', []), key=len, reverse=True):
                    if keyword and ass_text(keyword) in safe:
                        safe = safe.replace(ass_text(keyword), '{\\c&H00FFFF&}' + ass_text(keyword) + '{\\c&HFFFFFF&}')
                start = round((offset + lead + group[0]['start']) * 1000)
                end = round((offset + lead + group[-1]['end']) * 1000)
                subs.append(pysubs2.SSAEvent(start=start, end=end, text=safe))
            for word in words:
                if group and (sum(len(w['text']) for w in group) + len(word['text']) > limit or word['start'] - group[-1]['end'] > .5):
                    emit()
                    group = []
                group.append(word)
                if re.search(r'[。！？!?；;]$', word['text']):
                    emit()
                    group = []
            emit()
        offset += clip['duration']
    ass = output_stem.with_suffix('.ass')
    srt = output_stem.with_suffix('.srt')
    subs.save(str(ass))
    subs.save(str(srt))
    return ass, srt
