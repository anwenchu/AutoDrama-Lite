"""Turn a staged, native-sound take into the stored model text. No project I/O."""
import json
import sys


def _sentence(text):
    text = (text or '').strip()
    return text if not text or text.endswith(tuple('。！？，…?!,.')) else text + '。'


def _note(text, lines):
    """A stage direction cannot give a second reading of the spoken words."""
    for line in lines:
        if line['text'] in text:
            return ''
    return text.strip().strip('。').translate(str.maketrans('', '', '“”「」"'))


def render(project, shot):
    """Only the playable layer reaches the actor. Subtext, future shots and score stay local."""
    cast = {c['id']: c for c in project.get('characters', [])}
    studio = project.get('studio_direction') == 1
    actors = {p['character']:p for p in shot.get('performance', [])}
    acting = {cid:actor['behavior'] for cid,actor in actors.items()}
    execution = dict(shot['execution'])
    lines = shot.get('dialogue', [])
    sound = shot.get('sound', {})
    cues = []
    for beat in execution.get('cues', []):
        role = beat.get('play')
        if studio and role == 'action':
            beat = dict(beat, cue=shot['action'])
        elif role:
            beat = dict(beat, cue=acting[role])
        cues.append(beat)
    execution['cues'] = cues
    visual = shot['visual'].strip()
    focus = shot.get('cinema', {}).get('focus', '')
    framing = shot.get('setup', {}).get('framing', '') if studio else ''
    first = _sentence(framing) + _sentence(visual) if framing else visual
    opening = [_sentence(first), _sentence(shot['camera'])]
    played = ''.join(opening) + '\n'.join(c['cue'] for c in cues)
    for move in [*acting.values(), execution.get('hold')]:
        if move and move not in played:
            opening.append(_sentence(move))
            played += move
    events = []
    for beat in cues:
        cue = beat['cue']
        actor = actors.get(beat.get('play'))
        if studio and actor:
            trigger = _note(actor.get('trigger',''), lines)
            if trigger and trigger not in cue:
                cue = trigger + '，' + cue
        events.append((beat['at'], beat['until'], _sentence(cue)))
    voiced = set()
    for line in shot.get('dialogue', []):
        cid = line['speaker']
        role = cast.get(cid, {})
        name = role.get('name') or cid
        source = '画外' if line.get('delivery') == 'offscreen_in_scene' else '画内'
        # The first sentence is the stable vocal register. The rest may describe other scenes.
        voice = role.get('voice', '').partition('。')[0].strip()
        notes = [source]
        if cid not in voiced and voice:
            notes.append(voice)
        voiced.add(cid)
        if line.get('delivery_notes'):
            notes.append(line['delivery_notes'].rstrip('。'))
        events.append((line['at'], line['until'], f"{name}（{'，'.join(notes)}）“{line['text']}”"))
        listener = line.get('addressee')
        if studio and listener in shot.get('characters', []) and listener != cid:
            reaction = _note(line.get('listener_reaction',''), lines)
            if reaction and reaction not in played:
                who = cast.get(listener, {}).get('name') or listener
                events.append((line['at'], line['until'], _sentence(who + '听时，' + reaction)))
                played += reaction
    parts = [''.join(opening)]
    for start, stop, action in sorted(events, key=lambda row: row[0]):
        parts.append(f'{start:g}–{stop:g}秒 {action}')
    # A staging focus can be a later reveal. Keep it out of the still and avoid
    # repeating a direction already covered by a camera move or a timed action.
    if focus and focus not in played:
        parts.append(_sentence('取景重点是' + focus))
    room = shot.get('sound', {}).get('ambience')
    if room:
        parts.append('现场底声用' + _sentence(room))
    if studio and not sound.get('clean') and not shot.get('sfx'):
        foreground = _note(sound.get('foreground',''), lines)
        if foreground and foreground not in ''.join(parts):
            parts.append('现场近声用' + _sentence(foreground))
    result = dict(execution=execution, prompt='\n'.join(parts), directed=True)
    if studio:
        result['frame_prompt'] = first
    return result


if __name__ == '__main__':
    packet = json.load(sys.stdin)
    print(json.dumps({s['id']: render(packet['project'], s) for s in packet['shots']}, ensure_ascii=False))
