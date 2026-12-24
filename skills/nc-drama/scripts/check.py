"""Initialize, validate and export a small drama project; no API calls."""
import argparse
from pathlib import Path
import re
from common import read, save, load, file_hash, local, fingerprint, lock


def video_config(model=None, resolution="720p"):
    import grok, seedance
    model = model or grok.DEFAULT['model']
    if model in seedance.MODELS:
        config = dict(seedance.DEFAULT, model=model, resolution=resolution)
        seedance.validate_model(config)
    elif model in ('grok-imagine-video-1.5-lite', 'grok-imagine-video-1.5') and resolution in ('480p', '720p', '1080p'):
        config = dict(grok.DEFAULT, model=model, resolution=resolution)
    else:
        raise ValueError('不支持的视频模型或分辨率')
    return config


def init(root, creative_policy="enterprise-v1", *, model=None, resolution="720p"):
    config = video_config(model, resolution)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError('项目目录非空，拒绝覆盖')
    for d in ('assets', 'videos', 'audio', 'outputs'):
        (root / d).mkdir()
    save(root / 'project.json', {'title': root.name, 'target_seconds': 60, 'ratio': '9:16',
         'width': 720, 'height': 1280, 'fps': 24, 'style': '待确定',
         'audio_mode': 'native', 'story_mode': 'dialogue', 'max_shot_seconds': 15, 'characters': [],
         'tts': {'voice': 'zh-CN-XiaoxiaoNeural', 'rate': '+0%', 'lead_seconds': .2, 'tail_seconds': .3},
         'subtitles': {'font': 'PingFang SC', 'font_size': 38, 'max_chars': 16, 'burn': True},
         'bgm': None,
         'review_policy': 'staged', 'creative_policy': creative_policy,
         **({'creative_version': 2, 'film_review': 1, 'shot_design': 1, 'dialogue_edit': 1, 'continuous_takes': 1, 'scene_direction': 1, 'studio_direction': 1, 'art_brief': 2} if creative_policy == 'enterprise-v1' else {})})
    (root / 'source.md').write_text('# 原始故事\n', encoding='utf-8')
    (root / 'script.md').write_text('# 剧本\n\n请编写有 B001 等节拍编号的剧本。\n', encoding='utf-8')
    save(root / 'shots.json', {'schema_version': 1, 'script_sha256': '', 'required_beats': [], 'shots': []})
    save(root / 'tasks.json', {'takes': []})
    save(root / 'reviews.json', {'fingerprint': '', 'preflight': 'pending', 'findings': []})
    save(root / 'workflow.json', {'version': 1, 'plan': None, 'grants': [], 'cuts': [], 'reviews': [], 'history': []})
    save(root / 'provider.json', config)
    save(root / 'assets.json', {'items': []})


