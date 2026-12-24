"""Creative contracts and evidence gates. Offline; never claims to judge a film automatically."""
import argparse
import json
import re
import film_story
from common import read, save, load, file_hash, digest, local, lock, stamp
from rehearsal import modern, rehearse, cuts, _spoken_parts
from timing import retained_seconds, retained_window, validate_api_length, picture_events
from audience import validate_audience

POLICY = 'enterprise-v1'
CRITERIA = {
    'script': ('hook', 'causal_escalation', 'character_agency', 'dialogue_subtext',
               'emotional_payoff', 'audience_clarity', 'performability', 'story_engagement', 'dialogue_orality'),
    'director': ('performance_translation', 'sound_dramaturgy', 'prompt_fidelity',
                 'capability_fit', 'continuity', 'timing', 'scene_blocking', 'camera_cut_reason', 'reaction_and_pacing', 'visual_hierarchy'),
}
STORY_FIELDS = ('audience', 'language', 'viewing_promise', 'premise', 'opening_hook',
                'escalation', 'climax', 'payoff', 'emotional_arc')
CHARACTER_FIELDS = ('want', 'fear', 'contradiction', 'relationship', 'speech_pattern', 'voice')
BEAT_FIELDS = ('scene', 'objective', 'opposition', 'action', 'turn', 'consequence')
ACTING_FIELDS = ('intent', 'subtext', 'emotion_from', 'emotion_to', 'trigger', 'behavior')
SOUND_FIELDS = ('ambience', 'foreground', 'music', 'silence', 'bridge')
MARKER = '[PERFORMANCE_AND_SOUND_CONTRACT_V1]'


class DirectionError(ValueError):
    """Rejected director instructions. Nothing has been recorded yet."""


def enabled(p):
    film_story.enabled(p)
    if type(p.get('creative_version',1)) is not int or p.get('creative_version',1) not in (1,2):
        raise ValueError('未知 creative_version')
    value = p.get('creative_policy')
    if value not in (None, POLICY) or (modern(p) and value != POLICY):
        raise ValueError('未知 creative_policy，不能降级绕过创作门槛')
    return value == POLICY


def require_text(obj, fields, label):
    if not isinstance(obj, dict):
        raise ValueError(label + ' 必须为对象')
    for key in fields:
        if not isinstance(obj.get(key), str) or not obj[key].strip():
            raise ValueError(label + '.' + key + ' 缺少具体创作决定')


def beat_ids(root):
    return list(dict.fromkeys(re.findall(r'\bB\d{3,}\b', (root/'script.md').read_text(encoding='utf-8'))))


def contract(root, p):
    if not (root/'creative.json').is_file():
        raise ValueError('缺少 creative.json：先完成剧情、人物与因果节拍方案')
    c = read(root/'creative.json')
    if c.get('version') != 1 or c.get('script_sha256') != file_hash(root/'script.md'):
        raise ValueError('creative.json 未绑定当前剧本，需重新核对因果与表演')
    require_text(c.get('story'), STORY_FIELDS, 'story')
    chars = c.get('characters')
    if not isinstance(chars, list) or any(not isinstance(x, dict) for x in chars):
        raise ValueError('creative.characters 必须为人物对象列表')
    ids = [x.get('id') for x in chars]
    expected = [x['id'] for x in p.get('characters', [])]
    if ids != expected or len(set(ids)) != len(ids):
        raise ValueError('创作人物须按 project.characters 完整对应，不得遗漏配角动机')
    for x in chars:
        require_text(x, CHARACTER_FIELDS, 'character ' + x['id'])
    beats = c.get('beats')
    if not isinstance(beats, list) or any(not isinstance(x, dict) for x in beats):
        raise ValueError('creative.beats 必须为节拍对象列表')
    actual = beat_ids(root)
    if not actual or [x.get('id') for x in beats] != actual:
        raise ValueError('创作节拍须按剧本顺序完整覆盖，不得只写故事梗概')
    if film_story.enabled(p):
        film_story.validate_story(c['story'], actual)
    for b in beats:
        require_text(b, BEAT_FIELDS, b['id'])
    return c


