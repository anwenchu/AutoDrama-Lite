"""Tie the script's viewer promise to the audible or visible beats in the cut.

Checks here verify provenance and order. Whether a surprise lands is a viewing
decision, never a consequence of these fields being present.
"""
import re

from rehearsal import _spoken_parts
from timing import retained_window, shot_frames, validate_schedule


ROLES = ('hook', 'turn', 'payoff')
SCRIPT_CHECKS = dict(zip(('hook', 'causal_escalation', 'emotional_payoff'), ROLES))


class ReviewProject(dict):
    """Ephemeral validated refs, never accepted from JSON or included in hashes."""
    def __init__(self, project, refs):
        super().__init__(project)
        self.refs = refs


def review_shots(project, shots):
    if not isinstance(project, ReviewProject) or not project.refs:
        return shots
    result = []
    for shot in shots:
        pair = project.refs.get(shot.get('id'))
        if pair:
            # The scoped preflight can already have projected a complete segment.
            if shot.get('beat_refs') not in pair:
                raise ValueError('节拍引用在核对后已变化')
            shot = dict(shot, beat_refs=pair[1])
        result.append(shot)
    return result


def enabled(project):
    if 'film_review' not in project:
        return False
    version = project['film_review']
    if (type(version) is not int or version != 1 or project.get('creative_version') != 2
            or project.get('creative_policy') != 'enterprise-v1'):
        raise ValueError('film_review 仅支持 enterprise-v1、creative_version=2 下的整数 1')
    return True


def _phrase(value):
    return value.strip() if isinstance(value, str) and re.search(r'[^\W_]', value) else ''


def validate_story(story, beat_ids):
    if not isinstance(story, dict):
        raise ValueError('缺少 creative.story')
    decisions = set()
    for key in ('viewing_promise', 'expectation', 'effect'):
        phrase = _phrase(story.get(key))
        if not phrase or phrase in decisions:
            raise ValueError(f'story.{key} 请分别写明观看承诺、转折前的预判和题材想带来的感受')
        decisions.add(phrase)
    arc = story.get('arc')
    if not isinstance(arc, dict) or set(arc) != set(ROLES):
        raise ValueError('story.arc 需要 hook、turn、payoff 三个剧本节拍编号')
    beats = list(beat_ids)
    previous = 0
    for role in ROLES:
        ref = arc[role]
        if not isinstance(ref, str) or ref not in beats:
            raise ValueError(f'story.arc.{role} 未指向当前剧本节拍')
        index = beats.index(ref)
        if index < previous:
            raise ValueError('story.arc 须按剧本呈现开头、转折、回报，允许同拍')
        previous = index
    _callback_specs(story, beats)


def screen_issues(shot, body):
    """A short shared phrase is enough. Do not send the local treatment to the model."""
    directions, _ = _spoken_parts(body, shot.get('dialogue', []))
    cinema = shot.get('cinema') or {}
    focus = _phrase(cinema.get('focus'))
    if not focus or focus not in directions or not any(
            focus in _phrase(place) for place in (shot.get('visual'), cinema.get('staging'))):
        yield 'focus', 'cinema.focus 须引用 visual 或 cinema.staging 中的取景重点，同一短语也要出现在实际画面指令中'
    actors = shot.get('performance') or []
    if set(shot.get('characters', [])) != {a.get('character') for a in actors}:
        yield 'behavior', '每名画内人物都需一处可见行为，包括听者'
    for actor in actors:
        who = actor.get('character')
        behavior = _phrase(actor.get('behavior'))
        if not behavior or behavior not in directions:
            yield 'behavior', f'{who} 的 performance.behavior 须摘取实际指令中的一处可见表演，台词中的字眼不能替代'


