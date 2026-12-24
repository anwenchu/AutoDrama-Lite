"""Volcengine Ark Seedance video requests. Share the reviewed shot plan with Grok."""
from math import isfinite

TASKS = 'https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks'
MODELS = {
    'doubao-seedance-2-0-260128': ('480p', '720p', '1080p'),
    'doubao-seedance-2-0-fast-260128': ('480p', '720p'),
}
DEFAULT = {
    'kind': 'seedance', 'submit_url': TASKS, 'poll_url': TASKS + '/{task_id}',
    'api_key_env': 'ARK_API_KEY', 'model': 'doubao-seedance-2-0-260128', 'resolution': '720p',
    'task_id_path': 'id', 'status_path': 'status', 'video_url_path': 'content.video_url',
    'success_values': ['succeeded'], 'failure_values': ['failed', 'expired', 'cancelled'],
    'image_provider': 'builtin'
}


def validate_target(config):
    if any(config.get(k) != DEFAULT[k] for k in ('submit_url', 'poll_url', 'api_key_env')):
        raise ValueError('Seedance 必须使用火山方舟官方接口和 ARK_API_KEY')


def validate_model(config):
    if config.get('resolution', '720p') not in MODELS.get(config.get('model'), ()):
        raise ValueError('不支持的 Seedance 模型或分辨率组合')


def validate_duration(seconds):
    if type(seconds) not in (int, float) or not isfinite(seconds) or not 4 <= seconds <= 15 or seconds != int(seconds):
        raise ValueError('Seedance 要求 4–15 整数秒原片；需要更短的切点请明确 edit.in/out')


def payload(plan):
    content = [{'type': 'text', 'text': plan['prompt']}]
    if 'image' in plan:
        content.append({'type': 'image_url', 'role': 'first_frame', 'image_url': plan['image']})
    return {'model': plan['model'], 'content': content, 'ratio': plan['aspect_ratio'],
            'duration': plan['duration'], 'resolution': plan['resolution'],
            'generate_audio': plan['generate_audio']}