def prompt_block(p, s):
    """Reconstruct old local suffixes for validation. New prompts store only the body."""
    cast = {c['id']: c for c in p.get('characters', [])}
    payload = {'performance': s.get('performance', []), 'dialogue': s.get('dialogue', []),
               'sound': s.get('sound'), 'execution': s.get('execution'), 'cinema': s.get('cinema'),
               'voices': {cid: cast[cid].get('voice', '') for cid in s.get('characters', [])}}
    return MARKER + '\n' + json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)


def _brief_shot(p, s):
    seconds = retained_seconds(p, s) if p.get('api_seconds') is not None else s.get('seconds')
    return type(seconds) in (int, float) and seconds < 2


def prompt_diagnostics(p, s, *, timeline=None):
    """Return narrow, explainable risks; findings are not media or quality proof."""
    findings = []
    try:
        validate_api_length(p, s)
    except ValueError as exc:
        return [dict(shot=s.get('id'), code='window', severity='blocker', evidence=str(exc))]
    body = s['prompt'].split(MARKER, 1)[0] if isinstance(s.get('prompt'),str) else ''
    cast = {c.get('id'): c.get('name', '') for c in p.get('characters', [])}
    for d in s.get('dialogue', []):
        if d.get('delivery', 'on_screen') != 'on_screen' or not d.get('text'):
            continue
        speaker = d.get('speaker', '')
        # Never interpret words inside the dialogue itself as directions.
        directions = body
        for line in s.get('dialogue', []):
            if line.get('text'):
                directions = directions.replace(line['text'], '')
        names = [n for n in (speaker, cast.get(speaker, '')) if n]
        explicit = re.compile(r'(?:全程|始终|一直)(?:保持)?(?:闭嘴|闭口|不说话|不发声)')
        for name in names:
            for match in re.finditer(re.escape(name) + r'[：:，, ]{0,3}' + explicit.pattern, directions):
                prefix = directions[max(0, match.start()-6):match.start()]
                if any(prefix.endswith(x) for x in ('不要求','不要让','避免','禁止','不能让','无需')):
                    continue
                findings.append({'code':'speaker_silent_all_shot','severity':'blocker',
                    'shot':s.get('id'), 'speaker':speaker, 'evidence':name+' 全程闭嘴与画内对白冲突'})
                break
            if findings and findings[-1].get('code') == 'speaker_silent_all_shot' and findings[-1].get('speaker') == speaker:
                break
        notes = d.get('delivery_notes', '')
        if isinstance(notes, str) and re.search(r'嘴闭听完|闭嘴听完|闭口听完', notes):
            findings.append({'code':'speaker_mouth_timing_ambiguous','severity':'warning',
                'shot':s.get('id'), 'speaker':speaker,
                'evidence':'说话人的表演说明含“闭嘴听完”；需明确是听别人说话的时段还是全句闭嘴'})
        if _brief_shot(p, s):
            findings.append({'code':'brief_dialogue_shot','severity':'warning',
                'shot':s.get('id'), 'speaker':speaker,
                'evidence':'对白镜头短于2秒；需按实际台词、表演与切点复核，短镜并非自动失败'})
    if modern(p):
        issues,beats = rehearse(p, s, body)
        findings.extend(issues)
        if not any(x['severity']=='blocker' for x in findings):
            try:
                picture_events(s, p.get('fps', 24))
            except ValueError as exc:
                findings.append(dict(shot=s.get('id'), code='picture_window', severity='blocker', evidence=str(exc)))
        if film_story.enabled(p):
            findings.extend(dict(shot=s.get('id'), code=code, severity='blocker', evidence=issue)
                            for code, issue in film_story.screen_issues(s, body))
        if timeline is not None:
            timeline.extend(beats)
    return findings


