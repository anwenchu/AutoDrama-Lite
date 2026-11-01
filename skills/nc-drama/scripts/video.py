"""Small JSON API bridge and local media import. No automatic resubmission."""
import argparse
import json
import os
from pathlib import Path
import shutil
import urllib.request
import urllib.parse
from common import read, save, load, shot, inputs, preflight, lock, probe, local, file_hash, stamp, digest


def field(data, path):
    for key in path.split('.'):
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def urlcheck(url):
    u = urllib.parse.urlparse(url)
    if u.scheme not in ('https', 'http') or not u.hostname or u.username or u.password:
        raise ValueError('接口/下载地址必须为 HTTP(S)，不能内嵌凭据')
    if u.hostname.endswith('.invalid'):
        raise ValueError('请先按官方文档替换示例供应商配置')
    return url


def request(url, config, body=None):
    urlcheck(url)
    key = os.environ.get(config['api_key_env'])
    if not key:
        raise ValueError('缺少环境变量 ' + config['api_key_env'])
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
          headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    # Do not send provider credentials across redirects.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as r:
        return json.load(r)


def substitute(value, values):
    if isinstance(value, dict):
        return {k: substitute(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v, values) for v in value]
    return values.get(value, value) if isinstance(value, str) else value


def latest(tasks, sid):
    return next(t for t in reversed(tasks['takes']) if t['shot_id'] == sid)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('command', choices=['submit', 'poll', 'download', 'import', 'frame', 'approve', 'status', 'plan', 'recover'])
    a.add_argument('project')
    a.add_argument('shot_id', nargs='?')
    a.add_argument('file', nargs='?')
    a.add_argument('--retake', action='store_true')
    a.add_argument('--note')
    a.add_argument('--take', help='查询、下载或选择指定历史候选 ID')
    a.add_argument('--remote-id', help='核实过的远端任务 ID，用于 recover')
    args = a.parse_args()
    root, p, data = load(args.project)
    with lock(root):
        tasks = read(root / 'tasks.json')
        if args.command == 'status':
            for t in tasks['takes']:
                print(t['shot_id'], t['id'], t['status'])
            return
        s = shot(data, args.shot_id)
        if args.command == 'frame':
            from art import store_image
            if not args.file:
                raise ValueError('frame 需要本地图片路径')
            c = {'id': s['id'] + '-' + stamp()}
            store_image(root, Path(args.file).read_bytes(), c)
            old = s.get('first_frame')
            if old and old != c['file']:
                s.setdefault('frame_history', []).append(old)
            library = read(root / 'assets.json')
            frame_ids = {a['id'] for a in library['items'] if a['kind'] == 'frame'}
            s['art_refs'] = [aid for aid in s.get('art_refs', []) if aid not in frame_ids]
            s['first_frame'] = c['file']
            s['selected_take'] = None
            save(root / 'shots.json', data)
            print(local(root, c['file']))
            return
        # Recovery must depend on the submitted task, not mutable/deleted source assets.
        current = inputs(root, p, s) if args.command in ('submit', 'import', 'plan', 'approve') else None
        if args.command == 'plan':
            config = read(root / 'provider.json')
            if config.get('kind') != 'grok':
                raise ValueError('plan 当前用于 Grok 配置')
            from grok import build_body
            body = build_body(root, p, s, config)
            if 'image' in body:
                body['image']['url'] = '(本地首帧将以 data URI 发送，未提交)'
            print(json.dumps(body, ensure_ascii=False, indent=2))
            return
        if args.command in ('submit', 'import'):
            preflight(root, p, data)
            prior = [t for t in tasks['takes'] if t['shot_id'] == s['id']]
            if any(t['status'] in ('submitting', 'submission_unknown', 'submitted', 'running') for t in prior):
                raise ValueError('已有运行中或提交不明任务，先核查原任务')
            if args.command == 'submit' and prior and not args.retake:
                raise ValueError('已有结果；下载用 download，确需新生成才加 --retake')
            config = read(root / 'provider.json') if args.command == 'submit' else None
            if config:
                urlcheck(config['submit_url'])
                if not os.environ.get(config['api_key_env']):
                    raise ValueError('缺少环境变量 ' + config['api_key_env'])
            # Validate/compile before persisting submission intent; local errors cannot incur a charge.
            body = None
            if config:
                if config.get('kind') == 'grok':
                    from grok import build_body
                    body = build_body(root, p, s, config)
                    if p.get('audio_mode') == 'narration' and s.get('narration'):
                        from speech import checked_speech
                        checked_speech(root, p, s)
                else:
                    body = substitute(config['body'], {'$prompt': s['prompt'], '$seconds': s['seconds'],
                                      '$ratio': p['ratio'], '$id': ''})
            t = {'id': 'T' + stamp(), 'shot_id': s['id'], 'fingerprint': current,
                 'status': 'submitting', 'provider': config, 'provider_hash': digest(config)}
            if args.command == 'import':
                if not args.file:
                    raise ValueError('import 需要本地视频路径')
                meta = probe(args.file)
                dest = root / 'videos' / (t['id'] + '.mp4')
                shutil.copyfile(args.file, dest)
                t.update(status='downloaded', file=str(dest.relative_to(root)), media=meta, sha256=file_hash(dest))
                tasks['takes'].append(t)
                save(root / 'tasks.json', tasks)
            else:
                from budget import quote, reserve
                reserve(root, p, t['id'], 'video', quote(config, 'video', body))
                tasks['takes'].append(t)
                save(root / 'tasks.json', tasks)  # Persist intent before network.
                try:
                    if config.get('kind') != 'grok':
                        body = substitute(config['body'], {'$prompt': s['prompt'], '$seconds': s['seconds'],
                                          '$ratio': p['ratio'], '$id': t['id']})
                    response = request(config['submit_url'], config, body)
                    remote_id = field(response, config['task_id_path'])
                    if not remote_id:
                        raise ValueError('响应缺少远端任务 ID')
                    t.update(status='submitted', remote_id=str(remote_id))
                except Exception as error:
                    from submission import failure
                    t.update(failure(error))
                    save(root / 'tasks.json', tasks)
                    raise ValueError(t['reason'])
                save(root / 'tasks.json', tasks)
        else:
            t = (next(t for t in tasks['takes'] if t['id'] == args.take and t['shot_id'] == s['id'])
                 if args.take else latest(tasks, s['id']))
            if args.command == 'recover':
                if t['status'] not in ('submitting', 'submission_unknown') or not args.remote_id or not args.note:
                    raise ValueError('恢复需提交不明记录、已核实 --remote-id 和 --note')
                t.update(remote_id=args.remote_id, status='submitted', recovery_note=args.note)
                save(root/'tasks.json', tasks)
            elif args.command == 'poll':
                if t['status'] not in ('submitted', 'running', 'remote_succeeded'):
                    raise ValueError('任务不在可查询状态')
                config = t['provider']
                url = config['poll_url'].replace('{task_id}', urllib.parse.quote(t['remote_id'], safe=''))
                response = request(url, config)
                status = field(response, config['status_path'])
                if status in config['success_values']:
                    if config.get('kind') == 'grok' and response.get('video', {}).get('respect_moderation') is False:
                        t['status'] = 'failed'
                    else:
                        t.update(status='remote_succeeded', url=urlcheck(field(response, config['video_url_path'])))
                elif status in config['failure_values']:
                    t['status'] = 'failed'
                else:
                    t['status'] = 'running'
                save(root / 'tasks.json', tasks)
            elif args.command == 'download':
                if t['status'] != 'remote_succeeded':
                    raise ValueError('先查询至远端生成成功')
                dest = root / 'videos' / (t['id'] + '.mp4')
                tmp = dest.with_suffix('.part')
                try:
                    with urllib.request.urlopen(urlcheck(t['url']), timeout=60) as r, tmp.open('wb') as f:
                        shutil.copyfileobj(r, f)
                    meta = probe(tmp)
                    os.replace(tmp, dest)
                finally:
                    tmp.unlink(missing_ok=True)
                t.update(status='downloaded', file=str(dest.relative_to(root)), media=meta, sha256=file_hash(dest))
                save(root / 'tasks.json', tasks)
            elif args.command == 'approve':
                if not args.note or t['status'] not in ('downloaded', 'approved'):
                    raise ValueError('需已下载视频和实际视听检查 --note')
                if t['fingerprint'] != current or file_hash(local(root, t['file'])) != t['sha256']:
                    raise ValueError('输入或媒体已改变，不能批准旧素材')
                t.update(status='approved', review=args.note)
                s['selected_take'] = t['id']
                save(root / 'tasks.json', tasks)
                save(root / 'shots.json', data)
        print(s['id'], t['id'], t['status'])


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        # Do not echo remote response bodies or signed result URLs.
        if isinstance(e, (ValueError, KeyError, StopIteration, FileNotFoundError)):
            raise SystemExit(str(e) or '未找到镜头或任务')
        raise SystemExit('操作失败（' + type(e).__name__ + '）；保留原任务，检查配置或稍后恢复')
