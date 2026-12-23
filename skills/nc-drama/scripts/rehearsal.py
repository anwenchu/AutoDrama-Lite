"""Offline shot rehearsal: validate planned instructions, never infer film quality."""
from math import isfinite
import re

from timing import retained_window


# Dialogue occurrences in a quoted performance beat outrank loose mentions.
# Mask only the actual spans, preserving offsets for action/speech comparison.
def _spoken_parts(body, lines):
    spans, cursor = [], 0
    for line in lines:
        text = line.get('text') if isinstance(line, dict) else None
        index = -1
        if isinstance(text,str) and text.strip():
            index = body.find(text,cursor)
            if index >= 0:
                quoted = re.search(r"""[“「『‘"']\s*("""+re.escape(text)+r""")\s*[”」』’"']""",body[cursor:])
                if quoted:
                    index = cursor+quoted.start(1)
                cursor = index+len(text)
        spans.append((index,cursor))
    masked = list(body)
    for start,end in spans:
        if start >= 0:
            masked[start:end] = ['\0']*(end-start)
    return ''.join(masked),spans


def _declared_speaker(prefix,cast):
    """Only an unambiguous, clause-initial speech tag can contradict a line."""
    clause = re.split(r'[。！？；，、\n.!?;”」』]',prefix)[-1].strip()
    # A comma before an English opening quote belongs to the speech tag.
    clause = clause.rstrip("""“「『‘"' """).rstrip()
    matches = set()
    # Accept a short delivery direction, never an intervening addressee.
    tag = (r'\s*(?:[：:]|(?:(?:低声|轻声|小声|高声|大声|平声|冷冷|淡淡|急忙|笑着)?'
           r'(?:说|问|答|喊|追问|回答|说道|问道|答道|开口)|'
           r'(?:(?:quietly|softly|loudly)\s+)?(?:says?|asks?|replies|answers?))\s*[：:,]?)')
    for cid,name in cast.items():
        for key in (cid,name):
            if key and re.fullmatch(re.escape(key)+tag,clause,re.I):
                matches.add(cid)
    return next(iter(matches)) if len(matches)==1 else None


def _order(placements,note):
    """Simultaneous action and speech are legal. Disjoint beats must play in order."""
    for a,b,pos,label in placements['action']:
        for x,y,other,spoken in placements['dialogue']:
            if (b <= x and pos > other) or (y <= a and other > pos):
                note('performance_order', f'{label} 与 {spoken} 的先后和台词、动作排演相反，请按发生顺序写正文')
                return


def modern(project):
    return project.get('creative_version', 1) == 2


def _time(value):
    return type(value) in (int, float) and isfinite(value)