def _stage(p, s, body):
    """Compile directions only after validating the author's words and their order."""
    if p.get('shot_design') != 1 or not modern(p):
        return body
    lines = s.get('dialogue', [])
    cast = set(s.get('characters', []))
    names = {c['name'] for c in p.get('characters', []) if c.get('id') in cast and c.get('name')}
    visible = cast | names
    continuous = p.get('continuous_takes') == 1
    if s.get('directed') and p.get('scene_direction') == 1:
        # The saved text already carries actor, voice and movement timings.
        guide = '同一机位连续实拍，不切镜。'
        if not cast:
            guide += '无人空镜。'
        elif any(line.get('delivery') == 'offscreen_in_scene' for line in lines):
            guide += '画外人不入画，听者不跟口型。'
        elif len(cast) == len(names) == 1:
            guide += f'只拍{next(iter(names))}。'
        if (s.get('sound') or {}).get('clean') is True:
            guide += '道具和动作保持安静。'
        guide += '只说引号内的原话。' if lines else '只收环境声。'
        if p.get('studio_direction') == 1 and lines:
            guide += '每句一次，收住尾音后保持现场声。'
        return guide + '无配乐，不叠字幕。\n' + body
    guide = ('同一空间连续实拍，不切镜、不叠化。' if continuous else
             '按本镜设计取景，背景、门窗和反光中不自行添加或复制人物。')
    if len(cast) == len(names) == 1 and lines:
        guide += f'本镜入画的剧情角色只有{next(iter(names))}一人。'
    elif continuous and not cast:
        guide += '无人空镜。'
    if any(d.get('delivery') == 'offscreen_in_scene' for d in lines):
        guide += '画外话只出声，画内听者不代说、不跟口型。'
    if any(d.get('addressee') and d['addressee'] not in visible for d in lines):
        guide += '听者始终留在画框外。' if continuous else '未入画的听者始终留在画框外，只用画内人的视线交代方位。'
    if (s.get('sound') or {}).get('clean') is True:
        guide += ('动作和道具保持安静。' if continuous else
                  '原声只收本镜指定的人声与连续轻环境底声。动作和道具保持安静，特效声后期加。')
    if continuous:
        if p.get('audio_mode', 'native') == 'native':
            guide += '只说指定台词，收完尾音留反应。' if lines else '只收环境声。'
        guide += '无配乐，不叠加字幕。'
    else:
        if lines and p.get('audio_mode', 'native') == 'native':
            guide += '台词只用原声说出，不把话语画成文字。'
        guide += '保留剧情所需的实物标识，全程不叠加字幕、对白框或水印。'
    # Use the same ordered, masked occurrences as the rehearsal. Never edit a
    # spoken phrase, repeat an action, or turn an internal field into dialogue.
    directions, _ = _spoken_parts(body, lines)
    cursor, insertions = 0, []
    for cue in (s.get('execution') or {}).get('cues', []):
        i = directions.find(cue['cue'], cursor)
        if i < 0:
            break
        cursor = i + len(cue['cue'])
        if cue.get('land') is True:
            insertions.append((i, f"到第{cue['until']:g}秒时，"))
    for i, text in reversed(insertions):
        body = body[:i] + text + body[i:]
    return guide + '\n' + body


def generation_prompt(p, s):
    return _stage(p, s, _validated_text(p,s,prompt_diagnostics(p,s)))


def _validated_text(p,s,checks):
    """Return only the authored model prompt; the audit contract stays local.

    Validate the suffix before stripping it so corrupted or stale metadata cannot
    silently change the request. Legacy prompts without a suffix remain intact.
    """
    prompt = s.get('prompt', '')
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('视频提示词为空')
    if MARKER in prompt:
        if prompt.count(MARKER) != 1 or not prompt.endswith(prompt_block(p, s)):
            raise ValueError('表演/声音契约已损坏或过期，不能提交视频请求')
        body = prompt.split(MARKER, 1)[0].rstrip()
    else:
        body = prompt.rstrip()
    if not body:
        raise ValueError('缺少实际视频提示词正文')
    for dialogue in s.get('dialogue', []):
        if dialogue.get('text') and dialogue['text'] not in body:
            raise ValueError('实际视频提示词正文遗漏原台词，审查契约不能替代')
    blockers = [f for f in checks if f['severity'] == 'blocker']
    if blockers:
        raise ValueError(str(s.get('id',''))+' '+blockers[0]['evidence'])
    return body


def _plan(root):
    if root is None or not (root/'workflow.json').is_file():
        return None
    return read(root/'workflow.json').get('plan')


