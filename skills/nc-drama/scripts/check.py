"""Initialize, validate and export a small drama project; no API calls."""
import argparse
from pathlib import Path
import re
from common import read, save, load, file_hash, local, fingerprint, lock


def init(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError('项目目录非空，拒绝覆盖')
    for d in ('assets', 'videos', 'audio', 'outputs'):
        (root / d).mkdir()
    save(root / 'project.json', {'title': root.name, 'target_seconds': 60, 'ratio': '9:16',
         'width': 720, 'height': 1280, 'fps': 24, 'style': '待确定',
         'audio_mode': 'narration', 'max_shot_seconds': 15, 'characters': [],
         'tts': {'voice': 'zh-CN-XiaoxiaoNeural', 'rate': '+0%', 'lead_seconds': .2, 'tail_seconds': .3},
         'subtitles': {'font': 'PingFang SC', 'font_size': 38, 'max_chars': 16, 'burn': True},
         'bgm': None,
         'budget': {'authorized': False, 'limit_usd': '0'},
         'review_policy': 'staged',
         'budget_note': '未授权付费生成；先完成创作与提示词'})
    (root / 'source.md').write_text('# 原始故事\n', encoding='utf-8')
    (root / 'script.md').write_text('# 剧本\n\n请编写有 B001 等节拍编号的剧本。\n', encoding='utf-8')
    save(root / 'shots.json', {'schema_version': 1, 'script_sha256': '', 'required_beats': [], 'shots': []})
    save(root / 'tasks.json', {'takes': []})
    save(root / 'reviews.json', {'fingerprint': '', 'preflight': 'pending', 'findings': []})
    from grok import DEFAULT
    save(root / 'provider.json', DEFAULT)
    save(root / 'assets.json', {'items': []})


def validate(root, p, data):
    errors = []
    if p.get('ratio') not in ('9:16', '16:9', '1:1'):
        errors.append('画幅只支持 9:16、16:9、1:1')
    for key in ('width', 'height', 'fps', 'target_seconds', 'max_shot_seconds'):
        v = p.get(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
            errors.append(f'project.{key} 必须为正数')
    w, h = p.get('width', 0), p.get('height', 0)
    if not isinstance(w, int) or not isinstance(h, int) or w % 2 or h % 2:
        errors.append('输出宽高必须为偶数整数')
    if isinstance(w, int) and isinstance(h, int) and h > 0 and p.get('ratio') in ('9:16', '16:9', '1:1'):
        a, b = map(int, p['ratio'].split(':'))
        if abs(w / h - a / b) > .01:
            errors.append('输出尺寸与 ratio 不一致')
    if p.get('audio_mode') not in ('native', 'external', 'narration'):
        errors.append('audio_mode 只支持 narration/native/external')
    if data.get('script_sha256') != file_hash(root / 'script.md'):
        errors.append('剧本已变化或尚未核对：请复查分镜并更新 script_sha256')
    shots = data.get('shots', [])
    if not shots:
        errors.append('分镜为空')
    ids, covered = set(), []
    cast = {c['id'] for c in p.get('characters', [])}
    for s in shots:
        sid = s.get('id', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', sid) or sid in ids:
            errors.append(f'非法或重复镜号 {sid}')
        ids.add(sid)
        for k in ('purpose', 'visual', 'action', 'camera', 'start_state', 'end_state', 'prompt'):
            if not isinstance(s.get(k), str) or not s[k].strip():
                errors.append(f'{sid}.{k} 为空')
        seconds = s.get('seconds', 0)
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not 0 < seconds <= p.get('max_shot_seconds', 0):
            errors.append(f'{sid} 时长超出项目策略')
        if not s.get('beat_refs'):
            errors.append(f'{sid} 缺少节拍引用')
        covered.extend(s.get('beat_refs', []))
        for c in s.get('characters', []):
            if c not in cast:
                errors.append(f'{sid} 未定义角色 {c}')
        for r in s.get('references', []):
            if not local(root, r).is_file():
                errors.append(f'{sid} 参考素材不存在 {r}')
        if s.get('first_frame') and not local(root, s['first_frame']).is_file():
            errors.append(f'{sid} 首帧不存在')
        if s.get('art_refs'):
            from art import approved_asset
            for aid in s['art_refs']:
                try:
                    asset = approved_asset(root, p, aid)
                    from art import item_for
                    if item_for(root, aid)['kind'] == 'frame' and asset['file'] != s.get('first_frame'):
                        errors.append(f'{sid} 绑定的首帧已换选，请重新 art.py bind')
                except (ValueError, StopIteration) as e:
                    errors.append(f'{sid} 美术资产 {aid} 未通过或已过期：{e}')
        if p.get('audio_mode') == 'narration':
            if s.get('dialogue'):
                errors.append(f'{sid} 旁白模式请将画外台词写 narration，dialogue 留空，避免强制口型')
            if s.get('narration'):
                from speech import checked_speech
                try:
                    checked_speech(root, p, s)
                except (ValueError, OSError, KeyError) as e:
                    errors.append(f'{sid} 配音需先完成：{e}')
        for d in s.get('dialogue', []):
            if not d.get('text') or d.get('speaker') not in cast | {'VO'}:
                errors.append(f'{sid} 对白或说话人非法')
            if d.get('text') and d['text'] not in s.get('prompt', ''):
                errors.append(f'{sid} 提示词遗漏原台词')
    required = data.get('required_beats', [])
    if not required or len(required) != len(set(required)) or covered != required:
        errors.append('节拍覆盖不完整、重复或顺序不一致')
    script_beats = list(dict.fromkeys(re.findall(r'\bB\d{3,}\b', (root / 'script.md').read_text(encoding='utf-8'))))
    if required != script_beats:
        errors.append('required_beats 与剧本实际节拍编号不一致')
    if shots and all(isinstance(s.get('seconds'), (int, float)) for s in shots):
        total = sum(s['seconds'] for s in shots)
        target = p.get('target_seconds')
        if isinstance(target, (int, float)) and target > 0 and abs(total - target) > target * .2:
            errors.append(f'计划总时长 {total}s 与目标 {target}s 偏差超过 20%，请调整分镜或目标')
    for b in required:
        if not re.search(r'\b' + re.escape(b) + r'\b', (root / 'script.md').read_text(encoding='utf-8')):
            errors.append(f'剧本不存在节拍 {b}')
    return errors


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('command', choices=['init', 'validate', 'fingerprint', 'source-hash', 'export'])
    a.add_argument('project')
    args = a.parse_args()
    if args.command == 'init':
        init(args.project)
        print('项目已初始化；下一步编写 script.md 和 shots.json')
        return
    root, p, data = load(args.project)
    if args.command == 'source-hash':
        print(file_hash(root / 'script.md'))
        return
    errors = validate(root, p, data)
    if errors:
        raise ValueError('\n'.join(errors))
    if args.command == 'fingerprint':
        print(fingerprint(root, p, data))
    elif args.command == 'export':
        from common import preflight
        preflight(root, p, data)
        with lock(root):
            out = root / 'outputs' / 'prompt-pack.md'
            out.write_text('\n\n'.join(f"## {s['id']} · {s['seconds']}s\n\n{s['prompt']}\n\n参考：{', '.join(s.get('references', [])) or '无'}" for s in data['shots']), encoding='utf-8')
        print(out)
    else:
        print('结构检查通过；仍需导演审查和实际视听检查')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as e:
        raise SystemExit(str(e))