def validate(root, p, data):
    errors = []
    from quality import enabled, validate as validate_creative
    try:
        if enabled(p):
            validate_creative(root, p, data, 'director')
    except (ValueError, KeyError, TypeError, OSError) as e:
        errors.append('创作交接：' + str(e))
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
    if p.get('story_mode') not in (None, 'dialogue', 'narrated', 'mixed'):
        errors.append('story_mode只支持dialogue/narrated/mixed')
    if data.get('script_sha256') != file_hash(root / 'script.md'):
        errors.append('剧本已变化或尚未核对：请复查分镜并更新 script_sha256')
    from rehearsal import modern
    from timing import (number, retained_seconds, shot_frames, source_window, timeline_errors,
                        validate_schedule, validate_api_timeline)
    from graphics import validate_graphics
    try:
        errors.extend(timeline_errors(data))
        validate_api_timeline(p, data['shots'])
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        errors.append('时间轴错误：' + str(e))
    post_plan = root / 'post-plan.json'
    if post_plan.exists():
        pending = read(post_plan)
        if pending.get('status') == 'planned_not_implemented' and pending.get('items'):
            errors.append('关键后期仍为自然语言待办，需落实为可执行graphics/voice_schedule，不能直接生成或导出')
    from film_story import review_shots
    shots = review_shots(p, data.get('shots', []))
    if not shots:
        errors.append('分镜为空')
    ids, covered = set(), []
    cast = {c['id'] for c in p.get('characters', [])}
    for s in shots:
        sid = s.get('id', '')
        try:
            duration = retained_seconds(p, s)
            validate_schedule(s, duration)
            validate_graphics(s, duration)
            from timing import picture_events
            picture_events(s, p['fps'])
        except (ValueError, KeyError, TypeError) as e:
            errors.append(sid + ' 后期数据错误：' + str(e))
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
        if p.get('story_mode') == 'dialogue':
            if s.get('narration') or s.get('speech') or s.get('voice_schedule'):
                errors.append(f'{sid} 对白短剧不能保留旁白文字、配音缓存或口播排程')
            if any(d.get('speaker') == 'VO' for d in s.get('dialogue', [])):
                errors.append(f'{sid} 对白短剧不能使用VO叙述者')
        if p.get('audio_mode') != 'narration' and (s.get('speech') or s.get('voice_schedule')):
            errors.append(f'{sid} 非旁白路线仍有旁白缓存/排程，需先迁移归档')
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
            if d.get('delivery') not in (None, 'on_screen', 'offscreen_in_scene'):
                errors.append(f'{sid} 对白delivery必须区分画内/同场画外')
            if 'at' in d or 'until' in d:
                try:
                    # Native dialogue is timed on the source, not the shortened edit.
                    native_source = p.get('audio_mode') == 'native' and (modern(p) or p.get('api_seconds') is not None)
                    limit = number(s['seconds']) if native_source else retained_seconds(p, s)
                    if not 0 <= number(d['at']) < number(d['until']) <= limit + .001:
                        errors.append(f'{sid} 对白计划窗口超出镜段')
                except (KeyError,ValueError,TypeError):
                    errors.append(f'{sid} 对白计划窗口无效')
            if d.get('text'):
                try:
                    from quality import generation_prompt
                    if d['text'] not in generation_prompt(p, s):
                        errors.append(f'{sid} 实际视频提示词正文遗漏原台词')
                except (ValueError, KeyError, TypeError) as e:
                    errors.append(f'{sid} 视频提示词错误：{e}')
    required = data.get('required_beats', [])
    # A script beat may span contiguous shots, with an explicit complete split
    # contract. Legacy one-shot-per-beat inputs remain valid.
    groups = []
    for shot in shots:
        refs = shot.get('beat_refs', [])
        if groups and refs == groups[-1][0] and len(refs) == 1:
            groups[-1][1].append(shot)
        else:
            groups.append((refs, [shot]))
    normalized = []
    for refs, parts in groups:
        normalized.extend(refs)
        split = len(parts) > 1 or any('beat_part' in part for part in parts)
        if split:
            if len(refs) != 1 or any(
                part.get('beat_part') != {'index': index, 'count': len(parts)}
                or any(type(part.get('beat_part', {}).get(key)) is not int for key in ('index', 'count'))
                for index, part in enumerate(parts, 1)
            ):
                errors.append('节拍拆镜契约须为连续且完整的 beat_part index/count：' + str(refs))
    if not required or len(required) != len(set(required)) or normalized != required:
        errors.append('节拍覆盖不完整、重复或顺序不一致')
    script_beats = list(dict.fromkeys(re.findall(r'\bB\d{3,}\b', (root / 'script.md').read_text(encoding='utf-8'))))
    if required != script_beats:
        errors.append('required_beats 与剧本实际节拍编号不一致')
    if shots and all(isinstance(s.get('seconds'), (int, float)) for s in shots):
        if modern(p) or p.get('api_seconds') is not None:
            # Keep source seconds for generation. The target belongs to the
            # edit, whose renderer rounds down each retained span to frames.
            try:
                fps = number(p.get('fps'))
                if fps <= 0:
                    raise ValueError('帧率必须为正数')
                frames = 0
                for shot in shots:
                    source_window(shot)
                    frames += shot_frames(shot, fps)
                total = frames / fps
            except ValueError as exc:
                errors.append('剪辑时长错误：' + str(exc))
                total = None
        else:
            total = sum(s['seconds'] for s in shots)
        target = p.get('target_seconds')
        if total is not None and isinstance(target, (int, float)) and target > 0 and abs(total - target) > target * .2:
            errors.append(f'计划总时长 {total}s 与目标 {target}s 偏差超过 20%，请调整分镜或目标')
    for b in required:
        if not re.search(r'\b' + re.escape(b) + r'\b', (root / 'script.md').read_text(encoding='utf-8')):
            errors.append(f'剧本不存在节拍 {b}')
    return errors


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('command', choices=['init', 'validate', 'fingerprint', 'source-hash', 'export'])
    a.add_argument('project')
    a.add_argument('--model', help='初始化时选择 Grok 或 Seedance 模型 ID')
    a.add_argument('--resolution', default='720p', help='初始化视频分辨率')
    args = a.parse_args()
    if args.command == 'init':
        init(args.project, model=args.model, resolution=args.resolution)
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
            from quality import generation_prompt
            out.write_text('\n\n'.join(f"## {s['id']} · {s['seconds']}s\n\n{generation_prompt(p, s)}\n\n参考：{', '.join(s.get('references', [])) or '无'}" for s in data['shots']), encoding='utf-8')
        print(out)
    else:
        print('结构检查通过；仍需导演审查和实际视听检查')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as e:
        raise SystemExit(str(e))
