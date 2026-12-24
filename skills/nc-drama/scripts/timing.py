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


def _api_limit(project):
    mode = project.get('duration_mode', 'fixed')
    if mode not in ('fixed', 'dynamic'):
        raise ValueError('duration_mode 只支持 fixed 和 dynamic')
    seconds = project.get('api_seconds')
    if mode == 'dynamic':
        if any(type(project.get(k)) is not int or project[k] != 15
               for k in ('api_seconds', 'max_shot_seconds')):
            raise ValueError('动态原片的 api_seconds 和 max_shot_seconds 须为 15 秒上限')
    elif seconds is not None and (type(seconds) is not int or not 1 <= seconds <= 15):
        raise ValueError('api_seconds 必须是 1 至 15 的整数秒')
    return seconds


def validate_api_length(project, shot):
    limit = _api_limit(project)
    if limit is None:  # Legacy projects with no API length policy.
        return
    seconds = shot.get('seconds')
    if project.get('duration_mode') == 'dynamic':
        if type(seconds) is not int or not 1 <= seconds <= limit:
            raise ValueError(f"{shot.get('id','')} 动态 API 原片必须为 1 至 {limit} 的整数秒")
    elif number(seconds) != limit:
        raise ValueError(f"{shot.get('id','')} 每条 API 原片必须为 {limit} 秒，包括尾条")
    start, stop = retained_window(project, shot)
    duration = stop - start
    execution = shot.get('execution', {})
    if not isinstance(execution, dict):
        raise ValueError('execution 必须为有效的排演对象')
    for label, rows, offset in (
        ('动作', execution.get('cues', []), start),
        ('对白', shot.get('dialogue', []), start if project.get('audio_mode', 'native') == 'native' else 0),
    ):
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"{shot.get('id','')} {label}排演必须为对象列表")
        for index, row in enumerate(rows, 1):
            if not offset <= number(row.get('at')) < number(row.get('until')) <= offset + duration + 1e-7:
                raise ValueError(f"{shot.get('id','')} 第 {index} 个{label}超出实际剪入帧，禁止截断")


def validate_api_timeline(project, shots):
    """API length is per source. The registered edit is the sum of unrounded spans."""
    if _api_limit(project) is None:
        return
    for shot in shots:
        validate_api_length(project, shot)
    total = math.fsum(shot_duration(shot) for shot in shots)
    if not shots or abs(total - number(project.get('target_seconds'))) > 1e-6:
        raise ValueError('各条 API 视频的剪入总时长与登记时长不一致')


def shot_duration(shot):
    edit = shot.get('edit', {})
    if not isinstance(edit, dict):
        raise ValueError('剪辑窗口必须是对象')
    start = number(edit.get('in', 0))
    out = edit.get('out')
    duration = number(shot['seconds']) if out is None else number(out) - start
    if start < 0 or duration <= 0 or (out is not None and number(out) > start + number(shot['seconds']) + .02):
        raise ValueError('剪辑入出点超出计划镜长')
    return duration


def shot_frames(shot, fps):
    """Round once per shot. Unused subframes never carry to a different clip."""
    fps = number(fps)
    if not 0 < fps <= 1000:
        raise ValueError('帧率无效')
    frames = math.floor(shot_duration(shot) * fps + .001)
    if frames < 1:
        raise ValueError(str(shot.get('id', '')) + ' 镜段不足一帧')
    return frames


def picture_events(shot, fps, *, start=None, frames=None):
    """Source seconds in the storyboard, zero-based frames on the chosen cut."""
    edit = shot.get('edit', {})
    if not any(key in edit for key in ('freeze_at', 'black_at')):
        return {}
    if start is None:
        start = source_window(shot)[0]
    if frames is None:
        frames = shot_frames(shot, fps)
    events = {}
    for key in ('freeze_at', 'black_at'):
        if key not in edit:
            continue
        # Use the first displayed frame at or after the cue.
        index = math.ceil((number(edit[key]) - start) * fps - 1e-7)
        if edit[key] < start or not 0 <= index < frames:
            raise ValueError(f"{shot['id']} edit.{key} 必须落在本次保留的画面内")
        events[key] = index
    if len(events) == 2 and events['freeze_at'] >= events['black_at']:
        raise ValueError(f"{shot['id']} 定格和切黑之间至少保留一帧")
    return events


def retained_seconds(project, shot):
    if project.get('api_seconds') is None:
        return shot_duration(shot)
    fps = number(project.get('fps', 24))
    return shot_frames(shot, fps) / fps


def retained_window(project, shot):
    """Bounds on the source clock, including per-shot frame rounding for API clips."""
    start, end = source_window(shot)
    if project.get('api_seconds') is not None:
        end = start + retained_seconds(project, shot)
    return start, end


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
    limit = retained_seconds(p, shot) if duration is None else number(duration)
    tolerance = 1e-7 if p.get('api_seconds') is not None else .02
    validate_schedule(shot, limit)
    total = number(audio_duration)
    if not shot.get('voice_schedule'):
        at = number(p.get('tts', {}).get('lead_seconds', .2))
        if at < 0 or at + total > limit + tolerance:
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
        if part['at'] + end - start > min(limit, part['until']) + tolerance:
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
