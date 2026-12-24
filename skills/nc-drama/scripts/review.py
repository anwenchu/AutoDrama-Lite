"""Version-bound stage review records. Records evidence; does not pretend to inspect media."""
import argparse
from common import read, save, load, digest, file_hash, local, fingerprint, lock, stamp, inputs

STAGES = ('script', 'art', 'director', 'preflight', 'post')


def post_inputs(root, p, data):
    tasks = read(root/'tasks.json')['takes']
    media = []
    for s in data['shots']:
        t = next((t for t in tasks if t['id'] == s.get('selected_take')), None)
        media.append({'shot':{k:s.get(k) for k in ('id','narration','edit','speech','sfx','highlights','selected_take','graphics','voice_schedule')},
            'take_id':t.get('id') if t else None, 'generation_input':inputs(root,p,s),
            'video_hash':file_hash(local(root,t['file'])) if t and t.get('file') else None,
            'voice_hash':file_hash(local(root,s['speech']['file'])) if s.get('speech') else None,
            'words_hash':file_hash(local(root,s['speech']['words_file'])) if s.get('speech') else None,
            'sfx_hashes':[file_hash(local(root,c['file'])) for c in s.get('sfx',[])]})
    from workflow import state
    workflow_plan = state(root).get('plan')
    # Re-configuring the same plan for a new script cannot re-bind an older export.
    binding = {'story':stage_fingerprint(root,p,data,'script'),'workflow_plan':workflow_plan,'project':{k:p.get(k) for k in ('width','height','fps','ratio','audio_mode','tts','subtitles','bgm')},'media':media,
                   'bgm_hash':file_hash(local(root,p['bgm']['file'])) if p.get('bgm') else None}
    if p.get('dialogue_edit') == 1:
        binding['dialogue_edit'] = 1
    if p.get('audio_mode') == 'external':
        binding['external_mix_hash'] = file_hash(local(root,'audio/mix.wav'))
    return digest(binding)


def latest_final(root):
    choices = sorted((root/'outputs').glob('final-*.json'))
    return choices[-1] if choices else None


def final_export(root, p, data, *, allow_rejected=False):
    """Bind review and delivery to the actual export. Older originals had no output hash."""
    manifest = latest_final(root)
    if not manifest:
        raise ValueError('没有正式导出，预演不能作为正式验收')
    movie = manifest.with_suffix('.mp4')
    if (manifest.is_symlink() or movie.is_symlink() or
            manifest.parent.resolve() != root.resolve()/'outputs'):
        raise ValueError('正式导出路径异常')
    record = read(manifest)
    if not isinstance(record,dict):
        raise ValueError('正式导出清单无效')
    if not allow_rejected and record.get('qc') in ('rejected_by_user','fail'):
        raise ValueError('当前导出已被否定，不能标为通过')
    if record.get('preview') is not False or record.get('inputs_fingerprint') != post_inputs(root,p,data):
        raise ValueError('导出已过期或未绑定输入，请重新合成')
    sha = file_hash(movie)
    if ('manifest_version' in record or 'output_sha256' in record) and (
            record.get('manifest_version') != 2 or record.get('output_sha256') != sha):
        raise ValueError('正式成片与导出清单摘要不符，保留原记录待核对')
    return movie, {'input':record['inputs_fingerprint'],'video':sha,'manifest':file_hash(manifest)}


def _art_context(project, shots):
    # A new framing needs another look, not a new image or a changed asset hash.
    if 'film_review' not in project:
        return {}
    composition = []
    for s in shots:
        cinema = s.get('cinema') or {}
        row = {k: s.get(k) for k in ('id', 'visual', 'characters', 'start_state', 'first_frame')}
        row.update(focus=cinema.get('focus'), staging=cinema.get('staging'))
        composition.append(row)
    return {'composition': composition}