def rehearse(project, shot, body):
    """Local clock. Visual actions run in order, but a listener can move during speech."""
    out, timeline = [], []
    sid = shot.get('id')
    def note(code, detail, severity='blocker'):
        out.append(dict(shot=sid, code=code, evidence=detail, severity=severity))
    seconds = shot.get('seconds')
    if not _time(seconds) or seconds <= 0:
        note('duration', '缺少有效镜长')
        return out, timeline
    try:
        start,stop = retained_window(project, shot)
    except ValueError as exc:
        note('cut_range', str(exc))
        return out, timeline
    fps = project.get('fps', 24)
    frame = 1/(fps if _time(fps) and fps > 0 else 24)
    execution = shot.get('execution') or {}
    cues = execution.get('cues') if isinstance(execution,dict) else None
    if not isinstance(cues, list):
        note('motion_missing', '用 execution.cues 排定可见动作，静景或纯对白可写 []')
        cues = []
    lines = shot.get('dialogue', [])
    cast = {c['id']: c.get('name') for c in project.get('characters', [])}
    # A word in a spoken line is not an instruction to perform that action.
    directions, spans = _spoken_parts(body,lines)
    if (not cues and shot.get('start_state') and shot.get('end_state')
            and shot['start_state'] != shot['end_state']):
        hold = execution.get('hold') if isinstance(execution,dict) else None
        if not isinstance(hold,str) or not hold.strip() or hold not in directions:
            note('unrehearsed_change','起止状态不同却没有排演动作。补齐 execution.cues，若确为静景或纯对白，用 execution.hold 引用正文中保持不变的画面')
    positions = {'action':[], 'dialogue':[]}
    for track, rows in [('action', cues), ('dialogue', lines)]:
        cursor, last_at, last_end = 0, -1, 0
        speakers = {}
        for index, item in enumerate(rows, 1):
            key = f'{track}[{index}]'
            if not isinstance(item, dict):
                note('invalid_beat', key+' 应为对象')
                continue
            a, b = item.get('at'), item.get('until')
            native = track == 'action' or project.get('audio_mode','native') == 'native'
            lo, hi = (start,stop) if native else (0,stop-start)
            if not (_time(a) and _time(b) and lo <= a < b <= hi+.001 and b-a >= frame-.0001):
                note('window', f'{key} 必须保留在 {lo:g}–{hi:g} 秒内且至少占一帧，不能截断关键动作或台词')
                continue
            text = item.get('cue' if track=='action' else 'text')
            if not isinstance(text,str) or not text.strip():
                note('missing_cue', key+' 缺少可核对的正文')
                continue
            index_in_prompt = directions.find(text,cursor) if track=='action' else spans[index-1][0]
            if index_in_prompt < 0:
                note('missing_or_reordered', f'{key} 未按顺序写入模型正文或重复次数不足，请核对「{text}」')
            else:
                cursor = index_in_prompt+len(text)
                if native:
                    positions[track].append((a,b,index_in_prompt,key))
            row = dict(track=track, at=a, until=b, cue=text)
            if track == 'action':
                if a < last_end:
                    note('motion_overlap', f'{key} 与前一个独立动作同时占用时间，同步动作合写一拍或另排时间')
            else:
                who = item.get('speaker')
                row['speaker'] = who
                if not who or who not in cast or not (who in directions or (cast[who] and cast[who] in directions)):
                    note('speaker_missing', key+' 未在模型正文标明说话角色')
                if native and index_in_prompt >= 0:
                    actual = _declared_speaker(body[:index_in_prompt],cast)
                    if actual and actual != who:
                        note('wrong_speaker', f'{key} 原文说话人是 {who}，提示词却明确写成了 {actual}，请核对「{text}」')
                if item.get('delivery','on_screen') == 'on_screen' and who not in shot.get('characters',[]):
                    note('speaker_not_visible', key+' 画内说话者不在本镜，若为同场画外音请明确来源')
                if a < last_at or a < speakers.get(who,0):
                    note('speech_overlap', key+' 台词顺序倒置或同一个人同时说两句')
                elif a < last_end:
                    note('cross_talk', key+' 有角色抢话，核实双方的独立口型、声源及可懂度','warning')
                speakers[who] = b
            if native and (b-a < .25):
                note('brief_beat', key+' 少于四分之一秒，需核对动作可见性或实际读时','warning')
            last_at, last_end = a, max(last_end,b)
            timeline.append(row)
    _order(positions,note)
    timeline.sort(key=lambda row:row['at'])
    if lines and cues and len({v.get('speaker') for v in lines if isinstance(v,dict)}) > 1:
        note('acting_load','同镜有多名说话者和独立动作，先排演谁在说、谁在听、谁在动，减少同时发生的任务','warning')
    if timeline and max(v['until'] for v in timeline) >= stop-.001:
        note('tail_margin','最后一拍贴着切点，核对是否有意在动作中切或需要保留反应','warning')
    return out, timeline


def cuts(data, plan, *, check_body=False):
    """Check both endpoints when available, or just the side owned by this segment."""
    shots = {s['id']:s for s in data['shots']}
    edges, findings = [], []
    for link in (plan or {}).get('handoffs', []):
        left, right = link.get('from'), link.get('to')
        if left not in shots and right not in shots:
            continue
        a, b = shots.get(left), shots.get(right)
        match = link.get('match')
        edge = {'from':left, 'to':right, 'type':link.get('type'), 'match':match,
                'end_state':a and a.get('end_state'), 'start_state':b and b.get('start_state')}
        edges.append(edge)
        if link.get('type') != 'continuous':
            continue
        if not isinstance(match,str) or not match.strip():
            message = '需在 handoffs[].match 指明一个可见的接切状态'
        elif any(match not in (edge[k] or '') for k, s in [('end_state',a), ('start_state',b)] if s):
            message = f'请核对前镜 end_state 与后镜 start_state 的同一接切状态「{match}」'
        elif check_body:
            missing = []
            late = False
            for shot in (a,b):
                if shot is None:
                    continue
                body = (shot.get('prompt') or '').split('[PERFORMANCE_AND_SOUND_CONTRACT_V1]',1)[0]
                directions,_ = _spoken_parts(body,shot.get('dialogue',[]))
                if match not in directions:
                    missing.append(shot['id'])
                elif shot is b:
                    # An incoming state introduced only after an independent
                    # action cannot tell the model how to start this shot.
                    execution = shot.get('execution')
                    cues = execution.get('cues') if isinstance(execution,dict) else None
                    if isinstance(cues,list) and cues and isinstance(cues[0],dict):
                        first = cues[0].get('cue')
                        if isinstance(first,str) and first and first in directions:
                            after = directions.find(first)+len(first)
                            late = directions.find(match) >= after
            if missing:
                message = f'{"、".join(missing)} 的实际画面指令缺少接切状态「{match}」，对白和本地说明不能代替'
            elif late:
                message = f'{right} 的接切状态「{match}」要在第一个动作开始前或动作中写明，不能等动作完成才出现'
            else:
                continue
        else:
            continue
        findings.append(dict(code='continuity', severity='blocker', shot=left if a else right,
                             evidence=f'{left}→{right} {message}'))
    return findings, edges
