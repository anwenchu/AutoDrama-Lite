"""Preview-only source decisions. Reads local bytes; never changes a shot or approves a cut."""
import hashlib
import json
import math
import music
from pathlib import Path
import sys

from common import file_hash, inputs, local, media_info
from timing import number, shot_frames, validate_api_timeline, picture_events


def read_decisions(name):
    if name is None:
        return None
    if name == '-':
        raw = sys.stdin.buffer.read(1024 * 1024 + 1)
    else:
        with Path(name).open('rb') as f:
            raw = f.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError('选剪清单超过 1 MiB')
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError('选剪清单需要 JSON 对象')
    return obj


def signature(obj):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _stream_seconds(stream):
    try:
        value = float(stream['duration'])
        if 0 < value < math.inf:
            return value
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    raise ValueError('无法核实原片音视频流时长')


def _source(root, item, sid):
    if item.get('status') not in ('downloaded','approved') or not item.get('file'):
        raise ValueError(sid + ' 候选未下载')
    path = local(root, item['file'])
    if not path.is_file() or file_hash(path) != item.get('sha256'):
        raise ValueError(sid + ' 候选文件或摘要已变化')
    streams = media_info(path)['streams']
    video = next((s for s in streams if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic')), None)
    if video is None:
        raise ValueError(sid + ' 缺少动态视频轨')
    audio = next((s for s in streams if s['codec_type']=='audio'),None)
    return _stream_seconds(video), _stream_seconds(audio) if audio else 0


def _frame(value, fps, sid):
    seconds = number(value)
    if not 0 <= seconds <= 86400 or abs(seconds*fps-round(seconds*fps)) > .001:
        raise ValueError(sid + ' 选剪入出点需按输出帧率对齐，请用帧号除以 fps')
    return round(seconds*fps)


def _inside(row, a, b, label, keys=('start','end')):
    if not isinstance(row,dict) or not a <= number(row.get(keys[0])) < number(row.get(keys[1])) <= b + 1e-7:
        raise ValueError(label + ' 超出原片保留区间，禁止截断')


def protect_dialogue(shot, start, end, audio_end, lines=None, *, measured=False):
    script = shot.get('dialogue') or []
    if not isinstance(script,list) or (lines is not None and (not isinstance(lines,list) or len(lines)!=len(script))):
        raise ValueError(shot['id'] + ' 逐句实听窗口必须对应原台词')
    for n, line in enumerate(script):
        label = f"{shot['id']} 第 {n+1} 句对白"
        if not measured or lines is None:
            _inside(line, start, min(end,audio_end), label, ('at','until'))
        if lines is not None:
            _inside(lines[n], start, min(end,audio_end), label + ' 实听窗口')


def _protect_actions(shot, start, end):
    execution = shot.get('execution')
    cues = execution.get('cues') if isinstance(execution,dict) else None
    if not isinstance(cues,list):
        raise ValueError(shot['id'] + ' 缺少动作排演，无法核实切点')
    for index, cue in enumerate(cues,1):
        _inside(cue,start,end,f"{shot['id']} 第 {index} 个排演动作",('at','until'))


def _apply(shot, item, row, p, video_end, audio_end, flexible=False):
    sid, fps = shot['id'], p['fps']
    first, last = (_frame(row.get(k), fps, sid) for k in ('in','out'))
    start, end = first/fps, last/fps
    if first >= last or end > video_end + 1e-6:
        raise ValueError(sid + ' 选剪窗口越界，精确选剪不补帧')
    if p.get('api_seconds') is not None:
        if end > shot['seconds'] or (not flexible and last-first != shot_frames(shot, fps)):
            raise ValueError(sid + ' 选剪必须保留登记时长和逐镜帧数，出点不得超过原片')
    if row.get('source_sha256') != item['sha256']:
        raise ValueError(sid + ' 选剪清单与候选文件摘要不一致')
    if not isinstance(row.get('reason'),str) or not row['reason'].strip():
        raise ValueError(sid + ' 缺少选片与切点理由')
    keep = row.get('keep')
    if not isinstance(keep,list) or not keep:
        raise ValueError(sid + ' 请标出需要保留的动作、反应或画面信息')
    for span in keep:
        _inside(span, start, end, sid + ' 关键动作或反应')
        if not isinstance(span.get('action'),str) or not span['action'].strip():
            raise ValueError(sid + ' 请说明要保留的动作、反应或画面信息')
    if p['audio_mode']=='native':
        a = _frame(row['audio_in'], fps, sid)/fps if flexible and 'audio_in' in row else start
        b = a + (last-first)/fps
        if a != start and (b > audio_end+1e-6 or b > shot['seconds']+1e-6):
            raise ValueError(sid + ' 声音出点超出原片')
        protect_dialogue(shot, a, b, audio_end, row.get('lines'), measured=flexible)
    else:
        if row.get('lines') is not None:
            raise ValueError(sid + ' 非原声项目不能套用原片对白窗口')
        if p['audio_mode'] not in ('external','narration'):
            raise ValueError(sid + ' 缺少有效声音路线')
        if (start != shot.get('edit',{}).get('in',0)
                or last-first != shot_frames(shot, fps)):
            raise ValueError(sid + ' 改变切点需先重新对齐旁白、字幕或外部混音')
    return start, last-first


def plan(root,p,data,tasks,decisions=None):
    """Compile a read-only timeline. Explicit decisions fail closed, rough probes list gaps."""
    shots, fps = data['shots'], number(p['fps'])
    if not 0 < fps <= 1000 or not shots or len({s['id'] for s in shots})!=len(shots):
        raise ValueError('帧率无效或原分镜缺失、重复')
    validate_api_timeline(p, shots)
    precise = decisions is not None
    flexible = precise and decisions.get('version') == 2
    if flexible and p.get('audio_mode') != 'native':
        raise ValueError('按实拍调时只适用于原声项目')
    if precise:
        rows = decisions.get('clips')
        if (type(decisions.get('version')) is not int or decisions['version'] not in (1,2) or not isinstance(rows,list)
                or not all(isinstance(r,dict) for r in rows)
                or [r.get('shot') for r in rows]!=[s['id'] for s in shots]):
            raise ValueError('选剪清单必须为 version 1 或 2，完整覆盖原分镜顺序')
    result = []
    cursor = 0
    for i,shot in enumerate(shots):
        sid = shot['id']
        row = rows[i] if precise else {}
        candidates = [t for t in tasks if t.get('shot_id')==sid and t.get('id')]
        issues = []
        if precise:
            matches = [t for t in tasks if t.get('id')==row.get('take')]
            if not row.get('take') or len(matches)!=1 or matches[0] not in candidates:
                raise ValueError(sid + ' 指定候选不存在、重复或不属于本镜')
            candidates = matches
        start = number(shot.get('edit',{}).get('in',0))
        frames = shot_frames(shot, fps)
        used = None
        for item in reversed(candidates):
            try:
                video_end, audio_end = _source(root, item, sid)
                if not precise and p.get('api_seconds') is not None and start + frames/fps > video_end + 1e-6:
                    raise ValueError(sid + ' 原片不足，不能补帧')
                if not precise and start>=video_end:
                    raise ValueError(sid + ' 入点超出原片')
            except (ValueError,OSError,KeyError,TypeError) as exc:
                if precise:
                    raise
                issues.append(str(exc))
                continue
            used = item
            break
        if not used:
            issues.append(sid + ' 无可验证原片，粗剪需占位')
        else:
            try:
                current = inputs(root,p,shot)
            except (OSError,KeyError,ValueError,TypeError,StopIteration):
                current = None
            if not current or used.get('fingerprint') != current:
                if precise:
                    raise ValueError(sid + ' 原片与当前创作输入不匹配')
                issues.append(sid + ' 原片版本需核实')
            if precise:
                start,frames = _apply(shot,used,row,p,video_end,audio_end,flexible)
            else:
                if start + frames/fps > video_end + 1e-6:
                    issues.append(sid + ' 原片不足，粗剪可能补帧')
                if p['audio_mode']=='native':
                    try:
                        protect_dialogue(shot,start,start+frames/fps,audio_end)
                    except ValueError as exc:
                        issues.append(str(exc))
        # A source edit protects the actual action in keep, not its rehearsal time.
        if not flexible and (p.get('creative_version') == 2 or (p.get('api_seconds') is not None and shot.get('execution', {}).get('cues'))):
            try:
                _protect_actions(shot,start,start+frames/fps)
            except ValueError as exc:
                if precise:
                    raise
                issues.append(str(exc))
        if shot.get('dialogue') and row.get('lines') is None:
            issues.append(sid + ' 缺少逐句实听窗口，不能判定字头、字尾或口型')
        picture = picture_events(shot, fps, start=start, frames=frames)
        result.append({'shot':sid,'take':used['id'] if used else None,'source_sha256':used['sha256'] if used else None,
                       **({'picture_frames':picture} if picture else {}),
                       'in':start,'out':start+frames/fps,'frame_count':frames,'start':cursor/fps,'end':(cursor+frames)/fps,
                       'source_duration':video_end if used else None,'issues':issues,
                       'dialogue':[{'at':line.get('at'),'until':line.get('until')} for line in shot.get('dialogue') or []],
                       **({k:row[k] for k in ('audio_in','title') if k in row} if flexible else {}),
                       **{k:row[k] for k in ('reason','keep','lines') if k in row}})
        cursor += frames
    target = p.get('target_seconds')
    difference = cursor - round(number(target)*fps) if target is not None else None
    if flexible and difference not in (None, 0):
        raise ValueError(f'按实拍调时后全片相差 {difference} 帧，请从留白调整到目标片长')
    return {**callback_snapshot(root, p, data), **music.sound_plan(root, p, shots, result), 'cut_mode':'source_decisions' if precise else 'rough','qc':'pending','fps':fps,'clips':result,
            'audio_mode':p['audio_mode'],'target_seconds':target,'target_delta_frames':difference,
            'cuts':[{'from_shot':a['shot'],'to_shot':b['shot'],'time':b['start'],
                     'source_out':a['out'],'source_in':b['in']} for a,b in zip(result,result[1:])],
            'timeline_duration':cursor/fps, 'cut_decisions_sha256':signature(decisions) if precise else None}


def callback_snapshot(root, project, data):
    """Freeze planned pairs with this export. Incomplete previews may still be rendered."""
    if project.get('film_review') != 1 or not (root/'creative.json').is_file():
        return {}
    from common import read
    from quality import _screen_plan
    try:
        if any((root/name).is_symlink() for name in ('creative.json', 'script.md')):
            raise ValueError
        if not read(root/'creative.json').get('story', {}).get('callbacks'):
            return {}
        # Only the managed, validated projection may interpret renumbered beats.
        # An isolated preview with old shot numbers cannot recover it by guessing.
        pairs = _screen_plan(root, project, data, complete=True)['callbacks']
        return {'callback_plan': pairs}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError):
        return {'callback_plan': None}
