"""Shared standard-library helpers. Run commands serially per project."""
import contextlib
from contextvars import ContextVar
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


_checking = ContextVar('verification_hashes', default=None)


def _file_identity(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@contextlib.contextmanager
def verification():
    """Reuse exact bytes within one synchronous read only, never between actions."""
    if _checking.get() is not None:
        yield
        return
    seen = {}
    token = _checking.set(seen)
    try:
        yield
        for path, (identity, _) in seen.items():
            if _file_identity(path) != identity:
                raise ValueError('审查期间文件发生变化，请重新核对')
    finally:
        _checking.reset(token)


def file_hash(path):
    seen = _checking.get()
    if seen is None:
        return _hash_bytes(path)
    path = Path(path)
    identity = _file_identity(path)
    if path not in seen:
        seen[path] = identity, _hash_bytes(path)
    original, result = seen[path]
    if identity != original:
        raise ValueError('审查期间文件发生变化，请重新核对')
    return result


def _hash_bytes(path):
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


def managed_database(root):
    """Locate an attached project or its production subdirectory."""
    root = Path(root).resolve()
    local_db = root / '.video-flow.sqlite3'
    parent_db = root.parent / '.video-flow.sqlite3'
    if local_db.is_file():
        return local_db
    if root.name == 'production' and parent_db.is_file():
        return parent_db
    return None


def load_key_file(root, config=None):
    """Load only the provider's key: process environment > project .env > cwd .env.

    Plain KEY=value only; optional matching quotes. Never execute or expand values.
    """
    # The workbench supplies a filtered process environment. Looking up a
    # key in project files here would undo that boundary for art and previews.
    if os.environ.get('VIDEO_FLOW_MANAGED_ENGINE') == '1' or managed_database(root) is not None:
        return
    if config is None:
        config = read(root / 'provider.json')
    name = config.get('api_key_env', 'XAI_API_KEY')
    if os.environ.get(name):
        return
    for path in dict.fromkeys((root / '.env', Path.cwd() / '.env')):
        if not path.is_file():
            continue
        for line in path.read_text(encoding='utf-8').splitlines():
            key, sep, value = line.strip().partition('=')
            if not sep or key.strip() != name:
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            if value:
                os.environ[name] = value
                return


def load(root):
    root = Path(root).resolve()
    load_key_file(root)
    return root, read(root / 'project.json'), read(root / 'shots.json')


def shot(data, sid):
    return next(s for s in data['shots'] if s['id'] == sid)


def inputs(root, project, s):
    content = {k: v for k, v in s.items() if k not in ('selected_take', 'edit', 'speech', 'sfx', 'highlights',
                                                     'frame_history', 'narration', 'voice', 'timeline', 'graphics', 'voice_schedule')}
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
    payload = {'shot': content, 'refs': refs, 'characters': chars,
               'ratio': project['ratio'], 'style': project.get('style'),
               'audio_mode': project.get('audio_mode')}
    from quality import MARKER
    if project.get('creative_version') == 2:
        payload['creative_version'] = 2
    if project.get('shot_design') == 1:
        payload['shot_design'] = 1
    if project.get('continuous_takes') == 1:
        payload['continuous_takes'] = 1
    if MARKER in s.get('prompt', ''):
        payload['prompt_transport'] = 'authored-only-v1'
    return digest(payload)


def fingerprint(root, project, data):
    provider = root / 'provider.json'
    from workflow import state
    return digest({'creative':file_hash(root/'creative.json') if (root/'creative.json').exists() else None,'workflow_plan': state(root).get('plan'), 'project': project, 'script': file_hash(root / 'script.md'),
                   'shots': [inputs(root, project, s) for s in data['shots']],
                   'beats': data['required_beats'],
                   'narration': [s.get('narration', '') for s in data['shots']],
                   'editing': [{k:s.get(k) for k in ('edit','graphics','voice_schedule')} for s in data['shots']],
                   'provider': read(provider) if provider.exists() else None})


def preflight(root, project, data, shot_ids=None, allow_generation_exception=False):
    from check import validate
    errors = validate(root, project, data)
    if errors:
        raise ValueError('; '.join(errors))
    # Explicit production authorization is separate from a quality pass. Keep
    # failed reviews intact; scope this exception to immutable inputs/evidence.
    exception_file = root / 'generation-exception.json'
    if allow_generation_exception and shot_ids and exception_file.exists():
        exception = read(exception_file)
        evidence = exception.get('evidence', {})
        if (exception.get('purpose') == 'authorized-missing-material-generation'
                and evidence and all(file_hash(local(root, path)) == sha for path, sha in evidence.items())
                and all(exception.get('inputs', {}).get(sid) == inputs(root, project, shot(data, sid)) for sid in shot_ids)):
            return
    if shot_ids is not None:
        from review import has_scoped_preflight
        if has_scoped_preflight(root,project,data,shot_ids):
            return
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
