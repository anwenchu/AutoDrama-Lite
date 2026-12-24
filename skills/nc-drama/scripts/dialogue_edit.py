"""Local native speech edit. Energy locates pauses, never words or speakers."""
from array import array
import math
import re
import subprocess
import sys
from statistics import median

STEP = .02


def _levels(ff, source, start, duration):
    # Decode only the chosen window, before adding score, cues or room tone.
    raw = subprocess.check_output([ff, '-v','error','-nostdin','-ss',str(start),'-i',str(source),
        '-t',str(duration),'-vn','-ac','1','-af','highpass=f=170,lowpass=f=3400',
        '-ar','8000','-f','s16le','-'], stderr=subprocess.DEVNULL, timeout=12)
    pcm = array('h', raw)
    if sys.byteorder != 'little':
        pcm.byteswap()
    return [10*math.log10(max(1,sum(x*x for x in pcm[i:i+160])/160)/(32768**2))
            for i in range(0,len(pcm)-159,160)]


def _phrasing(text):
    # Keep short vocatives, stacked punctuation and ellipses with their phrase.
    cuts, last = [], 0
    for match in re.finditer(r'[，。！？；…]+', text):
        k = match.end()
        words = sum(c.isalnum() for c in text[last:k])
        rest = sum(c.isalnum() for c in text[k:])
        if (words >= 2 or (last == 0 and words == 1 and rest >= 4)) and rest >= 2:
            cuts.append(k)
            last = k
    return cuts


def _line(levels, lo, hi, a, b, text, heard):
    first, last = math.ceil(lo/STEP), int(hi/STEP)
    values = sorted(levels[first:last])
    if len(values)<8:
        return None
    loud = values[int(.87*len(values))]
    quiet = values[int(.1*len(values))]
    if loud < -44 or loud-quiet < 13:
        return None
    # Reject isolated clicks. Keep consonants at the edges with a small margin.
    threshold = max(quiet+6, loud-19)
    active = [i for i in range(first, min(last,len(levels))-1)
              if min(levels[i], levels[i+1]) >= threshold]
    if len(active) < 5:
        return None
    # Do not extend a line into a separate noise or another voice after it.
    for i,j in zip(active,active[1:]):
        if j*STEP >= b and j-i > 12:
            active = active[:active.index(j)]
            break
    left, right = active[0]*STEP, (active[-1]+2)*STEP
    if left >= b or right <= a or right-left < .09:
        return None
    if not heard:
        a = max(lo, left-.065, a-.32)
        b = min(hi, right+.12, b+.32)
    if b-a < .15:
        return None
    # Only use a real valley near the punctuation. Never estimate a new beat
    # by counting characters when there is no clear acoustic boundary.
    gaps = [(j*STEP, (j-i-2)*STEP) for i,j in zip(active,active[1:]) if j-i >= 9]
    starts = [[0, round(a,3)]]
    for k in _phrasing(text):
        expected = left+(right-left)*sum(c.isalnum() for c in text[:k])/sum(c.isalnum() for c in text)
        if k <= 4 and gaps and gaps[0][0]-left < 1.5:
            expected = gaps[0][0]
        candidates = [(abs(t-expected)-min(.18,gap/2), t) for t,gap in gaps
                      if starts[-1][1]+.42 <= t <= b-.36 and abs(t-expected) <= min(.52,(right-left)*.23)]
        if candidates:
            starts.append([k, round(min(candidates)[1]-.035,3)])
    return dict(starts=starts, end=round(b,3)), loud


def analyse(ff, source, start, duration, lines, heard=None):
    """Clip-relative times. A failed or ambiguous measurement keeps the authored edit."""
    if not lines or duration > 60:
        return {}
    try:
        bounds = [(float(x['start' if heard else 'at'])-start,
                   float(x['end' if heard else 'until'])-start) for x in (heard or lines)]
        if len(bounds)!=len(lines) or any(not 0 <= a < b <= duration+1e-6 for a,b in bounds):
            return {}
        levels = _levels(ff,source,start,duration)
        results, peaks = [], []
        for i, (a,b) in enumerate(bounds):
            prev = bounds[i-1][1] if i else 0
            following = bounds[i+1][0] if i+1<len(bounds) else duration
            result = None
            if prev <= a and b <= following:
                lo = max(a-.32,(prev+a)/2 if i else 0)
                hi = min(b+.32,(following+b)/2 if i+1<len(bounds) else duration)
                result = _line(levels,lo,hi,a,b,lines[i]['text'],bool(heard))
            results.append(result[0] if result else None)
            if result:
                peaks.append(result[1])
        if not peaks:
            return {}
        # Move only the outliers. One gain per take preserves the performance.
        level = median(peaks)
        gain = max(-4, min(4, max(-26,min(-21,level))-level))
        return dict(gain_db=round(gain,2), lines=results)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, OverflowError):
        return {}


def balance(ff, shots, sources, counts, fps, target):
    """Move only complete phrase tails into available quiet handles. No words inferred."""
    supply, needs = {}, {}
    for i, (s, frames) in enumerate(zip(shots, counts)):
        edit = s.get('edit', {})
        if s.get('sfx') or s.get('graphics') or set(edit) - {'in', 'out'}:
            continue
        start = edit.get('in', 0)
        stop = start + frames/fps
        lines = s.get('dialogue') or []
        cues = (s.get('execution') or {}).get('cues', [])
        last = max([start] + [x['until'] for x in lines + cues])
        path, meta = sources[i]
        if not meta.get('audio') or stop < .8:
            continue
        # Read both sides of the planned cut. Require sustained activity over
        # the cut followed by a real pause, or sustained quiet after the action.
        try:
            span = min(meta['duration'], s['seconds'], stop+.75) - stop
            levels = _levels(ff, path, stop-.8, .8 + span)
        except (OSError, subprocess.SubprocessError, ValueError):
            continue
        if len(levels) < 40:
            continue
        crossing = (max(levels[34:40]) > -32 and len(levels) >= 46
                    and max(levels[40:46]) > -32)
        if lines and lines[-1]['until'] >= stop-.35 and crossing:
            for j in range(42, len(levels)-5):
                if max(levels[j:j+6]) < -42:
                    extra = math.ceil(((j-40)*STEP+.09)*fps)
                    if extra <= span*fps:
                        needs[i] = extra
                    break
        elif max(levels[:40]) < -41:
            room = math.floor(min(.79, stop-last-.32, frames/fps-.8)*fps)
            if room > 0:
                supply[i] = room
    result = list(counts)
    spare = target - sum(counts)
    if spare < 0:
        return counts
    for i, need in needs.items():
        if spare + sum(supply.values()) < need:
            continue
        result[i] += need
        debt = max(0, need-spare)
        spare = max(0, spare-need)
        for k in sorted(supply, key=lambda k: abs(k-i)):
            n = min(debt, supply[k])
            result[k] -= n
            supply[k] -= n
            debt -= n
            if not debt:
                break
    # Distribute rounding fractions only when a real edit was made.
    if result != counts:
        for i, s in enumerate(shots):
            if not spare:
                break
            stop = s.get('edit', {}).get('in', 0) + (result[i]+1)/fps
            if stop <= min(s['seconds'], sources[i][1]['duration']) and not s.get('sfx'):
                result[i] += 1
                spare -= 1
    return counts if spare else result