def stage_fingerprint(root, p, data, stage):
    from workflow import state
    plan = state(root).get('plan') or {}
    creative = {'policy':p.get('creative_policy'), 'contract':file_hash(root/'creative.json') if (root/'creative.json').exists() else None}
    if 'film_review' in p:
        creative['film_review'] = p['film_review']
    if stage == 'script':
        cast = [{k:v for k,v in c.items() if k!='reference'} for c in p.get('characters',[])]
        return digest({'creative':creative,'brief':plan.get('brief'),'script':file_hash(root/'script.md'), 'cast':cast, 'target':p['target_seconds'],
                       'source':file_hash(root/'source.md') if (root/'source.md').exists() else None,
                       'story_mode':p.get('story_mode'),'audio_mode':p.get('audio_mode')})
    if stage == 'art':
        library = read(root/'assets.json')['items']
        from art import approved_asset
        return digest({**_art_context(p,data['shots']),'style':p.get('style'),'assets':[
            {'definition':{k:v for k,v in a.items() if k not in ('candidates','selected')},
             'selected':approved_asset(root,p,a['id'])['sha256']} for a in library]})
    if stage == 'director':
        from quality import MARKER
        if p.get('shot_design') == 1:
            creative['shot_design'] = 1
        excluded = {'speech','selected_take','frame_history','highlights'}
        if 'film_review' not in p:
            excluded.update(('edit','sfx'))
        transport = 'authored-only-v1' if any(MARKER in s.get('prompt','') for s in data['shots']) else None
        return digest({'prompt_transport':transport,'creative':creative,'cast':p.get('characters',[]),'handoffs':plan.get('handoffs'),'script':file_hash(root/'script.md'), 'shots':[
            {k:v for k,v in s.items() if k not in excluded}
            for s in data['shots']]})
    if stage == 'preflight':
        return fingerprint(root,p,data)
    if stage == 'post':
        return digest(final_export(root,p,data)[1])
    raise ValueError('未知审查阶段')


def stage_status(root,p,data,stage):
    reviews = read(root/'reviews.json')
    record = reviews.get('stages',{}).get(stage)
    if not record:
        return 'pending'
    if stage == 'post':
        from workflow import state
        if state(root).get('hold'):
            return 'fail'
    try:
        current = stage_fingerprint(root,p,data,stage)
        if stage == 'post' and record['status'] == 'pass':
            from workflow import require_final_review
            require_final_review(root,p,data)
    except (ValueError, KeyError, OSError, StopIteration):
        return 'stale'
    if record.get('fingerprint') != current:
        return 'stale'
    if stage == 'preflight' and record.get('status') == 'pass':
        if any(stage_status(root,p,data,upstream) != 'pass' for upstream in ('script','art','director')):
            return 'stale'
    if stage in ('script','director'):
        from quality import enabled, assessment_status
        if enabled(p) and assessment_status(root,p,data,stage) != 'pass':
            return 'stale' if record['status']=='pass' else record['status']
    return record['status']


def record(root,p,data,stage,verdict,note,findings,reviewer='codex',shot_ids=None):
    if shot_ids is not None:
        return record_scoped(root,p,data,stage,verdict,note,findings,reviewer,shot_ids)
    if not note.strip():
        raise ValueError('需具体审查证据，不接受空备注')
    if not isinstance(findings,list) or any(not isinstance(f,dict) for f in findings):
        raise ValueError('findings 必须为问题对象列表')
    if verdict == 'pass' and any(f.get('severity') in ('blocker','major') and f.get('status','open')!='resolved' for f in findings):
        raise ValueError('仍有未解决阻断/重大问题，不能通过')
    if stage == 'preflight' and verdict == 'pass':
        from check import validate
        errors = validate(root,p,data)
        if errors:
            raise ValueError('; '.join(errors))
        missing = [s for s in ('script','art','director') if stage_status(root,p,data,s)!='pass']
        if missing:
            raise ValueError('先完成分阶段审查：'+', '.join(missing))
    if stage in ('script','director') and verdict == 'pass':
        from quality import require_assessment
        require_assessment(root,p,data,stage)
    fp = stage_fingerprint(root,p,data,stage)
    if stage == 'post' and verdict == 'pass':
        from workflow import require_final_review
        require_final_review(root,p,data)
    state = read(root/'reviews.json')
    entry = {'stage':stage,'status':verdict,'fingerprint':fp,'note':note,'reviewer':reviewer,
             'findings':findings,'recorded_at':stamp()}
    state.setdefault('stages',{})[stage] = entry
    state.setdefault('history',[]).append(entry)
    if stage == 'preflight':
        state.update(fingerprint=fp,preflight=verdict,findings=findings)
    save(root/'reviews.json',state)
    return entry



def scope_key(stage, shot_ids):
    return stage + ':' + ','.join(shot_ids)