def _events(project, shot, phrase):
    """Yield local *edited* times. Never invent a timestamp for unscheduled sound."""
    start, end = retained_window(project, shot)
    execution = shot.get('execution', {})
    native = project.get('audio_mode', 'native') == 'native'
    for key, rows, shift in [('cue', execution.get('cues', []), start),
                             ('text', shot.get('dialogue', []), start if native else 0)]:
        for row in rows:
            yield ('action' if key == 'cue' else 'dialogue', row[key],
                   round(row['at'] - shift, 9), round(row['until'] - shift, 9))
    body = shot.get('prompt', '').split('[PERFORMANCE_AND_SOUND_CONTRACT_V1]', 1)[0]
    directions, _ = _spoken_parts(body, shot.get('dialogue', []))
    hold = _phrase(execution.get('hold'))
    if hold and hold in directions:
        yield 'hold', hold, 0, end-start
    if native:
        foreground = _phrase(shot.get('sound', {}).get('foreground'))
        if phrase in foreground and phrase in directions and start == 0 and end == shot['seconds']:
            # Don't assume an untimed sound survives a trim.
            yield 'sound', foreground, None, None
    if project.get('audio_mode') == 'narration':
        validate_schedule(shot, end-start)
        for row in shot.get('voice_schedule') or []:
            yield 'narration', row['text'], row['at'], row['until']
    for row in shot.get('sfx', []):
        if (_phrase(row.get('cue')) and _phrase(row.get('file')) and 0 < row.get('gain', .6) <= 2
                and 0 <= row.get('at', -1) < end-start):
            yield 'sfx', row['cue'], row['at'], None


def _related(shots, board):
    """Include only sibling shots splitting the same beat, never unrelated scenes."""
    local = {s['id']: s for s in shots}
    refs = {b for s in shots for b in s.get('beat_refs', [])}
    siblings = [s for s in board or [] if s['id'] not in local and 'beat_part' in s
                and refs.intersection(s.get('beat_refs', []))]
    if not siblings:
        return shots
    # A board being edited can contain stale entries. Always use caller versions.
    order = {s['id']: i for i, s in enumerate(board)}
    return sorted([*shots, *siblings], key=lambda s: order.get(s['id'], len(order)))


def validate_arc(project, story, shots, *, board=None, complete=False):
    """Match each covered story function to one retained, staged cue, in order.

    validate_story and the normal shot rehearsal check the source data first.
    A scoped preflight may own only one part of a split beat. Once all its
    siblings exist, their reveals are checked together.
    """
    arc = story['arc']
    related = _related(shots, board)
    assigned = {}
    # A managed preflight strips cross-segment beat_part for local order checks.
    # Recover its declared count, never its creative fields, from the board.
    counts = {s['id']: s.get('beat_part', {}).get('count', 1) for s in board or []}
    for i, shot in enumerate(related):
        reveal = shot.get('cinema', {}).get('reveal', {})
        if not isinstance(reveal, dict):
            raise ValueError(f"{shot['id']} cinema.reveal 须为按功能标注的短语对象")
        for role, value in reveal.items():
            if role not in arc or arc[role] not in shot.get('beat_refs', []):
                raise ValueError(f"{shot['id']} cinema.reveal.{role} 与本镜引用的剧本节拍不符")
            if role in assigned:
                raise ValueError(f"{shot['id']} cinema.reveal.{role} 重复，请标出观众第一次获知的那一镜")
            assigned[role] = (i, shot, _phrase(value))
    result = []
    last_shot, last_at = -1, 0
    for role in ROLES:
        beat = arc[role]
        parts = [s for s in related if beat in s.get('beat_refs', [])]
        if role not in assigned:
            if not complete and (not parts or any(
                    s.get('beat_part', {}).get('count', counts.get(s['id'], 1)) > len(parts) for s in parts)):
                continue
            raise ValueError(f'{beat} 缺少 cinema.reveal.{role}，请定位承担这一拍的可见动作、对白、声音或静景')
        i, shot, phrase = assigned[role]
        sid = shot['id']
        if i != last_shot:
            last_at = 0
        candidates = []
        for track, text, at, until in _events(project, shot, phrase):
            if not phrase or phrase not in text:
                continue
            candidates.append(dict(role=role, beat=beat, shot=sid, track=track, cue=phrase,
                                   at=at, until=until))
        if not candidates:
            raise ValueError(f'{sid} cinema.reveal.{role}「{phrase}」没有对应的排演动作、对白、声音或保持画面')
        timed = sorted((c for c in candidates if c['at'] is not None), key=lambda c: c['at'])
        found = next((c for c in (timed or candidates) if c['at'] is None or c['at'] >= last_at), None)
        if i < last_shot or found is None:
            raise ValueError(f'{sid} cinema.reveal.{role} 在剪入的镜头与时间顺序中早于前一项，请核对揭示时机')
        last_shot = i
        if found['at'] is not None:
            last_at = found['at']
        if any(s['id'] == sid for s in shots):
            result.append(found)
    return result


