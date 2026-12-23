"""One derived edit timeline; measured voice schedules never alter source timestamps."""
import math
import re
import unicodedata


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('时间/尺寸必须是有限数字')
    return float(value)


def source_window(shot):
    """Resolve a v2 retained range on the original clip, without implied padding."""
    edit = shot.get('edit', {})
    if not isinstance(edit, dict):
        raise ValueError('剪辑窗口必须是对象')
    seconds = number(shot.get('seconds'))
    start = number(edit.get('in', 0))
    end = edit.get('out')
    if start > 0 and end is None:
        raise ValueError('非零剪辑入点须明确填写 edit.out，不能从入点再取整个原片')
    stop = seconds if end is None else number(end)
    if not 0 <= start < stop <= seconds:
        raise ValueError('剪辑入出点超出可用原片，请先确认原片长度')
    return start, stop


def shot_duration(shot):
    edit = shot.get('edit', {})
    start = number(edit.get('in', 0))
    out = edit.get('out')
    duration = number(shot['seconds']) if out is None else number(out) - start
    if start < 0 or duration <= 0 or (out is not None and number(out) > start + number(shot['seconds']) + .02):
        raise ValueError('剪辑入出点超出计划镜长')
    return duration


def sync_timeline(data):
    cursor = 0.0
    for shot in data['shots']:
        end = round(cursor + shot_duration(shot), 9)
        shot['timeline'] = {'start': cursor, 'end': end}
        cursor = end
    return cursor


def timeline_errors(data):
    cursor = 0.0
    errors = []
    for shot in data['shots']:
        end = round(cursor + shot_duration(shot), 9)
        if 'timeline' in shot and shot['timeline'] != {'start': cursor, 'end': end}:
            errors.append(shot['id'] + ' timeline已过期，请按最终镜长重新派生')
        cursor = end
    return errors


def tokens(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize('NFKC', text).casefold(), re.UNICODE)


def validate_schedule(shot, duration=None):
    schedule = shot.get('voice_schedule')
    if schedule is None:
        return
    if not isinstance(schedule, list) or not schedule:
        raise ValueError('voice_schedule需为非空分段列表')
    limit = shot_duration(shot) if duration is None else number(duration)
    previous = 0
    for part in schedule:
        if not isinstance(part.get('text'), str) or not tokens(part['text']):
            raise ValueError('口播分段必须有文字')
        if 'trim_silence' in part and not isinstance(part['trim_silence'], bool):
            raise ValueError('trim_silence必须为布尔值')
        at, until = number(part['at']), number(part['until'])
        if not previous <= at < until <= limit + .001:
            raise ValueError('口播窗口重叠或超出镜段')
        previous = until
    if tokens(' '.join(p['text'] for p in schedule)) != tokens(shot.get('narration', '')):
        raise ValueError('口播分段必须完整顺序覆盖原旁白，不得增删台词')


def voice_segments(p, shot, words, audio_duration, duration=None):
    """Map actual WordBoundary events to scheduled windows, cutting only in a measured gap."""
    limit = shot_duration(shot) if duration is None else number(duration)
    validate_schedule(shot, limit)
    total = number(audio_duration)
    if not shot.get('voice_schedule'):
        at = number(p.get('tts', {}).get('lead_seconds', .2))
        if at < 0 or at + total > limit + .02:
            raise ValueError('裁切后镜长放不下旁白，禁止截断声音')
        return [{'source_start': 0, 'source_end': total, 'at': at, 'words': words}]
    if not words:
        raise ValueError('口播分段需要真实词级时间戳')
    flattened = []
    for i, word in enumerate(words):
        start, end = number(word['start']), number(word['end'])
        if not 0 <= start < end <= total + .001:
            raise ValueError('词级时间戳超出音频')
        flattened.extend((token, i) for token in tokens(word['text']))
    expected = tokens(shot['narration'])
    if [t for t, _ in flattened] != expected:
        raise ValueError('实际词边界与口播文字不匹配，不能猜测分段')
    boundaries = [0]
    cursor = 0
    for part in shot['voice_schedule'][:-1]:
        cursor += len(tokens(part['text']))
        left, right = flattened[cursor-1][1], flattened[cursor][1]
        if left == right or words[left]['end'] > words[right]['start']:
            raise ValueError('分段处没有完整词间隙，不能截断单词')
        boundaries.append((words[left]['end'] + words[right]['start']) / 2)
    boundaries.append(total)
    result = []
    for i, part in enumerate(shot['voice_schedule']):
        start, end = boundaries[i:i+2]
        selected = [w for w in words if w['start'] >= start and w['end'] <= end + .001]
        if part.get('trim_silence'):
            # Opt-in edit: retain complete measured words with phoneme safety margins.
            # This changes silence only, never speed or provider timestamps.
            if not selected:
                raise ValueError('口播分段没有完整实测单词，不能裁静音')
            start = max(start, selected[0]['start'] - .06)
            end = min(end, selected[-1]['end'] + .12)
        if part['at'] + end - start > part['until'] + .02:
            raise ValueError('口播分段长于指定窗口，需调整导演时间或重新配音，不能截断')
        result.append({'source_start': start, 'source_end': end, 'at': part['at'], 'words': selected})
    return result


def mapped_words(segments):
    return [dict(w, start=seg['at'] + w['start'] - seg['source_start'],
                    end=seg['at'] + w['end'] - seg['source_start'])
            for seg in segments for w in seg['words']]


def main():
    import argparse
    import json
    from common import load, save, lock
    parser = argparse.ArgumentParser(description='从seconds与edit入出点派生唯一时间轴')
    parser.add_argument('project')
    parser.add_argument('--write',action='store_true')
    args=parser.parse_args()
    root,_,data=load(args.project)
    if args.write:
        with lock(root):
            _,_,data=load(root)
            total=sync_timeline(data)
            save(root/'shots.json',data)
    else:
        total=sync_timeline(data)
    print(json.dumps({'total_seconds':total,'written':args.write,
                      'shots':[{'id':s['id'],**s['timeline']} for s in data['shots']]},ensure_ascii=False))


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,TypeError,OSError) as error:raise SystemExit(str(error))