def _screen_plan(root, p, data, *, complete=False):
    creative = contract(root, p)
    story = creative['story']
    shots = film_story.review_shots(p, data['shots'])
    if complete:
        refs = list(dict.fromkeys(b for shot in shots for b in shot.get('beat_refs', [])))
        if refs != [beat['id'] for beat in creative['beats']]:
            raise ValueError('全片导演审查须按顺序覆盖全剧本节拍')
    board = read(root/'shots.json').get('shots') if not complete and (root/'shots.json').exists() else None
    board = film_story.review_shots(p, board or [])
    reveals = film_story.validate_arc(p, story, shots, board=board, complete=complete)
    plan = dict(viewing_promise=story['viewing_promise'], expectation=story['expectation'],
                effect=story['effect'], arc=story['arc'], reveals=reveals)
    if story.get('callbacks'):
        plan['callbacks'] = film_story.validate_callbacks(p, story, shots, board=board, complete=complete)
    return plan


def validate_edges(root,p,data, *, complete=False):
    if modern(p) and root is not None:
        if film_story.enabled(p):
            _screen_plan(root,p,data,complete=complete)
        findings,_ = cuts(data,_plan(root),check_body=True)
        if findings:
            raise ValueError(findings[0]['evidence'])


def _design_notes(p, shot):
    """Show concrete planning conflicts on the existing audit. No additional review."""
    marks = picture_events(shot, p.get('fps',24))
    start, end = retained_window(p, shot)
    cues = shot.get('execution', {}).get('cues', [])
    lines = shot.get('dialogue', [])
    critical = [dict(result=c['cue'], by=c['until'], seconds_before_cut=round(end-c['until'], 4))
                for c in cues if c.get('land') is True]
    notes = []
    # A busy shot can still work. Advise the existing rehearsal, never gate it.
    speakers = {d.get('speaker') for d in lines}
    if len(cues) >= 5 and (len(speakers)>1 or len(cues) >= end-start):
        notes.append(('crowded_action', '本镜有%d个动作和%d句对白。优先留住引起下一拍的动作，能在开镜前完成的移到起幅。' %
                      (len(cues), len(lines))))
    if (shot.get('sound') or {}).get('clean') is True and not shot.get('sfx'):
        notes.append(('clean_track', '本镜只收人声与底声。需有事件声时把获准的音源落在 sfx，刻意留白可保持现状。'))
    directions, _ = _spoken_parts(shot['prompt'].split(MARKER,1)[0], lines)
    if re.search(r'画外[^。！？；，\n]{0,10}(?:低头|转身|抬手|伸手|点头|皱眉|抬眼|摇头|眨眼|整理|弯腰|走到)', directions):
        notes.append(('offscreen_action', '画外人带有可见动作。只留声源或画内反应，把需要看见的动作留给入画镜。'))
    if marks:
        stop = start + min(marks.values()) / p.get('fps',24)
        if any(c['until'] > stop+1e-6 for c in cues):
            notes.append(('covered_action', '定格或黑场会盖住计划动作，先让动作落定。'))
        if p.get('audio_mode') == 'native' and any(d.get('delivery','on_screen') == 'on_screen'
                and d['until'] > stop+1e-6 for d in lines):
            notes.append(('covered_speech', '画内台词延伸到静止画面之后，核对口型收尾或明确画外声源。'))
    elif any(re.search('画面定格|定格在|切黑并|收至全黑', c['cue']) for c in cues):
        notes.append(('picture_direction', '精确停格或切黑请安排在 edit.freeze_at 或 edit.black_at，原片只演到稳定状态。'))
    result = {}
    if critical:
        result['landings'] = critical
    if marks:
        result['picture_frames'] = marks
    return result, [dict(shot=shot['id'], severity='warning', code=k, evidence=v) for k,v in notes]