def _callback_specs(story, beats):
    """A motif is optional. A declared pair must describe two distinct beats."""
    rows = story.get('callbacks', [])
    if not isinstance(rows, list):
        raise ValueError('story.callbacks 须为数组，没有跨场呼应可省略')
    order = {b: i for i, b in enumerate(beats)}
    seen = set()
    for i, row in enumerate(rows):
        label = f'story.callbacks[{i}]'
        if not isinstance(row, dict) or not all(_phrase(row.get(k)) for k in
                ('setup', 'payoff', 'setup_cue', 'payoff_cue', 'change')):
            raise ValueError(f'{label} 请标明 setup、payoff、setup_cue、payoff_cue 和第二次的变化 change')
        a, b = row['setup'], row['payoff']
        if a not in order or b not in order or order[a] >= order[b]:
            raise ValueError(f'{label} 铺垫与回收须按当前剧本顺序引用不同节拍')
        key = a, b, row['setup_cue'].strip(), row['payoff_cue'].strip()
        if key in seen:
            raise ValueError(f'{label} 重复登记同一组呼应')
        seen.add(key)


def validate_callbacks(project, story, shots, *, board=None, complete=False):
    """Bind only covered beats. Times are relative to each planned edit, not observations."""
    if not story.get('callbacks'):
        return []
    related = _related(shots, board)
    local = {s['id'] for s in shots}
    counts = {s['id']: s.get('beat_part', {}).get('count', 1) for s in board or []}
    groups = {}
    for i, shot in enumerate(related):
        for beat in shot.get('beat_refs', []):
            groups.setdefault(beat, []).append((i, shot))

    def locate(beat, phrase):
        parts = groups.get(beat, [])
        if not complete and (not parts or any(
                s.get('beat_part', {}).get('count', counts.get(s['id'], 1)) > len(parts)
                for _, s in parts)):
            return None
        matches = []
        for i, shot in parts:
            start, stop = retained_window(project, shot)
            for track, text, at, until in _events(project, shot, phrase):
                if phrase not in text:
                    continue
                if at is not None and not (0 <= at < stop-start and
                        (until is None or at < until <= stop-start+1e-7)):
                    continue
                matches.append((i, dict(beat=beat, shot=shot['id'], track=track,
                                        cue=phrase, at=at, until=until)))
        if len(matches) != 1:
            reason = '未在剪入的排演中找到' if not matches else '对应多处，请用更明确的连续短语定位'
            raise ValueError(f'跨场呼应 {beat}「{phrase}」{reason}')
        return matches[0]

    result = []
    for index, row in enumerate(story['callbacks']):
        pair = {role: locate(row[role], row[role+'_cue'].strip()) for role in ('setup', 'payoff')}
        if pair['setup'] and pair['payoff']:
            (a, first), (b, second) = pair['setup'], pair['payoff']
            if a > b or (a == b and (first['at'] is None or second['at'] is None
                                    or first['at'] >= second['at'])):
                raise ValueError(f'跨场呼应 {row["setup"]} → {row["payoff"]} 须在剪后有可区分的先后顺序')
        entry = {role: v[1] if v and v[1]['shot'] in local else None for role, v in pair.items()}
        result.append(dict(index=index, change=row['change'], **entry))
    return result


