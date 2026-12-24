"""Check the source of a viewer's inference, not a film's appeal."""
import re


class AudienceEvidenceError(ValueError):
    """The proposed pass is missing evidence from the current script."""


def _passages(text):
    # Match the engine's first occurrence order, including automatic beat IDs.
    starts = {}
    for match in re.finditer(r'\bB\d{3,}\b', text):
        starts.setdefault(match.group(), match.start())
    bounds = list(starts.values()) + [len(text)]
    return {ref: (bounds[i], text[bounds[i]:bounds[i+1]])
            for i, ref in enumerate(starts)}


def _line(value):
    return value.strip() if isinstance(value, str) else ''


def validate_audience(root, project, report):
    """Require verifiable cues within existing checks. Legacy records stay intact."""
    if (project.get('creative_version') != 2 or report.get('stage') != 'script'
            or report.get('verdict') != 'pass'):
        return
    passages = _passages((root / 'script.md').read_text(encoding='utf-8'))
    targets = {}
    needed = set()
    if 'film_review' in project:
        from common import read
        import film_story
        film_story.enabled(project)
        story = read(root/'creative.json').get('story')
        film_story.validate_story(story, list(passages))
        needed = {row[side] for row in story.get('callbacks', []) for side in ('setup', 'payoff')}
        targets = {key: story['arc'][role] for key, role in film_story.SCRIPT_CHECKS.items()}
    checks = report.get('checks')
    if not isinstance(checks, dict):
        raise AudienceEvidenceError('剧本审查缺少 checks')
    previous = 0
    readings = set()
    for key in ('hook', 'causal_escalation', 'emotional_payoff', 'story_engagement'):
        item = checks.get(key)
        evidence = item.get('evidence') if isinstance(item, dict) else None
        if not isinstance(evidence, list):
            raise AudienceEvidenceError(f'{key} 需要可见动作、台词或声音的原文依据')
        anchors = []
        for entry in evidence:
            if not isinstance(entry, dict) or 'quote' not in entry:
                continue
            ref, quote = _line(entry.get('ref')), _line(entry.get('quote'))
            if ref not in passages or not quote or not re.search(r'[^\W_]', quote) or quote == ref:
                raise AudienceEvidenceError(f'{key} 的 quote 须为本拍可见或可听的原文，不能只写编号')
            start, text = passages[ref]
            if quote not in text:
                raise AudienceEvidenceError(f'{key} 引文不在 {ref} 正文中，请按当前稿核对 quote 与 ref')
            observation = _line(entry.get('observation'))
            if not observation or observation == quote:
                raise AudienceEvidenceError(f'{key} 需用 observation 解释观众从这处线索能推断什么')
            needed.discard(ref)
            if key in targets and ref != targets[key]:
                continue
            if key == 'story_engagement':
                alternative = _line(entry.get('misreading'))
                if not alternative:
                    continue
                if alternative in (observation, quote):
                    raise AudienceEvidenceError('需区分观众可能的误读和排除它的依据')
            # A single dramatic beat can carry several functions. A repeated
            # line may also occur at a later point in that very same beat.
            pos = text.find(quote, 0 if key == 'story_engagement' else max(0, previous-start))
            if pos >= 0:
                anchors.append((start+pos, observation))
        if not anchors:
            if key in targets:
                raise AudienceEvidenceError(f'{key} 须按剧情出现顺序引用 story.arc 指定的 {targets[key]} 原文')
            if key == 'story_engagement':
                raise AudienceEvidenceError('story_engagement 须用同一条 evidence 的 quote、misreading 与 observation 核对一种具体误读')
            raise AudienceEvidenceError(f'{key} 缺少按剧情呈现顺序承接上一项的原文 quote，核对钩子、因果与回报')
        if all(note in readings for _, note in anchors):
            raise AudienceEvidenceError(f'{key} 重复了另一项的判读，请具体说明本项对观众理解的影响')
        readings.update(note for _, note in anchors)
        previous = min(pos for pos, _ in anchors)

    if needed:
        raise AudienceEvidenceError('跨场呼应还需在原有 story_engagement 等检查中引用以下节拍的原文并解释观众理解：'
                                    + '、'.join(sorted(needed)))
