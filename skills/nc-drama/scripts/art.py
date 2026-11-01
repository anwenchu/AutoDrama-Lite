"""Small reusable art library: character/location/prop/frame; import or xAI images."""
import argparse
import base64
from pathlib import Path
import urllib.request
from common import read, save, load, lock, local, file_hash, digest, stamp
from grok import data_uri, image_type
from video import request, urlcheck


def item_for(root, aid):
    return next(a for a in read(root / 'assets.json')['items'] if a['id'] == aid)


def signature(root, p, item, seen=()):
    if item['id'] in seen:
        raise ValueError('美术引用存在循环')
    refs = []
    for aid in item.get('references', []):
        ref = approved_asset(root, p, aid, (*seen, item['id']))
        refs.append((aid, ref['sha256']))
    return digest({'id': item['id'], 'kind': item['kind'], 'description': item.get('description'),
                   'prompt': item['prompt'], 'style': p.get('style'),
                   'ratio': item.get('ratio', p['ratio']), 'references': refs})


def approved_asset(root, p, aid, seen=()):
    item = item_for(root, aid)
    selected = next((c for c in item.get('candidates', []) if c['id'] == item.get('selected')), None)
    if not selected or selected.get('status') != 'approved':
        raise ValueError('尚未选定经过实际检查的图片')
    if selected['fingerprint'] != signature(root, p, item, seen):
        raise ValueError('设定或上游参考已变化')
    if file_hash(local(root, selected['file'])) != selected['sha256']:
        raise ValueError('图片内容已改变')
    return selected


def image_body(root, p, item, config):
    refs = [approved_asset(root, p, aid) for aid in item.get('references', [])]
    if len(refs) > 5:
        raise ValueError('当前图片编辑接口最多使用 5 张参考，请精简')
    body = {'model': config.get('image_model', 'grok-imagine-image-2.0'),
            'prompt': p.get('style', '') + '\n' + item['prompt'],
            'aspect_ratio': item.get('ratio', p['ratio']),
            'response_format': 'b64_json', 'n': 1,
            'resolution': '1k',
            'quality': config.get('image_quality', 'low')}
    if len(refs) == 1:
        body['image'] = {'url': data_uri(local(root, refs[0]['file']))}
    elif refs:
        body['images'] = [{'type': 'image_url', 'url': data_uri(local(root, ref['file']))} for ref in refs]
    return body, 'https://api.x.ai/v1/images/' + ('edits' if refs else 'generations')


