"""Plan or render a local cut from existing native-dialogue, narrated or mixed takes."""
import argparse
from copy import deepcopy
import json
import re
from pathlib import Path
import shutil
import tempfile
from common import (read, save, load, inputs, managed_database, preflight, lock, local, probe,
                    file_hash, binary, run, stamp, audio_duration)
from speech import checked_speech, read_words
from timing import voice_segments, timeline_errors, shot_frames, sync_timeline, validate_api_timeline, picture_events
from graphics import compile_graphics
import source_cut
import music


def frame_count(path):
    # The intermediate H.264 files and copied MP4s store one picture per packet.
    raw = run([binary('ffprobe'), '-v', 'error', '-count_packets', '-select_streams', 'v:0',
               '-show_entries', 'stream=nb_read_packets', '-of', 'json', str(path)])
    count = int(json.loads(raw)['streams'][0]['nb_read_packets'])
    if count < 1:
        raise ValueError('剪辑产物没有视频帧')
    return count


def preview_source(root, tasks, shot_id, required, start, duration, ff, *, require_full=False):
    """Ordinary previews fall back. An explicit sequence never changes the requested take."""
    failures = set()
    candidates = [item for item in tasks if item.get('id') == required] if required else reversed(tasks)
    if required and len(candidates) != 1:
        raise ValueError(shot_id + ' 指定候选不存在或不唯一')
    for item in candidates:
        if (item.get('shot_id') != shot_id or item.get('status') not in ('downloaded', 'approved')
                or not item.get('id') or not item.get('file') or not item.get('sha256')):
            continue
        try:
            path = local(root, item['file'])
            if not path.is_file() or file_hash(path) != item['sha256']:
                continue
            meta = probe(path)
            if require_full and start + duration > meta['duration'] + 1e-6:
                failures.add('short_source')
                continue
            if meta['duration'] <= start:
                continue
            run([ff, '-v', 'error', '-nostdin', '-xerror', '-ss', str(start),
                 '-i', str(path), '-t', str(duration), '-map', '0:v:0', '-map', '0:a:0?', '-f', 'null', '-'])
        except (ValueError, OSError, KeyError, TypeError):
            failures.add('decode_failure')
            continue
        return item, path, meta, failures
    if required:
        if 'short_source' in failures:
            raise ValueError(shot_id + ' 指定候选不可用，原片时长不足，禁止补帧')
        raise ValueError(shot_id + ' 指定候选不可用，未改选其他版本')
    return None, None, None, failures


def render_selection(root, p, data, sequence, preview_job_id):
    """Render only the pinned takes in film order. The caller holds the project lock."""
    if not sequence or not isinstance(preview_job_id, str) or not re.fullmatch(r'j[0-9a-f]{32}', preview_job_id):
        raise ValueError('局部剪辑需要选定镜头和唯一预览任务编号')
    picks = {}
    for row in sequence:
        if (not isinstance(row, dict)
                or not all(isinstance(row.get(k), str) and row[k] for k in ('shot', 'take', 'source_sha256'))
                or not re.fullmatch(r'[0-9a-f]{64}', row['source_sha256']) or row['shot'] in picks):
            raise ValueError('局部剪辑的镜头、原片或摘要无效，不能重复选镜')
        picks[row['shot']] = dict(row)
    selected = []
    cursor = 0
    for shot in data['shots']:
        pick = picks.get(shot['id'])
        if pick:
            selected.append(dict(shot, selected_take=pick['take']))
            pick['mix_start'] = cursor / p['fps']
        if p['audio_mode'] == 'external':
            # The full mix follows the actual rendered frames, not unrounded edit spans.
            cursor += shot_frames(shot, p['fps'])
    ids = list(picks)
    if not ids or [s['id'] for s in selected] != ids:
        raise ValueError('局部剪辑镜头缺失或顺序与原片不符')
    subset = deepcopy(dict(data, shots=selected))
    project = deepcopy(p)
    project['target_seconds'] = sync_timeline(subset)
    return render(root, project, subset, preview=True, preflight_shots=ids,
                  preview_job_id=preview_job_id, selection=picks, full_board=data['shots'])