def coverage(project, shots):
    """Project this scope's paper direction, without inferring execution or adding checks."""
    def fields(item, keys):
        return {key: item.get(key) for key in keys} if isinstance(item, dict) else {}

    rows, cursor = [], 0
    fps = project.get('fps')
    for shot in shots:
        row = dict(shot=shot['id'], basis='paper_plan', camera=shot.get('camera'), visual=shot.get('visual'))
        # A segment audit starts at frame zero of the requested scope. Never
        # infer full-film time or recover a missing duration from another shot.
        try:
            frames = shot_frames(shot, fps)
        except (ValueError, KeyError, TypeError, OverflowError):
            frames, cursor = None, None
        row['scope_frames'] = None
        if cursor is not None:
            row['scope_frames'] = dict(fps=fps, start=cursor, end_exclusive=cursor+frames)
            cursor += frames
        row.update(fields(shot.get('cinema'), ('scene', 'focus', 'staging', 'dramatic_change',
                                               'camera_motivation', 'cut_motivation', 'reaction_time')))
        actors = shot.get('performance')
        row['performance'] = [fields(actor, ('character', 'trigger', 'behavior', 'emotion_from', 'emotion_to'))
                              for actor in actors if isinstance(actor, dict)] if isinstance(actors, list) else []
        row['sound'] = fields(shot.get('sound'), ('ambience', 'foreground', 'music', 'silence', 'bridge'))
        rows.append(row)
    return rows


def exchanges(project, shots, *, prompts=None, coverage_rows=None):
    """Compare words, visible listeners and timing. No claim of actual performance."""
    rows = []
    if coverage_rows is None:
        coverage_rows = coverage(project, shots)
    for shot, view in zip(shots, coverage_rows):
        if not shot.get('dialogue'):
            continue
        start, end = retained_window(project, shot)
        native = project.get('audio_mode', 'native') == 'native'
        shift = start if native else 0
        frames = view['scope_frames']
        origin = frames['start'] / frames['fps'] if frames else None
        body = (prompts or {}).get(shot['id'])
        directions = _spoken_parts(body, shot['dialogue'])[0] if body and native else None
        cues = shot.get('execution', {}).get('cues', [])
        people = {a['character']: _phrase(a.get('behavior')) for a in shot.get('performance', [])}
        for n, line in enumerate(shot['dialogue'], 1):
            a, b = line['at'] - shift, line['until'] - shift
            # A character may have been busy before the line. Only locate a
            # uniquely staged gesture, without declaring it caused by speech.
            target = line.get('addressee')
            behavior = people.get(target) if isinstance(target, str) and target != line.get('speaker') else None
            matches = [c for c in cues if behavior and behavior in c['cue']]
            gesture = None
            if len(matches) == 1:
                cue = matches[0]
                lo, hi = round(cue['at']-start, 6), round(cue['until']-start, 6)
                phase = 'before' if hi <= round(a, 6) else 'after' if lo >= round(b, 6) else 'overlap'
                gesture = dict(cue=cue['cue'], at=lo, until=hi, phase=phase)
            # Only a literal clue, never a semantic verdict. The internal contract
            # and the spoken line itself do not count as performance directions.
            notes = _phrase(line.get('delivery_notes'))
            match = notes in directions if directions is not None and notes else None
            scope_at = round(origin+a, 6) if origin is not None else None
            scope_until = round(origin+b, 6) if origin is not None else None
            if rows and scope_at is not None and rows[-1]['scope_until'] is not None:
                rows[-1]['gap_to_next'] = round(scope_at - rows[-1]['scope_until'], 6)
            rows.append(dict(shot=shot['id'], line=n, at=round(a, 6), until=round(b, 6),
                             scope_at=scope_at, scope_until=scope_until, gap_to_next=None,
                             delivery_literal_in_prompt=match,
                             speaker=line.get('speaker'), addressee=target, addressee_action=gesture,
                             delivery=line.get('delivery', 'on_screen'), text=line.get('text'),
                             intent=line.get('intent'), delivery_notes=line.get('delivery_notes'),
                             focus=shot.get('cinema', {}).get('focus'),
                             others={k: v for k, v in people.items() if k != line.get('speaker')},
                             reaction=line.get('listener_reaction'),
                             overlapping_actions=[c['cue'] for c in cues
                                                  if c['at']-start < b and c['until']-start > a],
                             to_cut=round(end-start-b, 6)))
    return rows
