"""Optional local music and sound bridges. All times refer to the cut, never to a take."""
from common import local, media_info
from timing import number


def score_status(project, score):
    """Describe the separate score input on this cut. Do not infer audibility."""
    bgm = project.get('bgm')
    if not bgm:
        return 'external' if project.get('audio_mode') == 'external' else 'none'
    if float(bgm.get('gain', .12)) == 0:
        return 'muted'
    if score.get('music_plan') == []:
        return 'outside'
    return 'mixed'


def plan(root, project, clips, selected=None):
    """Resolve against full picture first, then intersect a local selection."""
    bgm = project.get('bgm') or {}
    if 'cues' not in bgm:
        return {}
    cues = bgm['cues']
    if not isinstance(cues, list) or not cues:
        raise ValueError('BGM cues 应为非空列表，整片无音乐请用 bgm=null')
    if not 0 <= number(bgm.get('gain', .12)) <= 1:
        raise ValueError('BGM gain 需为 0–1')
    return {'music_plan': _parts(root, bgm['file'], cues, project['fps'], clips, selected)}


def _parts(root, file, cues, fps, clips, selected):
    info = media_info(local(root, file))
    audio = next((s for s in info['streams'] if s['codec_type'] == 'audio'), {})
    available = number(float(audio.get('duration') or 0))
    if available <= 0:
        raise ValueError('无法核实音轨长度，请使用有明确时长的本地音频')
    bounds, spans = {}, []
    frame = 0
    for clip in clips:
        sid = clip['shot']
        a, b = frame / fps, (frame + clip['frame_count']) / fps
        frame += clip['frame_count']
        bounds[sid] = a, clip['frame_count'] / fps
        if selected is None or sid in selected:
            if spans and spans[-1][1] == a:
                spans[-1][1] = b
            else:
                spans.append([a, b])
    parts = []
    previous = 0
    for cue in cues:
        if (not isinstance(cue, dict) or set(cue) - {'shot','at','duration','offset','fade_in','fade_out'}
                or not isinstance(cue.get('shot'), str) or cue['shot'] not in bounds):
            raise ValueError('BGM cue 的字段或镜号无效')
        sid = cue['shot']
        base, shot_length = bounds[sid]
        at, length, offset, up, down = (number(cue.get(k, 0)) for k in
                                       ('at','duration','offset','fade_in','fade_out'))
        start, end = base + at, base + at + length
        if (not 0 <= at < shot_length or length <= 0 or start < previous-1e-8 or end > frame/fps+1e-8
                or min(offset, up, down) < 0 or offset+length > available+1e-8 or up+down > length+1e-8):
            raise ValueError(sid + ' 声音越界、淡化过长或未按顺序错开，核对剪后镜长和音源')
        previous = end
        cursor = 0
        for a, b in spans:
            lo, hi = max(a, start), min(b, end)
            if hi-lo > 1e-8:
                parts.append(dict(shot=sid, start=cursor+lo-a, duration=hi-lo, skip=lo-start,
                                  offset=offset, length=length, fade_in=up, fade_out=down))
            cursor += b-a
    return parts


def sound_plan(root, project, shots, clips, selected=None):
    """Resolve opted-in SFX against picture, including tails from unselected shots."""
    clips = list(clips)
    score = plan(root, project, clips, selected)
    bridges = []
    for shot in shots:
        for cue in shot.get('sfx', []):
            if 'bridge_seconds' not in cue:
                continue
            sid = shot['id']
            if project.get('audio_mode') == 'external':
                raise ValueError(sid + ' 外部混音请在 mix.wav 内完成跨镜声')
            gain = number(cue.get('gain', .6))
            file = cue.get('file')
            if not isinstance(file, str) or not file or not 0 <= gain <= 2 or 'at' not in cue:
                raise ValueError(sid + ' 跨镜声需本地音源、起点和 0–2 的音量')
            spec = {k: cue[k] for k in ('at','offset','fade_in','fade_out') if k in cue}
            spec.update(shot=sid, duration=cue['bridge_seconds'])
            for part in _parts(root, file, [spec], project['fps'], clips, selected):
                bridges.append(dict(part, file=file, gain=gain))
    if bridges:
        score['bridge_plan'] = sorted(bridges, key=lambda p: p['start'])
    return score


def _chain(part, index):
    start, length = part['offset'], part['length']
    up, down = part['fade_in'], part['fade_out']
    chain = f'[{index}:a:0]aresample=48000,asetpts=PTS-STARTPTS,atrim=start={start:.9f}:duration={length:.9f},asetpts=PTS-STARTPTS'
    if up:
        chain += f',afade=t=in:d={up:.9f}'
    if down:
        chain += f',afade=t=out:st={max(0,length-down):.9f}:d={down:.9f}'
    chain += f",atrim=start={part['skip']:.9f}:duration={part['duration']:.9f},asetpts=PTS-STARTPTS"
    return chain + f",adelay={round(part['start']*48000)}S:all=1"


def bridge_graph(parts, first):
    """Mix once after picture assembly. Keep the main track's duration."""
    if not parts:
        return '', '[0:a]'
    filters = []
    inputs = '[0:a]'
    for i, part in enumerate(parts):
        filters.append(_chain(part, first+i) + f",volume={part['gain']}[fx{i}]")
        inputs += f'[fx{i}]'
    filters.append(inputs + f'amix=inputs={len(parts)+1}:duration=first:normalize=0[with_fx]')
    return ';'.join(filters) + ';', '[with_fx]'


def graph(parts, total, gain):
    """Fade before taking excerpts so previewing the middle never restarts a cue."""
    filters = [f'anullsrc=r=48000:cl=stereo:d={total:.9f}[bed]']
    inputs = '[bed]'
    for i, part in enumerate(parts):
        filters.append(_chain(part, 1) + f'[m{i}]')
        inputs += f'[m{i}]'
    filters.append(inputs + f'amix=inputs={len(parts)+1}:duration=first:normalize=0,volume={gain}[music]')
    return ';'.join(filters) + ';'


def speech_windows(shots, manifest):
    """Stay down across a breath, without letting a door slam duck the score."""
    from captions import dialogue_events
    windows = []
    for start, end in sorted(dialogue_events(shots, manifest, None, speech_only=True)):
        if windows and start - windows[-1][1] <= .40:
            windows[-1][1] = max(windows[-1][1], end)
        else:
            windows.append([start, end])
    return windows


def duck(windows):
    """A short lead and a gentler release on the post-cut clock. Ramps never overlap."""
    if not windows:
        return '[music]anull[duck];'
    ramps = [f'clip(min(1+(t-{a:.6f})/0.10,1+({b:.6f}-t)/0.30),0,1)' for a,b in windows]
    return "[music]volume='1-0.65*(" + '+'.join(ramps) + ")':eval=frame[duck];"