def _mix_selection(selection, clips, mix):
    """Map each clip to its original range in the full external soundtrack."""
    available = audio_duration(mix)
    count = len(clips)
    graph = [f'[1:a]asplit={count}' + ''.join(f'[s{i}]' for i in range(count))]
    for i, clip in enumerate(clips):
        start = selection[clip['shot']]['mix_start']
        duration = clip['duration']
        if start + duration > available + 1e-6:
            raise ValueError(clip['shot'] + ' 原混音未覆盖选中片段')
        graph.append(f'[s{i}]atrim=start={start:.9f}:duration={duration:.9f},asetpts=PTS-STARTPTS[a{i}]')
    graph.append(''.join(f'[a{i}]' for i in range(count)) + f'concat=n={count}:v=0:a=1[cut]')
    return ['-filter_complex', ';'.join(graph), '-map', '[cut]']


def render(root, p, data, preview=False, burn=True, preflight_shots=None, preview_job_id=None, decisions=None,
           *, selection=None, full_board=None):
    if selection is not None and (not preview or not preview_job_id or list(selection) != preflight_shots):
        raise ValueError('选段仅限指定镜头的本地预览')
    if decisions is not None and (not preview or preflight_shots is not None):
        raise ValueError('选剪决定仅用于单独试剪，不可替代正式验收或指定序列')
    if preview_job_id is not None and (not preview or not re.fullmatch(r'j[0-9a-f]{32}', preview_job_id)):
        raise ValueError('剪辑任务编号仅适用于本地预览')
    if not preview and preflight_shots is not None:
        raise ValueError('正式导出必须完成全片预审，不能使用局部范围')
    validate_api_timeline(p, data['shots'])
    if timeline_errors(data):
        raise ValueError('; '.join(timeline_errors(data)))
    from auto_flow import enabled as auto_enabled
    auto_preview = preview and auto_enabled(p)
    if not auto_preview:
        preflight(root, p, data, shot_ids=preflight_shots)
    from review import post_inputs
    # A provisional preview deliberately permits missing/stale inputs, so it is never a final review fingerprint.
    input_snapshot = None if auto_preview else post_inputs(root,p,data)
    tasks = read(root / 'tasks.json')['takes']
    plan = source_cut.plan(root,p,data,tasks,decisions) if decisions is not None else None
    callbacks = source_cut.callback_snapshot(root, p, data)
    ff = binary('ffmpeg')
    fps = p['fps']
    shots = data['shots']
    cached = {}
    adjusted = {}
    if (auto_preview and not plan and preflight_shots is None and p.get('api_seconds')
            and p.get('continuous_takes') == 1 and p['audio_mode'] == 'native' and len(shots) > 1):
        # Resolve precisely the sources the normal preview would use, once.
        counts = [shot_frames(s, fps) for s in shots]
        for s, count in zip(shots, counts):
            cached[s['id']] = preview_source(root, tasks, s['id'], None, s.get('edit', {}).get('in', 0),
                                             count/fps, ff, require_full=True)
        if all(c[0] for c in cached.values()):
            from dialogue_edit import balance
            sources = [(path, meta) for _, path, meta, _ in cached.values()]
            fitted = balance(ff, shots, sources, counts, fps, round(p['target_seconds']*fps))
            if fitted != counts:
                adjusted = {s['id']: n for s, n in zip(shots, fitted)}
    if selection is not None and not full_board and ('cues' in (p.get('bgm') or {}) or
            any('bridge_seconds' in c for shot in data['shots'] for c in shot.get('sfx', []))):
        raise ValueError('局部声音需按完整分镜定位')
    if plan is not None:
        score = {k: plan[k] for k in ('music_plan','bridge_plan') if k in plan}
    else:
        def sound(lengths):
            board = full_board or shots
            timing = (dict(shot=s['id'], frame_count=lengths.get(s['id'], shot_frames(s, fps))) for s in board)
            return music.sound_plan(root, p, board, timing, selection)
        try:
            score = sound(adjusted)
        except ValueError:
            if not adjusted:
                raise
            adjusted = {}  # Keep an authored cue if it would fall off the new edit.
            score = sound(adjusted)
    if not preview:
        for s in data['shots']:
            t = next((t for t in tasks if t['id'] == s.get('selected_take')), None)
            if not t or t['status'] != 'approved':
                raise ValueError(s['id'] + ' 缺少当前版本的已审查素材')
        from workflow import require_delivery
        require_delivery(root, p, data)
    manifest = []
    tag = ('preview-' if preview else 'final-') + (preview_job_id or stamp())
    out = root / 'outputs' / (tag + '.mp4')
    if out.parent.resolve() != root.resolve() / 'outputs':
        raise ValueError('输出目录异常')
    for item in (out, out.with_suffix('.json'), out.with_suffix('.part.mp4'), out.with_suffix('.json.tmp'),
                 out.with_suffix('.ass'), out.with_suffix('.srt')):
        if item.exists() or item.is_symlink():
            raise ValueError('该剪辑任务已有输出，禁止覆盖')
    w, h = p['width'], p['height']
    # A workbench created at 720p may switch its video model after the pilot.
    # Keep its source fingerprint and custom output sizes intact.
    display = p
    if (managed_database(root) and (w, h) in ((1280, 720), (720, 1280), (720, 720))
            and (root/'provider.json').is_file() and read(root/'provider.json').get('resolution')=='1080p'):
        w, h = w*3//2, h*3//2
        options = dict(p.get('subtitles') or {})
        options['font_size'] = round(options.get('font_size', 38)*1.5)
        display = dict(p, width=w, height=h, subtitles=options)
    narration = p['audio_mode'] == 'narration'
    with tempfile.TemporaryDirectory(prefix='edit-', dir=root) as temp:
        temp = Path(temp)
        for i, s in enumerate(data['shots']):
            t = next((t for t in tasks if t['id'] == s.get('selected_take')), None)
            pick = selection[s['id']] if selection is not None else None
            if pick and (not t or t['id'] != pick['take'] or t.get('shot_id') != s['id']
                         or t.get('status') not in ('downloaded', 'approved')
                         or t.get('sha256') != pick['source_sha256']
                         or sum(item['id'] == t['id'] for item in tasks) != 1):
                raise ValueError(s['id'] + ' 指定原片缺失、不唯一或摘要已变化')
            start = float(s.get('edit', {}).get('in', 0))
            frames = adjusted.get(s['id'], shot_frames(s, fps))
            decision = plan['clips'][i] if plan else None
            if decision:
                start, frames = decision['in'], decision['frame_count']
                t = next(t for t in tasks if t['id'] == decision['take'])
            duration = frames / fps
            end = start + duration
            failures = set()
            if auto_preview:
                explicit = s['id'] in (preflight_shots or ())
                required = decision['take'] if decision else (s.get('selected_take') if explicit else None)
                if explicit and not required:
                    raise ValueError(s['id'] + ' 缺少明确指定的候选')
                t, source, candidate_meta, failures = cached.get(s['id']) or preview_source(
                    root, tasks, s['id'], required, start, duration, ff,
                    require_full=bool(pick) or p.get('api_seconds') is not None)
                valid = bool(t)
            else:
                if preview and t is None:
                    t = next((t for t in reversed(tasks) if t['shot_id'] == s['id'] and t.get('file')), None)
                valid = bool(t and t['fingerprint'] == inputs(root, p, s))
                if valid:
                    source = local(root, t['file'])
                    valid = source.is_file() and file_hash(source) == t['sha256']
            required_clip = decision or pick
            if required_clip and (not valid or t['id'] != required_clip['take']
                                  or t['sha256'] != required_clip['source_sha256']):
                raise ValueError(s['id'] + ' 选剪原片不可用，禁止回退或生成占位')
            if not preview and (not valid or t['status'] != 'approved'):
                raise ValueError(s['id'] + ' 缺少当前版本的已审查素材')
            command = [ff, '-v', 'error', '-nostdin', '-y']
            risks, padding = [], []
            placeholder_kind = None
            preview_issues = []
            if 'short_source' in failures:
                preview_issues.append('原片短于剪入窗口，预览沿用上一版' if valid else '原片短于剪入窗口，预览使用占位画面')
            if 'decode_failure' in failures:
                risks.append('decode_failure')
                preview_issues.append('较新视频解码失败，预览沿用上一版' if valid else '视频解码失败，预览使用占位画面')
            video_padding = 0
            if valid:
                if auto_preview:
                    try:
                        if t.get('fingerprint') != inputs(root,p,s):
                            risks.append('stale_input')
                            preview_issues.append('素材不属于当前输入版本')
                    except (OSError, ValueError, KeyError):
                        risks.append('unverified_input')
                        preview_issues.append('无法核实素材输入版本')
                meta = candidate_meta if auto_preview else probe(source)
                if (required_clip or p.get('api_seconds') is not None) and end > meta['duration'] + 1e-6:
                    raise ValueError(s['id'] + ' 选剪原片时长不足，禁止补帧')
                if end > meta['duration'] + .02:
                    if not auto_preview or start >= meta['duration']:
                        raise ValueError(s['id'] + ' 素材短于计划或入出点越界，请重排并重算时间轴，不自动缩短')
                    video_padding = end - meta['duration']
                    risks.append('padded')
                    padding.append({'start': round(meta['duration'] - start, 6), 'end': duration})
                    preview_issues.append('视频短于计划，预览以末帧占位补足')
                command += ['-ss', str(start), '-i', str(source)]
                if p['audio_mode'] == 'native' and s.get('dialogue') and not meta['audio'] and not auto_preview:
                    raise ValueError(s['id'] + ' 原生对白素材没有音轨，禁止静音导出')
                native_audio = meta['audio'] and p['audio_mode'] == 'native'
                if p.get('creative_version') == 2 and p['audio_mode']=='native' and not decision:
                    try:
                        source_cut.protect_dialogue(s, start, end, meta['duration'] if native_audio else 0)
                    except ValueError as exc:
                        if not auto_preview:
                            raise
                        risks.append('dialogue_window')
                        preview_issues.append(str(exc))
                if auto_preview and p['audio_mode'] == 'native' and s.get('dialogue') and not meta['audio']:
                    risks.append('missing_audio')
                    preview_issues.append('对白镜头没有原声音轨')
            else:
                native_audio = False
                risks.append('placeholder')
                frame = None
                if auto_preview and s.get('first_frame'):
                    try: frame = local(root, s['first_frame'])
                    except ValueError: preview_issues.append('首帧路径无效')
                if frame and frame.is_file():
                    placeholder_kind = 'first_frame'
                    command += ['-loop', '1', '-framerate', str(fps), '-i', str(frame)]
                else:
                    placeholder_kind = 'missing' if auto_preview else 'legacy_color'
                    command += ['-f', 'lavfi', '-i', f'color=c=0x24281f:s={w}x{h}:r={fps}:d={duration}']
            filters = []
            next_input = 1
            dialogue_edit = {}
            audio_start = (decision or {}).get('audio_in', start)
            if narration and s.get('narration'):
                speech = checked_speech(root, p, s, require_fit=False)
                segments = voice_segments(p, s, read_words(root, speech), speech['duration'], duration)
                command += ['-i', str(local(root, speech['file']))]
                if len(segments) == 1:
                    sources = ['1:a']
                else:
                    sources = [f'part{j}' for j in range(len(segments))]
                    filters.append('[1:a]asplit=' + str(len(segments)) + ''.join('['+label+']' for label in sources))
                labels = []
                for j, (source_label, segment) in enumerate(zip(sources, segments)):
                    label = f'voice{j}'
                    filters.append(f"[{source_label}]atrim=start={segment['source_start']}:end={segment['source_end']},asetpts=PTS-STARTPTS,adelay={round(segment['at']*1000)}:all=1,apad=whole_dur={duration}[{label}]")
                    labels.append('['+label+']')
                filters.append(''.join(labels) + f'amix=inputs={len(labels)}:duration=longest:normalize=0[voice]')
                next_input = 2
            elif native_audio:
                track = 0
                if audio_start != start:
                    # Split edit for voice-over on a cutaway, same verified source.
                    command += ['-ss', str(audio_start), '-i', str(source)]
                    track, next_input = 1, 2
                if p.get('dialogue_edit') == 1 and not video_padding:
                    from dialogue_edit import analyse
                    dialogue_edit = analyse(ff, source, audio_start, duration, s.get('dialogue'),
                                            (decision or {}).get('lines'))
                gain = dialogue_edit.get('gain_db', 0)
                adjust = f'volume={gain}dB,' if gain else ''
                # A local pickup can replace one bad interval without muting
                # the rest of the native take or asking the provider for a retake.
                for cue in s.get('sfx', []):
                    if 'replace_seconds' in cue and 'bridge_seconds' not in cue:
                        a = float(cue['at'])
                        b = a + float(cue['replace_seconds'])
                        if not 0 <= a < b <= duration + 1e-6:
                            raise ValueError(s['id'] + ' 替换声音区间超出剪入时长')
                        adjust += f"volume=0:enable='between(t,{a},{b})',"
                filters.append(f'[{track}:a]{adjust}apad,atrim=duration={duration}[voice]')
            else:
                command += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
                filters.append(f'[1:a]atrim=duration={duration}[voice]')
                next_input = 2
            audio_labels = ['[voice]']
            for j, cue in enumerate(s.get('sfx', [])):
                if 'bridge_seconds' in cue:
                    continue  # Mixed once on the assembled timeline.
                at = float(cue['at'])
                gain = float(cue.get('gain', .6))
                if not 0 <= at < duration or not 0 <= gain <= 2:
                    raise ValueError(s['id'] + ' SFX 时间或音量越界')
                command += ['-i', str(local(root, cue['file']))]
                filters.append(f'[{next_input}:a]adelay={round(at*1000)}:all=1,volume={gain}[sfx{j}]')
                audio_labels.append(f'[sfx{j}]')
                next_input += 1
            filters.append(''.join(audio_labels) + f'amix=inputs={len(audio_labels)}:duration=first:normalize=0,alimiter=limit=0.95[aout]')
            dest = temp / f'{i:04d}.mkv'
            vf = f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}'
            if valid and display is not p and w!=h:
                # Drop the provider's eight codec-alignment rows/columns before
                # fitting other aspect ratios. Never stretch the actor's face.
                pw, ph = (1920,1088) if w>h else (1088,1920)
                match = f'eq(iw,{pw})*eq(ih,{ph})'
                vf = f"crop='if({match},{w},iw)':'if({match},{h},ih)'," + vf
            if video_padding:
                vf += f',tpad=stop_mode=clone:stop_duration={video_padding}'
            # An intentional freeze is a picture edit on a complete source.
            # It cannot replace missing footage or change the sound or cut length.
            picture = picture_events(s, fps, start=start, frames=frames) if valid and not video_padding else {}
            if 'freeze_at' in picture:
                count = picture['freeze_at'] + 1
                vf += f',trim=end_frame={count},tpad=stop_mode=clone:stop={frames-count}'
            if placeholder_kind in ('first_frame', 'missing'):
                if not re.fullmatch(r'[A-Za-z0-9_-]+', s['id']):
                    raise ValueError('镜头 ID 不合法，不能绘制缺失提示')
                label = '视频缺失' if placeholder_kind == 'first_frame' else '素材缺失'
                preview_issues.append(label)
                vf += f",drawtext=font='PingFang SC':text='{s['id']}  {label}':fontcolor=white:box=1:boxcolor=black@0.6:fontsize={max(14,w//24)}:x=(w-text_w)/2:y=(h-text_h)/2"
            display_shot = s
            if decision and 'title' in decision:
                display_shot = dict(s, edit=dict(s.get('edit', {}), title=decision['title']))
            graphics_path = compile_graphics(display, display_shot, temp / f'graphics-{i:04d}.ass', duration)
            if graphics_path:
                vf += ',ass=' + graphics_path.name
            if 'black_at' in picture:
                vf += f",drawbox=color=black:t=fill:enable='gte(n,{picture['black_at']})'"
            command += ['-filter_complex', ';'.join(filters), '-map', '0:v:0', '-map', '[aout]',
                        '-t', str(duration), '-vf', vf,
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'fast',
                        '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2', str(dest)]
            run(command, cwd=temp)
            actual_frames = frame_count(dest)
            if actual_frames != frames:
                raise ValueError(f"{s['id']} 实际帧数 {actual_frames} 与剪辑计划 {frames} 不符")
            manifest.append({'shot': s['id'], 'take': t['id'] if valid else None,
                             'source_path': str(source.relative_to(root.resolve())) if valid else None,
                             'source_sha256': t['sha256'] if valid else None, 'frame_count': actual_frames,
                             'input_fingerprint': t.get('fingerprint') if valid else None,
                             'out': end if valid else duration, 'padding': padding, 'risks': risks,
                             'in': start if valid else 0, 'duration': duration, 'placeholder': not valid,
                             'placeholder_kind': placeholder_kind, 'issues': preview_issues,
                             'review': 'uninspected' if auto_preview else None,
                             **({'picture_frames':picture} if picture else {}),
                             **({'audio_in':audio_start} if audio_start != start else {}),
                             **({'title':display_shot['edit']['title']} if display_shot.get('edit', {}).get('title') else {}),
                             **({'dialogue_edit':dialogue_edit} if dialogue_edit else {}),
                             **({'decision': {k:decision[k] for k in ('keep','reason','lines') if k in decision}}
                                if decision else {})})
        listing = temp / 'concat.txt'
        listing.write_text(''.join(f"file '{i:04d}.mkv'\n" for i in range(len(manifest))))
        joined = temp / 'joined.mp4'
        run([ff, '-v', 'error', '-nostdin', '-y', '-f', 'concat', '-safe', '1', '-i', str(listing),
             '-c:v', 'copy', '-c:a', 'aac', '-ar', '48000', str(joined)])
        total = sum(c['duration'] for c in manifest)
        if p['audio_mode'] == 'external':
            mix = local(root, 'audio/mix.wav')
            if not mix.is_file() or (selection is None and audio_duration(mix) + .02 < total):
                raise ValueError('external 路线需要覆盖全片的 audio/mix.wav')
            audio = _mix_selection(selection, manifest, mix) if selection is not None else ['-map', '1:a']
            mixed = temp / 'mixed.mp4'
            run([ff, '-v', 'error', '-nostdin', '-y', '-i', str(joined), '-i', str(mix),
                 '-map', '0:v', *audio, '-c:v', 'copy', '-c:a', 'aac', '-t', str(total), str(mixed)])
            joined = mixed
        bgm = p.get('bgm')
        bridges = score.get('bridge_plan', [])
        if bgm or bridges:
            mixed = temp / 'bgm.mp4'
            sources = []
            graph, main = music.bridge_graph(bridges, 2 if bgm else 1)
            if bgm:
                gain = float(bgm.get('gain', .12))
                if not 0 <= gain <= 1:
                    raise ValueError('BGM gain 需为 0–1')
                if 'music_plan' in score:
                    graph += music.graph(score['music_plan'], total, gain)
                else:
                    sources += ['-stream_loop', '-1']
                    graph += f'[1:a]volume={gain},atrim=duration={total},asetpts=PTS-STARTPTS[music];'
                sources += ['-i', str(local(root, bgm['file']))]
                if p.get('studio_direction') == 1 and p['audio_mode'] == 'native':
                    windows = music.speech_windows(data['shots'], manifest)
                    graph += music.duck(windows)
                    main += '[duck]amix=inputs=2:duration=first:normalize=0,'
                else:
                    graph += (main + 'asplit=2[main][control];'
                              '[music][control]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=250[duck];')
                    main = '[main][duck]amix=inputs=2:duration=first:normalize=0,'
            for part in bridges:
                sources += ['-i', str(local(root, part['file']))]
            latency = ':latency=1' if score else ''
            graph += main + f'alimiter=limit=0.95{latency}[aout]'
            run([ff, '-v', 'error', '-nostdin', '-y', '-i', str(joined), *sources, '-filter_complex', graph,
                 '-map', '0:v', '-map', '[aout]', '-c:v', 'copy', '-c:a', 'aac', '-t', str(total), str(mixed)])
            joined = mixed
        subtitle_state = 'not_generated'
        if narration or (p['audio_mode']=='native' and any(s.get('dialogue') for s in data['shots'])):
            from captions import make_subtitles
            ass, srt = make_subtitles(root, display, data['shots'], manifest, out.with_suffix(''))
            if ass is not None:
                subtitle_state = 'sidecar_ass_srt'
            if ass is not None and burn and p.get('subtitles', {}).get('burn', True):
                shutil.copyfile(ass, temp / 'captions.ass')
                rendered = temp / 'subtitled.mp4'
                run([ff, '-v', 'error', '-nostdin', '-y', '-i', str(joined), '-vf', 'ass=captions.ass',
                     '-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-pix_fmt', 'yuv420p', '-c:a', 'copy',
                     '-movflags', '+faststart', str(rendered)], cwd=temp)
                joined = rendered
                subtitle_state = 'burned_ass_and_sidecars'
        pending = out.with_suffix('.part.mp4')
        shutil.copyfile(joined, pending)
        probe(pending)
        actual_total = frame_count(pending)
        if actual_total != sum(clip['frame_count'] for clip in manifest):
            raise ValueError('输出帧数与剪辑清单不一致')
        pending.replace(out)
    save(out.with_suffix('.json'), {**callbacks, **score, 'preview': preview, 'clips': manifest, 'timeline_duration': total,
         'score_status': music.score_status(p, score), 'manifest_version': 2, 'preview_job_id': preview_job_id, 'fps': fps,
         'frame_count': actual_total, 'output_sha256': file_hash(out),
         'duration': probe(out)['duration'], 'qc': 'pending', 'subtitles': subtitle_state,
         **({'cut_version':decisions['version']} if decisions else {'cut_version':2} if adjusted else {}),
         'cut_mode': 'source_decisions' if plan else ('rough' if auto_preview else 'sequence' if preview else 'final'),
         'cut_decisions_sha256': plan['cut_decisions_sha256'] if plan else None,
         'inputs_fingerprint': input_snapshot})
    print(str(out) + '\n导出完成，尚需全片视听检查')
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('project')
    a.add_argument('--preview', action='store_true')
    a.add_argument('--preview-job-id', help='工作台剪辑任务 ID，固定唯一输出，不覆盖旧预览')
    a.add_argument('--no-burn', action='store_true', help='仅导出 ASS/SRT，不烧录')
    a.add_argument('--plan-only', action='store_true', help='只读核对原片和入出点，输出 JSON，不渲染或改写项目')
    a.add_argument('--decisions', help='按源文件秒数指定选剪 JSON，- 表示标准输入')
    args = a.parse_args()
    decisions = source_cut.read_decisions(args.decisions)
    if args.plan_only:
        if args.preview or args.preview_job_id:
            raise ValueError('只读计划不能同时请求渲染')
        root = Path(args.project).resolve()
        result = source_cut.plan(root, read(root/'project.json'), read(root/'shots.json'),
                                 read(root/'tasks.json')['takes'], decisions)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return
    root = Path(args.project).resolve()
    with lock(root):
        _,p,data = load(root)
        render(root, p, data, args.preview, not args.no_burn, preview_job_id=args.preview_job_id,
               decisions=decisions)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, ImportError) as e:
        raise SystemExit(str(e))
