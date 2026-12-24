"""Executable shot-local ASS cards/HUDs and solid rectangles for controlled UI charts. Fixed screen-space only, no pretend perspective tracking."""
import re
from pathlib import Path
from timing import number, shot_duration


def validate_graphics(shot, duration=None):
    limit = shot_duration(shot) if duration is None else number(duration)
    cards = shot.get('graphics', [])
    if not isinstance(cards, list):
        raise ValueError('graphics必须为列表')
    for card in cards:
        kind = card.get('kind')
        allowed = {'kind','start','end','x','y','width','height','background'}
        if kind == 'card':
            allowed |= {'text','font_size','color','font'}
        if set(card) - allowed or kind not in ('card','rect'):
            raise ValueError('不支持的graphics字段或kind；不能静默忽略后期需求')
        if not 0 <= number(card['start']) < number(card['end']) <= limit + .001:
            raise ValueError('图层时间超出镜段')
        if kind == 'card' and (not isinstance(card.get('text'), str) or not card['text'].strip()):
            raise ValueError('图层必须有明确文字')
        x,y,w,h = [number(card[k]) for k in ('x','y','width','height')]
        if not 0 <= x < 1 or not 0 <= y < 1 or w <= 0 or h <= 0 or x+w > 1.001 or y+h > 1.001:
            raise ValueError('图层坐标需为画面内0—1比例')
        if not 8 <= number(card.get('font_size',38)) <= 240:
            raise ValueError('图层字号需为8—240像素')
        for key in (('color','background') if kind == 'card' else ('background',)):
            if not re.fullmatch(r'#[0-9A-Fa-f]{6}',card.get(key,'')):
                raise ValueError('图层颜色需为#RRGGBB')


def ass_color(hex_color):
    rgb = hex_color[1:]
    return rgb[4:6]+rgb[2:4]+rgb[:2]


def _title(subs, title, w, h, length):
    """Two lines on the actual picture. No text box and no title in the dialogue SRT."""
    import pysubs2
    from captions import ass_text
    start = max(0, round(number(title.get('at', 0))*1000))
    stop = round(min(length, number(title.get('until', length)))*1000)
    for key, y, scale, spacing, delay in (('text', .43, .127, .08, 0), ('episode', .58, .052, .25, 190)):
        text = ' '.join(str(title.get(key, '')).split())
        if not text or stop <= start + delay:
            continue
        font = 'Hiragino Sans GB' if Path('/System/Library/Fonts/Hiragino Sans GB.ttc').is_file() else 'sans-serif'
        size = round(min(h * scale, .84*w/(len(text)*(1+spacing))))
        tags = (r'{\an5\pos(%d,%d)\fn%s\fs%d\fsp%d\b1\bord%.1f\shad%.1f'
                r'\1c&H4E3120&\3c&HFAFDFF&\4c&H743625&\4a&HBA&\fad(160,200)}'
                % (w//2, round(h*y), font, size, round(size*spacing), h*.0025, h*.003))
        subs.append(pysubs2.SSAEvent(start=start+delay, end=stop, text=tags+ass_text(text), layer=20))


def compile_graphics(p, shot, path, duration=None):
    import pysubs2
    validate_graphics(shot,duration)
    title = shot.get('edit', {}).get('title')
    if not title and not shot.get('graphics'):
        return None
    w,h = p['width'],p['height']
    subs = pysubs2.SSAFile()
    subs.info.update(PlayResX=str(w),PlayResY=str(h),WrapStyle='2')
    subs.styles['Default'] = pysubs2.SSAStyle(fontname='Arial',fontsize=38,outline=0,shadow=0,
                                             alignment=pysubs2.Alignment.TOP_LEFT)
    for i,card in enumerate(shot.get('graphics', [])):
        x,y,cw,ch = [round(card[k]*base) for k,base in [('x',w),('y',h),('width',w),('height',h)]]
        start,end = round(card['start']*1000),round(card['end']*1000)
        bg = r'{\an7\pos(%d,%d)\bord0\shad0\1c&H%s&\p1}m 0 0 l %d 0 l %d %d l 0 %d{\p0}' % (x,y,ass_color(card['background']),cw,cw,ch,ch)
        subs.append(pysubs2.SSAEvent(start=start,end=end,text=bg,layer=2*i))
        if card['kind'] == 'rect':
            continue
        from captions import ass_text
        # Explicit lines fit inside a fixed panel; caller supplies editorial line breaks.
        safe = r'\N'.join(ass_text(line) for line in card['text'].splitlines())
        font = card.get('font','Arial').replace('\\','').replace('{','').replace('}','')
        text = r'{\an5\pos(%d,%d)\fn%s\fs%d\bord0\shad0\1c&H%s&}%s' % (x+cw//2,y+ch//2,font,card.get('font_size',38),ass_color(card['color']),safe)
        subs.append(pysubs2.SSAEvent(start=start,end=end,text=text,layer=2*i+1))
    if title:
        _title(subs, title, w, h, shot_duration(shot) if duration is None else duration)
    if not subs.events:
        return None
    subs.save(str(path))
    return path
