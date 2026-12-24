"""Art library: plan GPT Image assets, import, review and bind."""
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


def image_ratio(p, item):
    human = item.get('kind') in ('character', 'portrait') and p.get('studio_direction') == 1
    return item.get('ratio', '2:3' if human else p['ratio'])


def frame_prompt(p, item):
    # The prompt is part of the asset fingerprint. Preserve prior projects verbatim.
    if p.get('studio_direction') == 1 and p.get('shot_design') == 1 and item.get('kind') != 'prop':
        if p.get('art_brief') == 2:
            brief = {
                'character': '写实真人单人全身定妆，头脚完整，脸和穿戴清楚。',
                'portrait': '本人头肩近照，保留五官比例、发际和衣领。',
                'location': '无人实景，按指定机位呈现空间和光线。',
                'frame': '只画本镜起幅，保留指定人物与物件，画外人不入镜。',
            }.get(item['kind'], '')
            return brief + '单幅，不叠字幕或水印。\n' + item['prompt']
        brief = {
            'character': '单人全身定妆，头到鞋完整，平视，重心自然落在一条腿上。看清衣料垂坠、袖口和随身物佩戴侧。素色背景，柔和侧光。',
            'portrait': '同一个人，头肩近照，保留发际线、耳廓、眼睑差异、唇形和衣领。视线落在镜头旁，松下颌，表情未起。素色背景，柔和侧光，保留肤质。',
            'location': '无人实景。站在指定机位看，近物构成遮挡，中景给演员留通路，远处保留辨认方向的地标。窗光落在行动处，控制背景亮斑。',
            'frame': '只画本镜起幅，取动作开始前这一刻。沿用指定人物、物件与实际光向。以本镜景别裁取空间，画外人不入镜，保留前景遮挡。让焦点比背景更易辨认。',
        }.get(item['kind'], '')
        return brief + '只出一幅，不拼图，不叠字幕或水印。\n' + item['prompt']
    if p.get('continuous_takes') == 1 and p.get('shot_design') == 1 and item.get('kind') != 'prop':
        briefs = {
            'character': '单人定妆，自然皮肤和发际线，脸型、衣领、配饰与持物方式清晰，素净背景。',
            'location': '无人场景母图，交代空间纵深、出入口、主光方向和道具相对位置。',
            'frame': '只画本镜起幅。画外人不入镜。按场景参考保持门窗、光向和陈设，按人物参考保持脸、衣饰和道具。'
                     '只画指定入镜者，让关键部位清晰，视线和动作方向留空间。',
        }
        return briefs.get(item.get('kind'), '') + '不做拼图，不叠字幕。\n' + item['prompt']
    if p.get('shot_design') != 1 or item.get('kind') != 'frame':
        return item['prompt']
    return ('只画本镜起幅。参考图只取指定人物或物件，画外人不入镜，背景和反光中不复制演员。'
            '保留剧情需要的实物标识，画面不叠字幕、对白框或水印。\n' + item['prompt'])


def image_prompt(root, p, item):
    """Label the actual attachments in their transmitted order for a new setup."""
    prompt = frame_prompt(p, item)
    if p.get('continuous_takes') == 1 and item.get('references'):
        uses = {'location': '沿用空间、光线和物件位置', 'character': '沿用人物脸和服装',
                'prop': '沿用物件外形和尺寸', 'frame': '沿用上镜已经建立的状态'}
        uses['portrait'] = '同一人的近脸与发型'
        actors = {c['id']:c.get('name', c['id']) for c in p.get('characters', [])}
        anchors = []
        for n, aid in enumerate(item['references'], 1):
            ref = item_for(root, aid)
            label = uses[ref['kind']]
            if p.get('studio_direction') == 1:
                owner = (ref.get('references') or [''])[0]
                if ref['kind'] == 'portrait' or (ref['kind'] == 'prop' and owner and aid in (owner+'_FACE',owner+'_PROFILE')):
                    label = f"{actors.get(owner,owner)}的近脸，沿用五官、发型和衣领"
                elif ref['kind'] == 'character':
                    label = f"{actors.get(aid,aid)}的脸、身形和穿戴"
                elif ref['kind'] == 'location':
                    label = ('沿用材质和光向，按新视点安排可见区域' if item['kind'] == 'location' else
                             '沿用空间和主光，按本镜取景，保持实物相对位置')
            anchors.append(f"图{n} {aid} {label}")
        prompt = '。'.join(anchors) + '。\n' + prompt
    if p.get('studio_direction') == 1 and item.get('kind') in ('character','portrait'):
        if p.get('art_brief') == 2:
            return prompt
        return '写实真人选角照，平实自然，保留真实年龄与面部不对称。\n' + prompt
    return p.get('style', '') + '\n' + prompt


def signature(root, p, item, seen=()):
    if item['id'] in seen:
        raise ValueError('美术引用存在循环')
    refs = []
    for aid in item.get('references', []):
        ref = approved_asset(root, p, aid, (*seen, item['id']))
        refs.append((aid, ref['sha256']))
    return digest({'id': item['id'], 'kind': item['kind'], 'description': item.get('description'),
                   'prompt': image_prompt(root, p, item) if p.get('continuous_takes') == 1 else frame_prompt(p, item),
                   'style': p.get('style'),
                   'ratio': image_ratio(p, item), 'references': refs})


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
            raise ValueError('图片使用内置 GPT Image。请执行 plan → imagegen → import --fingerprint。')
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
                              'prompt': image_prompt(root, p, item),
                              'ratio': image_ratio(p, item),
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