def audit_prompts(root, p, data):
    from grok import compose_prompt, validate_duration
    config = read(root/'provider.json') if (root/'provider.json').is_file() else {}
    findings, shots = [], []
    for shot in data['shots']:
        timeline = []
        checks = prompt_diagnostics(p,shot,timeline=timeline)
        findings.extend(checks)
        text = None
        try:
            if modern(p) and config.get('kind') in ('grok','seedance'):
                validate_duration(shot.get('seconds'))
            text = _stage(p,shot,_validated_text(p,shot,checks))
            if config.get('kind') in ('grok','seedance'):
                dict_style = p.get('style')
                if dict_style and shot.get('first_frame') and not modern(p):
                    findings.append(dict(shot=shot['id'],code='global_style',severity='warning',
                        evidence='旧版在每镜前拼入同一项目风格，核对其中是否泄露了后镜的动作、状态或声音'))
                text = compose_prompt(p,shot,text)
        except ValueError as exc:
            if not any(x['severity']=='blocker' for x in checks):
                findings.append(dict(shot=shot['id'],code='prompt',severity='blocker',evidence=str(exc)))
        row = dict(id=shot['id'], seconds=shot.get('seconds'), prompt=text, timeline=timeline)
        if text and modern(p):
            details, notes = _design_notes(p, shot)
            row.update(details)
            findings.extend(notes)
        shots.append(row)
    problems, edges = cuts(data,_plan(root),check_body=modern(p))
    if modern(p):
        findings.extend(problems)
        for edge in edges:
            match = edge.get('match')
            if (edge.get('type')=='continuous' and isinstance(match,str)
                    and re.search('(?:自己|自身|他|她|你|我)的?[左右](?:侧|边|方)', match)):
                findings.append(dict(shot=edge['from'] if edge.get('end_state') else edge['to'],
                    code='relative_side',severity='warning',
                    evidence=f"{edge['from']}→{edge['to']} 的「{match}」依赖人物朝向。用固定物或持物人写同一结果，两镜分别标出画面方位。"))
    extra = {}
    if film_story.enabled(p):
        try:
            extra['screen_plan'] = _screen_plan(root,p,data)
            extra['screen_plan']['coverage'] = film_story.coverage(p, data['shots'])
            reveals = extra['screen_plan']['reveals']
            extra['screen_plan']['exchanges'] = film_story.exchanges(
                p, data['shots'], coverage_rows=extra['screen_plan']['coverage'],
                prompts={s['id']: s['prompt'] for s in shots})
            if (len(reveals) == len(film_story.ROLES)
                    and all(r['track'] == 'hold' and r['shot'] == reveals[0]['shot'] for r in reveals)):
                findings.append(dict(shot=reveals[0]['shot'], code='static_arc', severity='warning',
                    evidence='开场、转折、回报都指向同镜保持画面。观众从哪一刻获得新信息？核实声音、人物选择或画面细节，静景本身可以成立。'))
        except (ValueError, TypeError, KeyError, OSError) as exc:
            findings.append(dict(shot=None, code='story_arc', severity='blocker', evidence=str(exc)))
    return dict(findings=findings, shots=shots, cuts=edges, **extra,
                note='以下为当前请求文本和计划时间。空白请求需先解决阻断。核对动作、说听与两侧接点，实片仍须连看和听辨。')


def validate_direction(p, data, *, root=None, complete=False):
    from grok import validate_duration
    builtin_video = (modern(p) and root is not None and (root/'provider.json').is_file()
            and read(root/'provider.json').get('kind') in ('grok','seedance'))
    for c in p.get('characters', []):
        require_text(c, ('voice',), 'project character ' + c['id'])
    for s in data.get('shots', []):
        sid = s['id']
        if builtin_video:
            try:
                validate_duration(s.get('seconds'))
            except ValueError as exc:
                raise ValueError(sid + ' ' + str(exc)) from exc
        acting = s.get('performance')
        if not isinstance(acting, list) or any(not isinstance(x, dict) for x in acting):
            raise ValueError(sid + ' 缺少人物表演方案 performance')
        ids = [a.get('character') for a in acting]
        if len(set(ids)) != len(ids) or set(ids) != set(s.get('characters', [])):
            raise ValueError(sid + ' 说话者与听者都须有表演方案；无人物镜写空列表')
        for a in acting:
            require_text(a, ACTING_FIELDS, sid + ' performance')
        require_text(s.get('cinema'), ('scene', 'dramatic_change', 'staging', 'camera_motivation', 'cut_motivation', 'reaction_time', 'screen_treatment'), sid + ' cinema')
        if s.get('dialogue') and _brief_shot(p, s):
            require_text(s['cinema'], ('short_shot_reason',), sid + ' cinema')
        require_text(s.get('sound'), SOUND_FIELDS, sid + ' sound')
        require_text(s.get('execution'), ('strategy', 'fallback', 'capability_evidence'), sid + ' execution')
        if s['execution'].get('risk') not in ('low', 'medium', 'high'):
            raise ValueError(sid + ' execution.risk 需为 low/medium/high')
        if s['execution']['risk'] == 'high':
            raise ValueError(sid + ' 为高风险未拆解镜头：先拆镜或落实可执行合成，不准带风险批量抽卡')
        for d in s.get('dialogue', []):
            require_text(d, ('addressee', 'intent', 'delivery_notes', 'listener_reaction'), sid + ' dialogue')
        generation_prompt(p, s)  # Validate the exact body sent before director assessment.
    validate_edges(root,p,data,complete=complete)



