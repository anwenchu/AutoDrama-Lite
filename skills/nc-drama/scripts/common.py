"""Shared standard-library helpers. Run commands serially per project."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temp, path)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def local(root, value):
    root = Path(root).resolve()
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise ValueError('路径必须位于项目内')
    return path


def load(root):
    root = Path(root).resolve()
    return root, read(root / 'project.json'), read(root / 'shots.json')


def shot(data, sid):
    return next(s for s in data['shots'] if s['id'] == sid)


def inputs(root, project, s):
    content = {k: v for k, v in s.items() if k not in ('selected_take', 'edit', 'speech', 'sfx', 'highlights',
                                                     'frame_history', 'narration', 'voice')}
    refs = {r: file_hash(local(root, r)) for r in s.get('references', [])}
    chars = [c for c in project.get('characters', []) if c['id'] in s.get('characters', [])]
    for c in chars:
        if c.get('reference'):
            refs[c['reference']] = file_hash(local(root, c['reference']))
    if s.get('first_frame'):
        refs[s['first_frame']] = file_hash(local(root, s['first_frame']))
    if s.get('art_refs'):
        from art import approved_asset
        for aid in s['art_refs']:
            item = approved_asset(root, project, aid)
            refs[aid] = item['sha256']
    return digest({'shot': content, 'refs': refs, 'characters': chars,
                   'ratio': project['ratio'], 'style': project.get('style'),
                   'audio_mode': project.get('audio_mode')})


def fingerprint(root, project, data):
    provider = root / 'provider.json'
    return digest({'project': project, 'script': file_hash(root / 'script.md'),
                   'shots': [inputs(root, project, s) for s in data['shots']],
                   'beats': data['required_beats'],
                   'narration': [s.get('narration', '') for s in data['shots']],
                   'provider': read(provider) if provider.exists() else None})


def preflight(root, project, data):
    from check import validate
    errors = validate(root, project, data)
    if errors:
        raise ValueError('; '.join(errors))
    review = read(root / 'reviews.json')
    if review.get('preflight') != 'pass' or review.get('fingerprint') != fingerprint(root, project, data):
        raise ValueError('生成前审查缺失或已过期，请重新审查')
    if project.get('review_policy') == 'staged':
        from review import stage_status
        missing=[s for s in ('script','art','director','preflight') if stage_status(root,project,data,s)!='pass']
        if missing:
            raise ValueError('分阶段审查缺失或过期：'+', '.join(missing))


@contextlib.contextmanager
def lock(root):
    path = Path(root) / '.operation.lock'
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError('项目正在执行另一命令；崩溃遗留锁须确认无进程后删除')
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


def binary(name):
    return os.environ.get(name.upper() + '_BIN', name)


def run(args, cwd=None):
    p = subprocess.run(args, capture_output=True, text=True, cwd=cwd)
    if p.returncode:
        raise ValueError(p.stderr[-2000:] or '外部命令失败')
    return p.stdout


def media_info(path):
    info = json.loads(run([binary('ffprobe'), '-v', 'error', '-show_streams',
                           '-show_format', '-of', 'json', str(path)]))
    return info


def audio_duration(path):
    info = media_info(path)
    if not any(s['codec_type'] == 'audio' for s in info['streams']):
        raise ValueError('媒体没有音轨')
    return float(info['format']['duration'])


def probe(path):
    info = media_info(path)
    if not any(s['codec_type'] == 'video' for s in info['streams']):
        raise ValueError('媒体没有视频轨')
    duration = float(info['format']['duration'])
    if not duration > 0:
        raise ValueError('视频时长无效')
    return {'duration': duration, 'audio': any(s['codec_type'] == 'audio' for s in info['streams'])}


def stamp():
    return str(time.time_ns())
