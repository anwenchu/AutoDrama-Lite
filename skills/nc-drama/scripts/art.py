"""Art library: plan GPT Image assets, import, review and bind; Grok is video-only."""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
import urllib.request
from common import read, save, load, lock, local, file_hash, digest, stamp
from grok import image_type
from video import urlcheck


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
    a.add_argument('command', choices=['plan', 'generate', 'download', 'import', 'approve', 'bind', 'status', 'recover', 'resolve-rejected'])
    a.add_argument('project')
    a.add_argument('asset_id', nargs='?')
    a.add_argument('value', nargs='?', help='import: 图片路径；bind: 镜号')
    a.add_argument('--note')
    a.add_argument('--fingerprint', help='import 必填：生成前 art.py plan 返回的 fingerprint')
    a.add_argument('--flow-plan-id', help='受管项目首帧 import 必填：生成前服务计划 ID')
    a.add_argument('--candidate', help='选择或恢复指定历史候选 ID，默认最新候选')
    a.add_argument('--result-url', help='从供应商核实的已有图片结果地址；不重新生成')
    args = a.parse_args()
    root = Path(args.project).resolve()
    with lock(root):
        # Read creative inputs only while holding the shared operation lock.
        root, p, shots = load(root)
        library = read(root / 'assets.json')
        if args.command == 'status':
            for item in library['items']:
                print(item['id'], item['kind'], item.get('selected') or '未选定')
            return
        if args.command == 'generate':
            raise ValueError('图片使用内置 GPT Image；Grok 只生成视频。请执行 plan → imagegen → import --fingerprint。')
        item = next(i for i in library['items'] if i['id'] == args.asset_id)
        from auto_flow import enabled
        local_db = root / '.video-flow.sqlite3'
        parent_db = root.parent / '.video-flow.sqlite3'
        managed_db = local_db if local_db.is_file() else parent_db if root.name == 'production' and parent_db.is_file() else None
        if args.command == 'plan':
            refs = []
            for aid in item.get('references', []):
                ref = approved_asset(root, p, aid)
                refs.append({'asset_id': aid, 'file': str(local(root, ref['file'])), 'sha256': ref['sha256']})
            print(json.dumps({'image_provider': 'builtin', 'asset_id': item['id'],
                              'prompt': p.get('style', '') + '\n' + item['prompt'],
                              'ratio': item.get('ratio', p['ratio']),
                              'references': refs, 'fingerprint': signature(root, p, item),
                              'next': '使用内置 imagegen 生成，保存后 import --fingerprint <本计划fingerprint>；实际看图后 approve'},
                             ensure_ascii=False, indent=2))
            return
        fp = signature(root, p, item) if args.command in ('generate', 'import', 'approve') else None
        if args.command == 'import':
            if not args.fingerprint or args.fingerprint != fp:
                raise ValueError('缺少或过期的生成计划 fingerprint；请重新 plan，按当前设定生成后再导入')
            if not args.value:
                raise ValueError('import 需要本地图片路径')
            c = {'id': 'A' + stamp(), 'fingerprint': fp, 'status': 'planned',
                 'source': 'import', 'plan_fingerprint': args.fingerprint}
            if enabled(p) and managed_db:
                if not args.flow_plan_id:
                    raise ValueError('受管项目图片导入需要生成前服务计划 ID')
                try:
                    with sqlite3.connect(managed_db.resolve().as_uri() + '?mode=ro', uri=True) as db:
                        plan_kind='art_plan' if item.get('kind')=='frame' else 'art_ref_plan'
                        row=db.execute("SELECT payload FROM events WHERE id=? AND kind=? AND state='recorded'",(args.flow_plan_id,plan_kind)).fetchone()
                    plan=json.loads(row[0]) if row else None
                    if not isinstance(plan,dict) or plan.get('reuse') or plan.get('engine_asset_id')!=item['id'] or plan.get('plan',{}).get('fingerprint')!=fp:
                        raise ValueError('首帧生成计划不存在或与当前输入不一致')
                except (sqlite3.Error,TypeError,KeyError,json.JSONDecodeError) as exc:
                    raise ValueError('无法核对首帧生成计划') from exc
                c['flow_plan_id']=args.flow_plan_id
            raw = Path(args.value).read_bytes()
            if enabled(p) and managed_db:
                image_hash = hashlib.sha256(raw).hexdigest()
                if any(old.get('sha256') == image_hash for old in item.get('candidates', [])):
                    raise ValueError('相同图片已导入；请检查原候选，旧图复用需记录实际检查证据')
            store_image(root, raw, c)
            item.setdefault('candidates', []).append(c)
        else:
            if args.command == 'bind':
                from auto_flow import enabled
                local_db = root / '.video-flow.sqlite3'
                parent_db = root.parent / '.video-flow.sqlite3'
                if enabled(p) and (local_db.is_file() or (root.name == 'production' and parent_db.is_file())):
                    raise ValueError('受管项目首帧绑定请使用 video_flow.cli art-bind')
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
                if item['kind'] == 'character' and not (enabled(p) and managed_db):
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