def validate(root, p, data, stage, *, complete=False):
    if stage != 'director' or not film_story.enabled(p):
        contract(root, p)
    if stage == 'director':
        try:
            validate_direction(p, data, root=root, complete=complete)
        except ValueError as exc:
            raise DirectionError(str(exc)) from exc


def binding(root, p, data, stage):
    from review import stage_fingerprint
    payload = {'policy': POLICY, 'stage': stage, 'input': stage_fingerprint(root, p, data, stage),
               'provider': read(root/'provider.json') if stage == 'director' else None}
    if modern(p):
        payload['creative_version'] = 2
    return digest(payload)


def assessment_status(root, p, data, stage):
    if not enabled(p):
        return 'legacy'
    try:
        validate(root, p, data, stage, complete=True)
        reports = read(root/'creative-reviews.json').get('history', []) if (root/'creative-reviews.json').exists() else []
        latest = next((r for r in reversed(reports) if r['stage'] == stage), None)
        if not latest:
            return 'pending'
        if latest['binding'] != binding(root, p, data, stage):
            return 'stale'
        if latest['verdict'] == 'pass':
            validate_audience(root,p,latest)
            valid_refs = set(beat_ids(root)) if stage == 'script' else {s['id'] for s in data['shots']}
            seen = set()
            for key in CRITERIA[stage]:
                item = latest.get('checks', {}).get(key, {})
                evidence = item.get('evidence', [])
                if item.get('status') != 'pass' or not isinstance(evidence, list) or not evidence:
                    return 'stale'
                for entry in evidence:
                    require_text(entry, ('ref', 'observation'), key)
                    if entry['ref'] not in valid_refs:
                        return 'stale'
                    seen.add(entry['ref'])
            if valid_refs - seen:
                return 'stale'
        return latest['verdict']
    except (ValueError, KeyError, TypeError, OSError):
        return 'stale'


def require_assessment(root, p, data, stage):
    if enabled(p) and assessment_status(root, p, data, stage) != 'pass':
        raise ValueError(stage + ' 创作审查未通过或已过期：先 quality.py assess，空findings/通用note不能替代')


def assess(root, p, data, report):
    if not enabled(p):
        raise ValueError('先 quality.py enable 显式迁移，旧审查不冒充企业创作门槛')
    stage = report.get('stage')
    if stage not in CRITERIA or report.get('verdict') not in ('pass', 'fail'):
        raise ValueError('创作审查需 script/director 和 pass/fail')
    if report['verdict'] == 'pass':
        validate(root, p, data, stage, complete=True)
        validate_audience(root,p,report)
    current = binding(root, p, data, stage)
    if report.get('binding') != current:
        raise ValueError('审查输入版本不符；用 quality.py binding 获取当前版本，不能给旧稿补pass')
    if report.get('reviewer') not in ('codex', 'user'):
        raise ValueError('记录真实reviewer，不虚构独立专家')
    require_text(report, ('summary',), 'assessment')
    if not isinstance(report.get('checks', {}), dict) or not isinstance(report.get('findings', []), list) or any(not isinstance(f, dict) for f in report.get('findings', [])):
        raise ValueError('checks需为对象，findings需为问题对象列表')
    if report['verdict'] == 'pass':
        refs = set(beat_ids(root)) if stage == 'script' else {s['id'] for s in data['shots']}
        seen = set()
        for key in CRITERIA[stage]:
            item = report.get('checks', {}).get(key, {})
            evidence = item.get('evidence', [])
            if item.get('status') != 'pass' or not isinstance(evidence, list) or not evidence:
                raise ValueError('未完成创作检查 ' + key)
            for e in evidence:
                require_text(e, ('ref', 'observation'), key)
                if e['ref'] not in refs:
                    raise ValueError(key + ' 引用了不存在的节拍/镜号')
                seen.add(e['ref'])
        if refs - seen:
            raise ValueError('创作审查未覆盖全部节拍/镜头：' + ', '.join(sorted(refs-seen)))
        if any(f.get('severity') in ('major', 'blocker') and f.get('status', 'open') != 'resolved'
               for f in report.get('findings', [])):
            raise ValueError('存在未解决重大创作问题')
    store = read(root/'creative-reviews.json') if (root/'creative-reviews.json').exists() else {'history': []}
    entry = dict(report, at=stamp())
    store['history'].append(entry)
    save(root/'creative-reviews.json', store)
    return entry


