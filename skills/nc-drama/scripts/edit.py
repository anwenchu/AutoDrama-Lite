"""Render narration-first shorts: trim, voice, SFX, ducked BGM, ASS subtitles."""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile
from common import (read, save, load, inputs, preflight, lock, local, probe,
                    file_hash, binary, run, stamp, audio_duration)
from speech import checked_speech


def render(root, p, data, preview=False, burn=True):
    preflight(root, p, data)
    from review import post_inputs
    input_snapshot = post_inputs(root,p,data)
    tasks = read(root / 'tasks.json')['takes']
    manifest = []
    tag = ('preview-' if preview else 'final-') + stamp()
    out = root / 'outputs' / (tag + '.mp4')
    ff = binary('ffmpeg')
    w, h, fps = p['width'], p['height'], p['fps']
    narration = p['audio_mode'] == 'narration'
    with tempfile.TemporaryDirectory(prefix='edit-', dir=root) as temp:
        temp = Path(temp)
        for i, s in enumerate(data['shots']):
            t = next((t for t in tasks if t['id'] == s.get('selected_take')), None)
            if preview and t is None:
                t = next((t for t in reversed(tasks) if t['shot_id'] == s['id'] and t.get('file')), None)
            valid = bool(t and t['fingerprint'] == inputs(root, p, s))
            if valid:
                source = local(root, t['file'])
                valid = source.is_file() and file_hash(source) == t['sha256']
            if not preview and (not valid or t['status'] != 'approved'):
                raise ValueError(s['id'] + ' 缺少当前版本的已审查素材')
            command = [ff, '-v', 'error', '-nostdin', '-y']
            start = float(s.get('edit', {}).get('in', 0))
            if valid:
                meta = probe(source)
                end = s.get('edit', {}).get('out')
                # Default to planned shot length, avoiding unplanned tail padding from generated files.
                end = min(meta['duration'], start + s['seconds']) if end is None else float(end)
                if not 0 <= start < end <= meta['duration'] + .02:
                    raise ValueError(s['id'] + ' 入出点超出实际素材')
                duration = math.floor((end - start) * fps + .001) / fps
                command += ['-ss', str(start), '-i', str(source)]
                native_audio = meta['audio'] and p['audio_mode'] == 'native'
            else:
                duration, native_audio = s['seconds'], False
                command += ['-f', 'lavfi', '-i', f'color=c=magenta:s={w}x{h}:r={fps}:d={duration}']
            if duration <= 0:
                raise ValueError(s['id'] + ' 镜段不足一帧')
            filters = []
            next_input = 1
            if narration and s.get('narration'):
                speech = checked_speech(root, p, s)
                lead = float(p.get('tts', {}).get('lead_seconds', .2))
                if lead + speech['duration'] > duration + .02:
                    raise ValueError(s['id'] + ' 裁切后镜长不足以容纳完整旁白')
                command += ['-i', str(local(root, speech['file']))]
                filters.append(f'[1:a]adelay={round(lead*1000)}:all=1,apad,atrim=duration={duration}[voice]')
                next_input = 2
            elif native_audio:
                filters.append(f'[0:a]apad,atrim=duration={duration}[voice]')
            else:
                command += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
                filters.append(f'[1:a]atrim=duration={duration}[voice]')
                next_input = 2
            audio_labels = ['[voice]']
            for j, cue in enumerate(s.get('sfx', [])):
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
            command += ['-filter_complex', ';'.join(filters), '-map', '0:v:0', '-map', '[aout]',
                        '-t', str(duration), '-vf',
                        f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'fast',
                        '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2', str(dest)]
            run(command)
            manifest.append({'shot': s['id'], 'take': t['id'] if valid else None,
                             'in': start if valid else 0, 'duration': duration, 'placeholder': not valid})
        listing = temp / 'concat.txt'
        listing.write_text(''.join(f"file '{i:04d}.mkv'\n" for i in range(len(manifest))))
        joined = temp / 'joined.mp4'
        run([ff, '-v', 'error', '-nostdin', '-y', '-f', 'concat', '-safe', '1', '-i', str(listing),
             '-c:v', 'copy', '-c:a', 'aac', '-ar', '48000', str(joined)])
        total = sum(c['duration'] for c in manifest)
        if p['audio_mode'] == 'external':
            mix = root / 'audio' / 'mix.wav'
            if not mix.exists() or audio_duration(mix) + .02 < total:
                raise ValueError('external 路线需要覆盖全片的 audio/mix.wav')
            mixed = temp / 'mixed.mp4'
            run([ff, '-v', 'error', '-nostdin', '-y', '-i', str(joined), '-i', str(mix),
                 '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-t', str(total), str(mixed)])
            joined = mixed
        if p.get('bgm'):
            bgm = p['bgm']
            gain = float(bgm.get('gain', .12))
            if not 0 <= gain <= 1:
                raise ValueError('BGM gain 需为 0–1')
            mixed = temp / 'bgm.mp4'
            # Compression follows the actual main soundtrack; speech/SFX lower the background music.
            graph = (f'[1:a]volume={gain},atrim=duration={total},asetpts=PTS-STARTPTS[music];'
                     '[0:a]asplit=2[main][control];'
                     '[music][control]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=250[duck];'
                     '[main][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aout]')
            run([ff, '-v', 'error', '-nostdin', '-y', '-i', str(joined), '-stream_loop', '-1',
                 '-i', str(local(root, bgm['file'])), '-filter_complex', graph,
                 '-map', '0:v', '-map', '[aout]', '-c:v', 'copy', '-c:a', 'aac', '-t', str(total), str(mixed)])
            joined = mixed
        subtitle_state = 'not_generated'
        if narration:
            from captions import make_subtitles
            ass, srt = make_subtitles(root, p, data['shots'], manifest, out.with_suffix(''))
            subtitle_state = 'sidecar_ass_srt'
            if burn and p.get('subtitles', {}).get('burn', True):
                shutil.copyfile(ass, temp / 'captions.ass')
                rendered = temp / 'subtitled.mp4'
                run([ff, '-v', 'error', '-nostdin', '-y', '-i', str(joined), '-vf', 'ass=captions.ass',
                     '-c:v', 'libx264', '-preset', 'fast', '-pix_fmt', 'yuv420p', '-c:a', 'copy',
                     '-movflags', '+faststart', str(rendered)], cwd=temp)
                joined = rendered
                subtitle_state = 'burned_ass_and_sidecars'
        pending = out.with_suffix('.part.mp4')
        shutil.copyfile(joined, pending)
        probe(pending)
        pending.replace(out)
    save(out.with_suffix('.json'), {'preview': preview, 'clips': manifest, 'timeline_duration': total,
         'duration': probe(out)['duration'], 'qc': 'pending', 'subtitles': subtitle_state,
         'inputs_fingerprint': input_snapshot})
    print(str(out) + '\n导出完成，尚需全片视听检查')
    return out


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('project')
    a.add_argument('--preview', action='store_true')
    a.add_argument('--no-burn', action='store_true', help='仅导出 ASS/SRT，不烧录')
    args = a.parse_args()
    root, p, data = load(args.project)
    with lock(root):
        render(root, p, data, args.preview, not args.no_burn)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, ImportError) as e:
        raise SystemExit(str(e))
