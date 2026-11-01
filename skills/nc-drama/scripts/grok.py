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
    'image_model': 'grok-imagine-image-2.0', 'image_quality': 'low'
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


def build_body(root, p, s, config):
    seconds = s['seconds']
    if not math.isfinite(seconds) or not 1 <= seconds <= 15 or seconds != int(seconds):
        raise ValueError('当前 Grok 适配器要求 1–15 整数秒；长旁白请拆镜')
    if s.get('references') and not s.get('first_frame'):
        raise ValueError('图生视频必须明确 first_frame；角色参考图应先合成镜头首帧')
    body = {'model': config['model'], 'prompt': s['prompt'], 'duration': int(seconds),
            'aspect_ratio': p['ratio'], 'resolution': config.get('resolution', '720p'),
            'generate_audio': p.get('audio_mode') == 'native'}
    if p.get('style'):
        body['prompt'] = p['style'] + '\n' + body['prompt']
    if s.get('first_frame'):
        body['image'] = {'url': data_uri(local(root, s['first_frame']))}
    return body