def enable(root, p):
    # No fabrication of a dossier or review; previous input-bound passes become stale.
    enabled(p)
    p['creative_policy'] = POLICY
    p['review_policy'] = 'staged'
    save(root/'project.json', p)


def compile_prompts(root, p, data):
    if not enabled(p):
        raise ValueError('先启用 enterprise-v1')
    contract(root, p)
    import copy
    updated = copy.deepcopy(data)
    for s in updated['shots']:
        # An explicit compile may migrate a *validated* legacy suffix. Normal
        # reads and submissions never rewrite a project or its old fingerprints.
        if (p.get('scene_direction') == 1 and p.get('audio_mode', 'native') == 'native'
                and (not s.get('prompt') or s.get('directed'))):
            from scene_direction import render
            s.update(render(p, s))
        s['prompt'] = _validated_text(p, s, prompt_diagnostics(p, s))
    validate_direction(p, updated, root=root)
    save(root/'shots.json', updated)



def metrics(root, p, data):
    """Current-input cohort only. Pending/uninspected requests stay in the denominator."""
    from common import inputs
    from workflow import require_take_review
    tasks = read(root/'tasks.json')['takes']
    attempted = first_pass = reviewed_first = approved_shots = total = unknown = 0
    for shot in data['shots']:
        cohort = [t for t in tasks if t.get('shot_id') == shot['id'] and t.get('fingerprint') == inputs(root,p,shot)]
        if not cohort:
            continue
        attempted += 1
        total += len(cohort)
        unknown += sum(t.get('status') in ('submitting','submission_unknown') for t in cohort)
        good = []
        for t in cohort:
            try:
                require_take_review(root,p,shot,t)
                good.append(t['id'])
            except (ValueError, KeyError, TypeError, OSError, StopIteration):
                pass
        first = cohort[0]
        # An actual fail receipt also counts toward review coverage.
        from workflow import state, take_binding
        try:
            b = take_binding(root,p,shot,first)
            w = state(root)
            receipt = next((r for r in reversed(w.get('reviews',[])) if r.get('kind')=='take' and r.get('take')==first['id']),None)
            if receipt and receipt.get('binding')==b and receipt.get('revision')==w.get('revision'):
                reviewed_first += 1
        except (ValueError, KeyError, OSError):
            pass
        first_pass += first['id'] in good
        approved_shots += bool(good)
    return {'cohort':'current generation input per shot; first persisted request including failures/unknowns',
            'shots_total':len(data['shots']), 'attempted_shots':attempted, 'requests':total,
            'unknown_requests':unknown, 'first_requests_reviewed':reviewed_first,
            'first_requests_passed':first_pass, 'shots_with_passing_take':approved_shots,
            'first_request_pass_rate':first_pass/attempted if attempted else None,
            'first_request_review_coverage':reviewed_first/attempted if attempted else None,
            'limitation':'未审查仍留在分母；版本变更会改变队列。逐镜通过不代表整片通过；不能据此宣称跨项目成片率。'}