def store_image(root, raw, candidate):
    _, ext = image_type(raw)
    dest = root / 'assets' / (candidate['id'] + ext)
    # Input signature and FFmpeg decoding are complementary; signature alone is not proof of valid pixels.
    dest.write_bytes(raw)
    from common import run, binary
    try:
        run([binary('ffmpeg'), '-v', 'error', '-i', str(dest), '-frames:v', '1', '-f', 'null', '-'])
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    candidate.update(file=str(dest.relative_to(root)), sha256=file_hash(dest), status='downloaded')


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('command', choices=['generate', 'download', 'import', 'approve', 'bind', 'status', 'recover', 'resolve-rejected'])
    a.add_argument('project')
    a.add_argument('asset_id', nargs='?')
    a.add_argument('value', nargs='?', help='import: 图片路径；bind: 镜号')
    a.add_argument('--note')
    a.add_argument('--candidate', help='选择或恢复指定历史候选 ID，默认最新候选')
    a.add_argument('--result-url', help='从供应商核实的已有图片结果地址；不重新生成')
    args = a.parse_args()
    root, p, shots = load(args.project)
    with lock(root):
        library = read(root / 'assets.json')
        if args.command == 'status':
            for item in library['items']:
                print(item['id'], item['kind'], item.get('selected') or '未选定')
            return
        item = next(i for i in library['items'] if i['id'] == args.asset_id)
        fp = signature(root, p, item) if args.command in ('generate', 'import', 'approve') else None
        if args.command in ('generate', 'import'):
            if args.command == 'generate' and any(c['status'] == 'submission_unknown' for c in item.get('candidates', [])):
                raise ValueError('上次图片提交结果不明，请先核查，不能自动重试付费请求')
            c = {'id': 'A' + stamp(), 'fingerprint': fp, 'status': 'planned'}
            if args.command == 'import':
                store_image(root, Path(args.value).read_bytes(), c)
                item.setdefault('candidates', []).append(c)
            else:
                config = read(root / 'provider.json')
                body, url = image_body(root, p, item, config)
                import os
                if not os.environ.get(config['api_key_env']):
                    raise ValueError('缺少环境变量 ' + config['api_key_env'])
                from budget import quote, reserve
                reserve(root, p, c['id'], 'image', quote(config, 'image', body))
                item.setdefault('candidates', []).append(c)
                c['status'] = 'submission_unknown'
                save(root / 'assets.json', library)
                try:
                    response = request(url, config, body)
                except Exception as error:
                    from submission import failure
                    c.update(failure(error))
                    save(root/'assets.json', library)
                    raise ValueError(c['reason'])
                result = response['data'][0]
                if result.get('b64_json'):
                    raw = base64.b64decode(result['b64_json'], validate=True)
                    # Save response bytes before media validation, enabling local recovery.
                    cache = root / 'assets' / (c['id'] + '.response')
                    cache.write_bytes(raw)
                    c.update(status='remote_succeeded', cached=str(cache.relative_to(root)))
                    save(root / 'assets.json', library)
                    store_image(root, raw, c)
                else:
                    c.update(status='remote_succeeded', url=urlcheck(result['url']))
                    save(root / 'assets.json', library)
                    print('图片生成成功，执行 art.py download 下载；不重复生成')
        else:
            if args.command == 'bind':
                if item['kind'] != 'frame':
                    raise ValueError('请绑定镜头首帧 frame，角色/场景参考要先合成为首帧')
                c = approved_asset(root, p, item['id'])
                from common import shot
                s = shot(shots, args.value)
                old = s.get('first_frame')
                if old and old != c['file']:
                    s.setdefault('frame_history', []).append(old)
                s['first_frame'] = c['file']
                kinds = {a['id']: a['kind'] for a in library['items']}
                # Only one current frame; character/location refs can remain.
                s['art_refs'] = list(dict.fromkeys([aid for aid in s.get('art_refs', [])
                                                  if kinds.get(aid) != 'frame'] + [item['id']]))
                s['selected_take'] = None
                save(root / 'shots.json', shots)
                print('首帧已绑定 ' + s['id'])
                return
            c = (next(c for c in item['candidates'] if c['id'] == args.candidate)
                 if args.candidate else item['candidates'][-1])
            if args.command in ('recover','resolve-rejected'):
                if c['status'] != 'submission_unknown' or not args.note:
                    raise ValueError('需提交不明记录和核查证据 --note')
                if args.command == 'recover':
                    if not args.result_url:
                        raise ValueError('恢复图片需要已核实 --result-url')
                    c.update(url=urlcheck(args.result_url),status='remote_succeeded',recovery_note=args.note)
                else:
                    c.update(status='submission_rejected',recovery_note=args.note)
            elif args.command == 'download':
                if c['status'] != 'remote_succeeded':
                    raise ValueError('没有待下载的已生成图片')
                if c.get('cached'):
                    raw = local(root, c['cached']).read_bytes()
                else:
                    with urllib.request.urlopen(urlcheck(c['url']), timeout=60) as response:
                        raw = response.read()
                store_image(root, raw, c)
            elif args.command == 'approve':
                if c['status'] not in ('downloaded', 'approved') or c['fingerprint'] != fp or not args.note:
                    raise ValueError('需当前版本图片、实际检查及 --note')
                if file_hash(local(root, c['file'])) != c['sha256']:
                    raise ValueError('图片已改变，请重新导入检查')
                c.update(status='approved', review=args.note)
                item['selected'] = c['id']
                if item['kind'] == 'character':
                    for char in p.get('characters', []):
                        if char['id'] == item['id']:
                            char['reference'] = c['file']
                    save(root / 'project.json', p)
        save(root / 'assets.json', library)
        print(item['id'], c['id'], c['status'])


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, StopIteration, TypeError, OSError) as e:
        raise SystemExit(str(e) or '未找到美术资产')
