"""Official xAI REST configuration and image payload helpers."""
import base64
import math
from pathlib import Path
from common import local

DEFAULT = {
    'kind': 'grok', 'submit_url': 'https://api.x.ai/v1/videos/generations',
    'poll_url': 'https://api.x.ai/v1/videos/{task_id}', 'api_key_env': 'XAI_API_KEY',
    'model': 'grok-imagine-video-1.5-lite', 'resolution': '720p',
    'task_id_path': 'request_id', 'status_path': 'status', 'video_url_path': 'video.url',
    'success_values': ['done'], 'failure_values': ['failed', 'expired'],
    'image_provider': 'builtin'
}


def image_type(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png', '.png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg', '.jpg'
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        return 'image/webp', '.webp'
    raise ValueError('首帧/参考图片只接受 PNG、JPEG、WebP')


def data_uri(path):
    data = Path(path).read_bytes()
    if len(data) > 20 * 1024 * 1024:
        raise ValueError('图片超过本地 20MB 上限，请压缩后导入')
    mime, _ = image_type(data)
    return f'data:{mime};base64,' + base64.b64encode(data).decode()


def compose_prompt(project, shot, body):
    """An image already establishes the look. A global style can spoil later beats."""
    from rehearsal import modern
    style = project.get('style')
    if not style or (modern(project) and (shot.get('first_frame') or body.startswith(style))):
        return body
    return style + '\n' + body


def validate_duration(seconds):
    if type(seconds) not in (int,float) or not math.isfinite(seconds) or not 1 <= seconds <= 15 or seconds != int(seconds):
        raise ValueError('当前 Grok 适配器要求 1–15 整数秒原片；需要更短的切点请明确 edit.in/out')


def build_body(root, p, s, config):
    if p.get('story_mode') == 'dialogue' and p.get('audio_mode') == 'narration':
        raise ValueError('对白短剧不能切换成旁白路线；原生对白使用native，外部对白需实际对口型流程')
    seconds = s['seconds']
    validate_duration(seconds)
    from timing import validate_api_length
    validate_api_length(p, s)
    if s.get('references') and not s.get('first_frame'):
        raise ValueError('图生视频必须明确 first_frame；角色参考图应先合成镜头首帧')
    from quality import generation_prompt, validate_edges
    validate_edges(root,p,{'shots':[s]})
    body = {'model': config['model'], 'prompt': compose_prompt(p, s, generation_prompt(p, s)), 'duration': int(seconds),
            'aspect_ratio': p['ratio'], 'resolution': config.get('resolution', '720p'),
            'generate_audio': p.get('audio_mode') == 'native'}
    if s.get('first_frame'):
        body['image'] = {'url': data_uri(local(root, s['first_frame']))}
    return body