def scoped_fingerprint(root,p,data,stage,shot_ids):
    if stage not in ('art','preflight') or not shot_ids or len(set(shot_ids))!=len(shot_ids):
        raise ValueError('仅art/preflight支持非空且不重复的镜头范围')
    all_ids=[s['id'] for s in data['shots']]
    if [x for x in all_ids if x in shot_ids]!=shot_ids:
        raise ValueError('范围镜号须存在且按片序排列')
    shots=[s for s in data['shots'] if s['id'] in shot_ids]
    from art import approved_asset,item_for
    assets={};frames=[]
    def visit(aid):
        if aid in assets:return
        a=item_for(root,aid);c=approved_asset(root,p,aid)
        assets[aid]={'definition':{k:v for k,v in a.items() if k not in ('candidates','selected')},'sha256':c['sha256']}
        for parent in a.get('references',[]):visit(parent)
    for shot in shots:
        if not shot.get('first_frame'):
            raise ValueError(shot['id']+' 样片/批次首帧尚未绑定')
        if shot.get('planned_frame_id'):
            frame=approved_asset(root,p,shot['planned_frame_id'])
            if frame['file']!=shot['first_frame']:
                raise ValueError(shot['id']+' 首帧不是当前计划的已批准候选')
            visit(shot['planned_frame_id'])
        for aid in shot.get('art_refs',[]):visit(aid)
        frames.append({'shot':shot['id'],'frame':file_hash(local(root,shot['first_frame']))})
    art=digest({**_art_context(p,shots),'scope':shot_ids,'assets':assets,'frames':frames,'style':p.get('style')})
    if stage=='art':return art
    if scoped_status(root,p,data,'art',shot_ids)!='pass':
        raise ValueError('先完成该镜头范围的美术审查')
    return digest({'scope':shot_ids,'art':art,'inputs':fingerprint(root,p,data),
                   'script':stage_fingerprint(root,p,data,'script'),
                   'director':stage_fingerprint(root,p,data,'director')})


def scoped_status(root,p,data,stage,shot_ids):
    r=read(root/'reviews.json').get('scoped_stages',{}).get(scope_key(stage,shot_ids))
    if not r:return 'pending'
    try:
        fp=scoped_fingerprint(root,p,data,stage,shot_ids)
    except (ValueError,KeyError,OSError,StopIteration):return 'stale'
    return r['status'] if fp==r['fingerprint'] else 'stale'


def record_scoped(root,p,data,stage,verdict,note,findings,reviewer,shot_ids):
    if not note.strip():raise ValueError('需实际范围审查证据')
    if not isinstance(findings,list) or any(not isinstance(f,dict) for f in findings):raise ValueError('findings必须为对象列表')
    if verdict=='pass' and any(f.get('severity') in ('major','blocker') and f.get('status','open')!='resolved' for f in findings):
        raise ValueError('仍有未解决重大问题，不能通过')
    if stage=='preflight' and verdict=='pass':
        from check import validate
        errors=validate(root,p,data)
        if errors:raise ValueError('; '.join(errors))
        missing=[s for s in ('script','director') if stage_status(root,p,data,s)!='pass']
        if missing:raise ValueError('先完成当前剧本/导演审查：'+', '.join(missing))
    fp=scoped_fingerprint(root,p,data,stage,shot_ids)
    entry={'stage':stage,'shots':shot_ids,'status':verdict,'fingerprint':fp,'note':note,'findings':findings,'reviewer':reviewer,'recorded_at':stamp()}
    state=read(root/'reviews.json');state.setdefault('scoped_stages',{})[scope_key(stage,shot_ids)]=entry
    state.setdefault('history',[]).append(entry);save(root/'reviews.json',state)
    return entry


def has_scoped_preflight(root,p,data,shot_ids):
    requested=set(shot_ids)
    if not requested:return False
    if any(stage_status(root,p,data,s)!='pass' for s in ('script','director')):return False
    covered=set()
    for record in read(root/'reviews.json').get('scoped_stages',{}).values():
        scope=record.get('shots',[])
        if record['stage']=='preflight' and requested.intersection(scope) and scoped_status(root,p,data,'preflight',scope)=='pass':
            covered.update(scope)
    return requested.issubset(covered)


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('project');a.add_argument('stage',choices=STAGES)
    a.add_argument('--verdict',choices=['pass','fail'],required=True)
    a.add_argument('--note',required=True)
    a.add_argument('--findings',help='项目内问题清单 JSON 路径')
    a.add_argument('--shots',nargs='+',help='仅art/preflight：实际检查的样片或批次镜号；不冒充全片通过')
    a.add_argument('--reviewer',choices=['codex','user'],default='codex')
    args=a.parse_args();root,p,data=load(args.project)
    with lock(root):
        findings=read(local(root,args.findings)) if args.findings else []
        record(root,p,data,args.stage,args.verdict,args.note,findings,args.reviewer,args.shots)
        print(args.stage,args.verdict,args.shots or '全片','已记录；修改后自动判定过期')


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,OSError,StopIteration) as e:raise SystemExit(str(e) or '缺少所需产物')
