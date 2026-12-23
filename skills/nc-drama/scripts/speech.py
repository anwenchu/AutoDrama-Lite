"""EdgeTTS per-shot narration and boundary timestamps, cached by text+voice."""
import argparse
import asyncio
import math
from common import load, save, local, file_hash, digest, lock, stamp, audio_duration
from timing import sync_timeline, voice_segments, mapped_words, retained_seconds


def speech_key(p, s):
    tts = p.get('tts', {})
    return digest({'text': s.get('narration', ''), 'voice': s.get('voice', tts.get('voice', 'zh-CN-XiaoxiaoNeural')),
                   'rate': tts.get('rate', '+0%')})


def checked_speech(root, p, s, require_fit=True):
    meta = s.get('speech')
    if not meta or meta['input_hash'] != speech_key(p, s):
        raise ValueError('旁白文字/音色已变化或尚未生成')
    for key in ('file', 'words_file'):
        if file_hash(local(root, meta[key])) != meta[key + '_sha256']:
            raise ValueError('配音或时间戳文件已改变')
    lead = float(p.get('tts', {}).get('lead_seconds', .2))
    if lead < 0 or not meta['duration'] > 0 or (require_fit and not s.get('voice_schedule') and lead + meta['duration'] > retained_seconds(p, s) + .02):
        raise ValueError('配音长于镜段，请先重新规划时长')
    if require_fit:
        voice_segments(p, s, read_words(root, meta), meta['duration'])
    return meta


def read_words(root, meta):
    from common import read
    return read(local(root, meta['words_file']))


def rendered_words(root, p, s, duration=None):
    meta = checked_speech(root, p, s, require_fit=False)
    return mapped_words(voice_segments(p, s, read_words(root, meta), meta['duration'], duration))


async def synthesize(text, voice, rate, path):
    import edge_tts
    words = []
    communicate = edge_tts.Communicate(text, voice, rate=rate, boundary='WordBoundary')
    with path.open('wb') as f:
        async for chunk in communicate.stream():
            if chunk['type'] == 'audio':
                f.write(chunk['data'])
            elif chunk['type'] == 'WordBoundary':
                words.append({'text': chunk['text'], 'start': chunk['offset'] / 10_000_000,
                              'end': (chunk['offset'] + chunk['duration']) / 10_000_000})
    if not words or not path.stat().st_size:
        raise ValueError('EdgeTTS 未返回音频或词级时间戳，不生成伪时间戳')
    return words


def generate(root, p, data, only=None):
    if p.get('audio_mode') != 'narration' or p.get('story_mode') == 'dialogue':
        raise ValueError('当前不是旁白项目；角色对白须走原生有声视频或已配置的对白/口型路线，禁止调用旁白TTS')
    changed = []
    fixed = p.get('api_seconds') is not None
    if fixed:
        from timing import validate_api_timeline
        validate_api_timeline(p, data['shots'])
    tts = p.get('tts', {})
    lead, tail = float(tts.get('lead_seconds', .2)), float(tts.get('tail_seconds', .3))
    if lead < 0 or tail < 0:
        raise ValueError('旁白留白不得为负数')
    for s in data['shots']:
        if only and s['id'] != only or not s.get('narration'):
            continue
        try:
            cached = checked_speech(root, p, s, require_fit=False)
        except (ValueError, OSError, KeyError):
            cached = None
        if cached:
            planned = max(5, math.ceil(lead + cached['duration'] + tail))
            if fixed and not s.get('voice_schedule'):
                if lead + cached['duration'] + tail > retained_seconds(p, s) + 1e-7:
                    raise OverflowError(s['id'] + ' 已缓存旁白超过剪入窗口，请重排，不重新配音')
                print(s['id'], '配音缓存有效')
                continue
            if planned > p['max_shot_seconds'] and not s.get('voice_schedule'):
                raise OverflowError(s['id'] + ' 已缓存旁白超过上限，请拆镜，不重新配音')
            if s.get('voice_schedule'):
                voice_segments(p, s, read_words(root, cached), cached['duration'])
            else:
                s['seconds'] = max(s.get('seconds', 0), planned)
            sync_timeline(data)
            save(root / 'shots.json', data)
            print(s['id'], '配音缓存有效')
            continue
        path = root / 'audio' / (s['id'] + '-' + stamp() + '.mp3')
        temp = path.with_suffix('.part')
        try:
            words = asyncio.run(synthesize(s['narration'], s.get('voice', tts.get('voice', 'zh-CN-XiaoxiaoNeural')),
                                            tts.get('rate', '+0%'), temp))
            duration = audio_duration(temp)
            if any(not 0 <= w['start'] < w['end'] <= duration + .15 for w in words):
                raise ValueError('EdgeTTS 时间戳超出音频范围，需核查')
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        words_file = path.with_suffix('.words.json')
        save(words_file, words)
        s['speech'] = {'input_hash': speech_key(p, s), 'file': str(path.relative_to(root)),
                       'file_sha256': file_hash(path), 'words_file': str(words_file.relative_to(root)),
                       'words_file_sha256': file_hash(words_file), 'duration': duration}
        planned = max(5, math.ceil(lead + duration + tail))
        # Always preserve successful speech even when a sentence must be split.
        if not fixed and planned <= p['max_shot_seconds'] and not s.get('voice_schedule'):
            s['seconds'] = max(s.get('seconds', 0), planned)
        sync_timeline(data)
        save(root / 'shots.json', data)
        if s.get('voice_schedule'):
            voice_segments(p, s, words, duration)
        if fixed:
            planned = retained_seconds(p, s)
            if not s.get('voice_schedule') and lead + duration + tail > planned + 1e-7:
                raise ValueError(s['id'] + ' 旁白超过剪入窗口，配音已保留，请重排')
        if planned > p['max_shot_seconds'] and not s.get('voice_schedule'):
            raise ValueError(s['id'] + ' 旁白超过单镜时长，配音已保留，请拆镜后继续')
        changed.append(s['id'])
        print(s['id'], f'音频 {duration:.2f}s，镜段 {planned}s')
    return changed


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('project')
    a.add_argument('--shot')
    args = a.parse_args()
    root, p, data = load(args.project)
    with lock(root):
        if args.shot and not any(s['id'] == args.shot for s in data['shots']):
            raise ValueError('镜号不存在')
        generate(root, p, data, args.shot)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OverflowError, KeyError, TypeError, OSError, ImportError) as e:
        raise SystemExit(str(e))