def _selected_shots(root, data, requested):
    """Keep the real board order and both cuts. Never construct a new adjacency."""
    board = data['shots']
    ids = [s.get('id') for s in board]
    if (not requested or not all(isinstance(sid, str) and sid.strip() for sid in ids)
            or len(set(ids)) != len(ids) or len(set(requested)) != len(requested)
            or requested[0] not in ids):
        raise ValueError('--shots 需要真实、唯一的镜号')
    start = ids.index(requested[0])
    end = start + len(requested)
    if ids[start:end] != requested:
        raise ValueError('--shots 镜号必须存在且按片序连续，不得错序或跳镜')

    selected = set(requested)
    links = (_plan(root) or {}).get('handoffs', [])
    if not isinstance(links, list) or not all(isinstance(h, dict) for h in links):
        raise ValueError('handoffs 需要按片序列出相邻接切')
    touching = [h for h in links if h.get('from') in selected or h.get('to') in selected]
    frame = ids[max(0, start-1):end+1]
    if [(h.get('from'), h.get('to')) for h in touching] != list(zip(frame, frame[1:])):
        raise ValueError('缺少或错排本段及相邻镜头的 handoffs，不能跳过真实接切')
    # cuts() checks the selected prompts and states. Neighbours may still be
    # paper plans, so check an available boundary state without demanding a prompt.
    boundaries = {}
    if start:
        boundaries[ids[start-1]] = board[start-1].get('end_state')
    if end < len(ids):
        boundaries[ids[end]] = board[end].get('start_state')
    for link in touching:
        left, right = link['from'], link['to']
        require_text(link, ('type',), f'{left}→{right}')
        if link['type'] == 'continuous':
            match = link.get('match')
            for sid, key in ((left, 'end_state'), (right, 'start_state')):
                state = boundaries.get(sid)
                if state and match and match not in state:
                    raise ValueError(f'{left}→{right} 相邻镜头 {key} 与接切状态「{match}」不符')
    return dict(data, shots=board[start:end]), boundaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('enable', 'validate', 'compile', 'binding', 'assess', 'metrics', 'audit-prompts'))
    parser.add_argument('project')
    parser.add_argument('--stage', choices=CRITERIA)
    parser.add_argument('--shots', nargs='+', action='extend', metavar='ID',
                        help='按片序指定连续镜号，仅供导演验证及提示词诊断，不能登记全片通过')
    parser.add_argument('--file', help='项目内创作审查JSON路径')
    args = parser.parse_args()
    if args.shots is not None:
        if args.file is not None or not ((args.command == 'validate' and args.stage == 'director')
                                         or (args.command == 'audit-prompts' and args.stage is None)):
            parser.error('--shots 只可用于 validate --stage director 或 audit-prompts')
        root, p, data = load(args.project)
        selected, boundaries = _selected_shots(root, data, args.shots)
        note = '仅供所选镜头诊断，不代表全片通过，不登记审查结果。'
        if args.command == 'validate':
            validate(root, p, selected, 'director')
            print('、'.join(args.shots) + ' 结构已核对。' + note)
        else:
            if not film_story.enabled(p):  # Film story audits read the full contract in _screen_plan.
                contract(root, p)
            report = audit_prompts(root, p, selected)
            for cut in report['cuts']:
                if cut['from'] in boundaries:
                    cut['end_state'] = boundaries[cut['from']]
                if cut['to'] in boundaries:
                    cut['start_state'] = boundaries[cut['to']]
            report['scope'] = dict(shots=args.shots, diagnostic_only=True)
            report['note'] = note + report['note']
            print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    args.stage = args.stage or 'script'
    root, p, data = load(args.project)
    if args.command == 'audit-prompts':
        print(json.dumps(audit_prompts(root,p,data),ensure_ascii=False,indent=2))
    elif args.command == 'metrics':
        print(json.dumps(metrics(root,p,data),ensure_ascii=False,indent=2))
    elif args.command == 'binding':
        print(binding(root, p, data, args.stage))
    elif args.command == 'validate':
        validate(root, p, data, args.stage)
        print('创作交接结构通过；不代表戏剧质量或视听质量通过')
    else:
        with lock(root):
            if args.command == 'enable':
                enable(root, p)
            elif args.command == 'compile':
                compile_prompts(root, p, data)
            else:
                if not args.file:
                    raise ValueError('assess 需要 --file')
                assess(root, p, data, read(local(root, args.file)))
        print(args.command + ' 已完成；不调用生成API')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as error:
        raise SystemExit(str(error))
