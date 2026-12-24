"""Version-bound production gates. No paid network calls; evidence is an attestation, not proof of viewing."""
import argparse
import copy
from common import read, save, load, local, file_hash, digest, inputs, lock, stamp, binary, run, verification
from auto_flow import enabled as auto_enabled


def state(root):
    f = root/'workflow.json'
    return read(f) if f.exists() else {'version': 1, 'plan': None, 'grants': [], 'cuts': [], 'reviews': [], 'history': []}


def project_binding(root, p, provider_hash=None):
    return digest({'creative_policy':p.get('creative_policy'), 'creative':file_hash(root/'creative.json') if (root/'creative.json').exists() else None, 'source': file_hash(root/'source.md'), 'script': file_hash(root/'script.md'),
                   'provider': provider_hash or digest(read(root/'provider.json')), 'project': {k: p.get(k) for k in ('title', 'target_seconds', 'ratio', 'story_mode', 'audio_mode', 'style')}})


def switch_provider(root, config):
    """Caller holds the engine lock. Rebind only a previously valid automatic plan."""
    from check import video_config
    path = root/'provider.json'
    previous = read(path)
    w = state(root)
    if w.get('plan') is not None:
        p = read(root/'project.json')
        bound = w.get('binding')
        if bound != project_binding(root, p):
            # Older workbenches changed provider.json alone. An original managed
            # take can prove the exact earlier binding, including all creative inputs.
            takes = read(root/'tasks.json')['takes']
            if not any(t.get('managed_job_id') and t.get('remote_id') and t.get('provider_hash')
                       and t['provider_hash'] == digest(t.get('provider'))
                       and bound == project_binding(root, p, t['provider_hash']) for t in takes):
                raise ValueError('制作约定已过期，不能自动重绑视频配置')
        elif previous == config:
            return
        if not auto_enabled(p) or w.get('revision') != digest(w['plan']):
            raise ValueError('制作约定已过期或未启用自动模式，不能自动重绑视频配置')
    if not config.get('model') or config != video_config(config['model'], config.get('resolution')):
        raise ValueError('仅允许切换到受支持的官方视频模型配置')
    if previous != config:
        save(path, config)
    if w.get('plan') is None:
        return
    try:
        w['binding'] = project_binding(root,p)
        save(root/'workflow.json', w)
    except Exception:
        if previous != config:
            save(path, previous)
        raise


def validate_plan(data, plan, *, automatic=False):
    ids = [s['id'] for s in data['shots']]
    if not ids:
        raise ValueError('先完成分镜，再制定制作计划')
    brief = plan.get('brief', {})
    for k in ('format', 'audience', 'promise', 'dramatic_engine', 'review_route'):
        if not isinstance(brief.get(k), str) or not brief[k].strip():
            raise ValueError('制作约定缺少 brief.'+k)
    for k in ('must_have', 'forbidden'):
        if not isinstance(brief.get(k), list) or not brief[k] or not all(isinstance(x,str) and x.strip() for x in brief[k]):
            raise ValueError('制作约定需明确 '+k)
    product = brief.get('product_shots')
    if 'product_shots' in brief and (not isinstance(product, list) or not product
            or any(x not in ids for x in product) or len(set(product)) != len(product)):
        raise ValueError('产品操作范围须列出真实且不重复的镜号')
    pilot = plan.get('pilot_shots', [])
    if not automatic or pilot:
        if not isinstance(pilot,list) or not pilot or len(pilot) != len(set(pilot)) or any(x not in ids for x in pilot):
            raise ValueError('样片镜号无效')
        indexes = [ids.index(x) for x in pilot]
        if indexes != list(range(indexes[0], indexes[0]+len(indexes))):
            raise ValueError('样片须为连续镜头，以检验实际衔接')
        if len(ids)>1 and len(pilot)<2:
            raise ValueError('多镜短剧样片至少包含相邻两镜，必须检验切换')
        if len(ids) > 2 and len(pilot) == len(ids):
            raise ValueError('不能将全片标成样片绕过先验收后扩量')
        if not plan.get('pilot_reason', '').strip():
            raise ValueError('说明样片如何代表人物戏、声音和关键操作')
    if not automatic:
        size = plan.get('batch_size', 3)
        if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 3:
            raise ValueError('每批首次生成1—3镜；改变该策略需另行修改制作约定')
        batches = plan.get('batches', [])
        rest = [x for x in ids if x not in pilot]
        if any(not isinstance(b,list) or not 1 <= len(b) <= size for b in batches) or [x for b in batches for x in b] != rest:
            raise ValueError('分批须按片序完整覆盖样片以外镜头，不能重复/漏镜/超批量')
    pairs = list(zip(ids, ids[1:]))
    handoffs = plan.get('handoffs', [])
    if [(h.get('from'),h.get('to')) for h in handoffs] != pairs:
        raise ValueError('缺少按片序排列的相邻镜头衔接记录')
    for h in handoffs:
        if h.get('type') not in ('continuous','time_jump','location_change','parallel','flashback','montage'):
            raise ValueError('衔接类型无效')
        for k in ('time_space','character_eyeline','action_props','visual_bridge','sound_bridge','orientation_cue'):
            if not isinstance(h.get(k),str) or not h[k].strip():
                raise ValueError(f"{h['from']}→{h['to']} 缺少 {k}")
    limits = plan.get('graphics_limits', {})
    for k in ('max_fullscreen_fraction','max_large_panel_fraction'):
        if k in limits and (isinstance(limits[k],bool) or not isinstance(limits[k],(int,float)) or not 0 <= limits[k] <= 1):
            raise ValueError('图层限制需为0—1比例')


def configure(root, p, data, plan):
    from timing import validate_api_timeline
    validate_api_timeline(p, data['shots'])
    validate_plan(data, plan, automatic=auto_enabled(p))
    w = state(root)
    w.setdefault('history',[]).append({'event':'configure','old_plan':w.get('plan'),'at':stamp()})
    w.update(plan=plan, binding=project_binding(root,p), revision=digest(plan))
    # Existing receipts/grants remain historical and will fail revision checks.
    save(root/'workflow.json',w)
    return w


def ready(root, p, data, w=None):
    w = state(root) if w is None else w
    if not w.get('plan'):
        raise ValueError('先配置 workflow.py configure 制作约定和相邻镜头衔接')
    validate_plan(data,w['plan'],automatic=auto_enabled(p))
    if w.get('revision') != digest(w['plan']):
        raise ValueError('制作计划已直接改动，请用configure重新绑定版本')
    if w.get('binding') != project_binding(root,p):
        raise ValueError('制作约定已过期：需求/剧本/形式已变化，需重新核对计划')
    return w


def take_binding(root,p,s,t):
    path = local(root,t['file'])
    if t.get('fingerprint') != inputs(root,p,s) or file_hash(path) != t.get('sha256'):
        raise ValueError('素材输入或媒体已变化')
    return digest({'take':t['id'],'input':t['fingerprint'],'sha256':t['sha256']})


def _mix_windows(p, data):
    """Absolute source windows for whole-film audio, using edit.render's actual frame boundaries."""
    if (p.get('audio_mode') != 'external' and not p.get('bgm') and
            not any('bridge_seconds' in c for s in data['shots'] for c in s.get('sfx', []))):
        return {}
    from timing import shot_frames
    windows = {}
    frame = 0
    for shot in data['shots']:
        end = frame + shot_frames(shot, p['fps'])
        windows[shot['id']] = [frame, end]
        frame = end
    return windows


def _cut_inputs(root,p,data,w,ids):
    windows = _mix_windows(p, data)
    tasks = read(root/'tasks.json')['takes']
    result=[]
    for tid in ids:
        t=next(t for t in tasks if t['id']==tid)
        s=next(s for s in data['shots'] if s['id']==t['shot_id'])
        audio_refs = {k:file_hash(local(root,s['speech'][k])) for k in ('file','words_file') if s.get('speech',{}).get(k)}
        sfx_refs = [file_hash(local(root,c['file'])) for c in s.get('sfx',[])]
        result.append({'shot':s['id'],'take':take_binding(root,p,s,t),'audio_hashes':audio_refs,'sfx_hashes':sfx_refs,
                       'edit':{k:s.get(k) for k in ('graphics','edit','speech','narration','sfx','highlights','voice_schedule')}})
        if windows:
            result[-1]['mix_frames'] = windows[s['id']]
    # A cue may start before both reviewed shots. Its placement can change
    # even when their absolute frame windows do not.
    anchors = {}
    if 'cues' in (p.get('bgm') or {}):
        anchors['music_anchors'] = {c['shot']: windows[c['shot']] for c in p['bgm']['cues']}
    bridges = [dict(shot=s['id'], frames=windows[s['id']], cue=c, sha256=file_hash(local(root,c['file'])))
               for s in data['shots'] for c in s.get('sfx', []) if 'bridge_seconds' in c]
    if bridges:
        anchors['bridge_anchors'] = bridges
    return {**anchors, 'revision':w.get('revision'),'binding':project_binding(root,p),'clips':result,
                   'bgm_hash':file_hash(local(root,p['bgm']['file'])) if p.get('bgm') else None,
                   'external_mix_hash':file_hash(root/'audio/mix.wav') if p.get('audio_mode')=='external' else None,
                   'output':{k:p.get(k) for k in ('width','height','fps','subtitles','bgm')}}


def cut_binding(root,p,data,w,ids):
    return digest(_cut_inputs(root,p,data,w,ids))


def _pair_records(cut, snapshot, report):
    """An unlocated rejection remains open on the whole reviewed range."""
    pairs = list(zip(cut['shots'],cut['shots'][1:]))
    affected = set(pairs)
    if report['verdict']=='fail':
        findings = [f for f in report.get('findings',[]) if f.get('severity') in ('major','blocker')
                    and f.get('status','open')!='resolved']
        locations = [(f.get('from_shot'),f.get('to_shot')) for f in findings]
        if locations and all(pair in pairs for pair in locations):
            affected = set(locations)
    records=[]
    for index,(left,right) in enumerate(pairs):
        if (left,right) not in affected:
            continue  # A failure elsewhere is neither approval nor rejection of this join.
        clips=snapshot['clips'][index:index+2]
        records.append(dict(from_shot=left,to_shot=right,verdict=report['verdict'],
                            binding=digest(dict(snapshot,clips=clips)),
                            mix_frames=clips[0].get('mix_frames'),fps=snapshot['output']['fps']))
    return records


def graphics_usage(data):
    totals={'full_screen_seconds':0.,'large_panel_seconds':0.,'total_seconds':0.}
    for s in data['shots']:
        duration=s.get('edit',{}).get('out')
        duration=float(s['seconds']) if duration is None else float(duration)-float(s.get('edit',{}).get('in',0))
        totals['total_seconds']+=duration
        for label,threshold in (('full_screen_seconds',.999),('large_panel_seconds',.45)):
            intervals=sorted((float(g['start']),float(g['end'])) for g in s.get('graphics',[]) if g['width']*g['height']>=threshold)
            merged=[]
            for a,b in intervals:
                if merged and a<=merged[-1][1]:merged[-1][1]=max(b,merged[-1][1])
                else:merged.append([a,b])
            totals[label]+=sum(b-a for a,b in merged)
    total=totals['total_seconds']
    totals['full_screen_fraction']=totals['full_screen_seconds']/total if total else 0
    totals['large_panel_fraction']=totals['large_panel_seconds']/total if total else 0
    return totals


def check_graphics(data,w):
    u=graphics_usage(data)
    for key,metric in (('max_fullscreen_fraction','full_screen_fraction'),('max_large_panel_fraction','large_panel_fraction')):
        limit=w['plan'].get('graphics_limits',{}).get(key)
        if limit is not None and u[metric]>limit+1e-9:
            raise ValueError(f'图卡/遮罩超过本项目制作约定 {key}：{u[metric]:.1%} > {limit:.1%}，需调整剪辑，不能遮盖后当作修复')


def required_checks(p,w,kind,shots=None):
    # Missing scope is not evidence of absence. Old callers retain the full list.
    brief = (w.get('plan') or {}).get('brief',{})
    dialogue = not shots or any(s.get('dialogue') != [] for s in shots)
    speaking = not shots or any(not isinstance(s.get('dialogue'),list) or
        any(not isinstance(line,dict) or line.get('delivery')!='offscreen_in_scene'
            for line in s['dialogue']) for s in shots)
    acting = speaking or any(s.get('characters') != [] or s.get('performance') for s in shots)
    product_ids = brief.get('product_shots')
    product = ((not shots or any(s['id'] in product_ids for s in shots))
               if product_ids else brief.get('product_operation'))
    keys=['full_motion','identity_anatomy','continuity']
    if acting:keys.append('performance')
    if kind!='take':
        keys+=['story','style','graphics','dramatic_scene','camera_edit_rhythm','identity_across_cuts','screen_integration']
        if dialogue:keys.append('dialogue_naturalism')
    if p.get('audio_mode') in ('native','external','narration'):keys.append('audio')
    if speaking and p.get('story_mode') in ('dialogue','mixed'):keys.append('dialogue_lips')
    if product:keys.append('product_operation')
    return keys


def _review_scope(data,ids):
    by_id={s['id']:s for s in data['shots']}
    return [by_id.get(sid,{'id':sid}) for sid in ids]


def inspect(root,p,data,report):
    w=ready(root,p,data)
    kind=report.get('kind');verdict=report.get('verdict')
    allowed_verdicts = ('pass','fail','uninspected') if auto_enabled(p) else ('pass','fail')
    if kind not in ('take','pilot','sequence','final') or verdict not in allowed_verdicts:
        raise ValueError('检查需合法kind和检查结论')
    path=local(root,report['media']);media_hash=file_hash(path)
    if not report.get('note','').strip() or report.get('reviewer') not in ('codex','user'):
        raise ValueError('需实际检查说明与reviewer，不能伪造用户确认')
    if kind=='take':
        t=next(t for t in read(root/'tasks.json')['takes'] if t['id']==report.get('take'))
        if t.get('file') != report['media'] or t['status'] not in ('downloaded','approved'):
            raise ValueError('逐镜检查需该候选的实际已下载文件')
        s=next(s for s in data['shots'] if s['id']==t['shot_id'])
        scope=[s]
        binding=take_binding(root,p,s,t)
    elif kind=='final':
        scope=data['shots']
        from review import final_export
        if verdict=='pass':
            _require_final_inputs(root,p,data)
        movie, original = final_export(root,p,data,allow_rejected=verdict!='pass')
        if (str(movie.relative_to(root))!=report['media'] or movie.resolve()!=path.resolve()
                or original['video']!=media_hash):
            raise ValueError('全片检查须针对当前正式导出，不接受预演')
        binding=digest({'input':original['input'],'media':media_hash})
    else:
        cut=next(c for c in w['cuts'] if c['id']==report.get('cut'))
        if cut['kind']!=kind or cut['file']!=report['media'] or cut['sha256']!=media_hash:
            raise ValueError('检查必须绑定实际拼接的对应样片/序列文件')
        scope=_review_scope(data,cut['shots'])
        snapshot=_cut_inputs(root,p,data,w,cut['takes'])
        binding=digest(snapshot)
        if binding!=cut['binding']:raise ValueError('拼接样片已过期，剪辑/图层/声音/素材发生变化')
    checks=report.get('checks',{})
    if verdict=='pass':
        for k in required_checks(p,w,kind,scope):
            item=checks.get(k,{})
            if item.get('status')!='pass' or not isinstance(item.get('evidence'),str) or not item['evidence'].strip():
                raise ValueError('未完成实际检查 '+k+'；ASR/静帧不能代替完整视听')
        if any(f.get('severity') in ('major','blocker') and f.get('status','open')!='resolved' for f in report.get('findings',[])):
            raise ValueError('检查仍有未解决重大问题')
    entry=dict(report,id='R'+stamp(),binding=binding,sha256=media_hash,revision=w['revision'])
    if kind=='final':
        entry['manifest_sha256']=original['manifest']
    if kind in ('pilot','sequence'):
        entry['pair_reviews']=_pair_records(cut,snapshot,report)
    w['reviews'].append(entry)
    if verdict=='fail' and not auto_enabled(p):
        w['hold']={'reason':'实际素材/样片检查失败：'+report['note'],'at':stamp()}
    # Auto mode keeps this concrete failure in the review record without globally
    # stopping unrelated shots. An existing explicit hold is never cleared here.
    save(root/'workflow.json',w)
    return entry


def _reviewed_cut(root,p,w,c,r,scope):
    # The actual reviewed file and the original evidence must remain available.
    return bool(r and r['kind']==c['kind'] and r['verdict']=='pass'
                and r['binding']==c['binding'] and r['sha256']==c['sha256']
                and file_hash(local(root,c['file']))==c['sha256']
                and all(r.get('checks',{}).get(k,{}).get('status')=='pass'
                        and isinstance(r['checks'][k].get('evidence'),str)
                        and r['checks'][k]['evidence'].strip() for k in required_checks(p,w,c['kind'],scope)))


def valid_cut(root,p,data,w,c):
    try:
        r=next((r for r in reversed(w['reviews']) if r.get('cut')==c['id'] and r.get('kind')==c['kind']),None)
        return _reviewed_cut(root,p,w,c,r,_review_scope(data,c['shots'])) and cut_binding(root,p,data,w,c['takes'])==c['binding']
    except (ValueError,KeyError,OSError,StopIteration,TypeError):return False


def pilot_confirmed(root,p,data,w):
    confirmation=w.get('style_confirmation',{})
    return any(c['kind']=='pilot' and c['id']==confirmation.get('cut') and confirmation.get('revision')==w['revision'] and confirmation.get('sha256')==c['sha256'] and valid_cut(root,p,data,w,c) for c in w['cuts'])


def confirm(root,p,data,cut_id,evidence):
    w=ready(root,p,data)
    c=next(c for c in w['cuts'] if c['id']==cut_id and c['kind']=='pilot')
    if not evidence.strip() or not valid_cut(root,p,data,w,c):raise ValueError('样片实际视听检查未通过，不能记录风格确认')
    w['style_confirmation']={'cut':c['id'],'sha256':c['sha256'],'revision':w['revision'],'user_evidence':evidence,'at':stamp()}
    save(root/'workflow.json',w)


def selected(root,p,data,sid):
    s=next(s for s in data['shots'] if s['id']==sid)
    t=next((t for t in read(root/'tasks.json')['takes'] if t['id']==s.get('selected_take')),None)
    if not t or t.get('shot_id')!=sid or t['status']!='approved':raise ValueError(sid+' 尚未逐镜验收选片')
    require_take_review(root,p,s,t)
    return t['id']


def pair_issue(root,p,data,w,left,right):
    """Resolve the current pair, not the current state of unrelated clips in its old sequence."""
    chosen = [selected(root,p,data,left),selected(root,p,data,right)]
    return _pair_issue(root,p,data,w,left,right,chosen,{c['id']:c for c in w['cuts']})


def _pair_issue(root,p,data,w,left,right,chosen,by_id,current=None):
    missing='缺少当前版本的实际连续拼接检查'
    for r in reversed(w['reviews']):
        c = by_id.get(r.get('cut'))
        if not c or r.get('kind') != c['kind'] or left not in c['shots']:
            continue
        index = c['shots'].index(left)
        if c['shots'][index:index+2] != [left,right] or c['takes'][index:index+2] != chosen:
            continue
        try:
            if 'pair_reviews' not in r:
                # Old entries have no independent evidence for a changed sequence.
                if c['binding'] != cut_binding(root,p,data,w,c['takes']):
                    return missing
            else:
                matches=[x for x in r['pair_reviews'] if (x['from_shot'],x['to_shot'])==(left,right)]
                if not matches and r['verdict']=='fail':
                    continue  # Only an explicitly different join was rejected.
                if len(matches)!=1 or matches[0]['verdict']!=r['verdict']:
                    return missing
                saved=matches[0]
                if current is None:current=_cut_inputs(root,p,data,w,chosen)
                if saved['binding']!=digest(current):
                    old=saved.get('mix_frames')
                    new=current['clips'][0].get('mix_frames')
                    if old and new and old!=new and saved.get('fps')==p['fps']:
                        delta=(new[0]-old[0])/p['fps']
                        if delta:
                            return f"混音{'前移' if delta<0 else '后移'} {abs(delta):.3g} 秒，需复听"
                    return '混音或剪点已变化，需复听' if old or new else missing
            if r['verdict']=='fail':
                return '拼接检查未通过，需复审：'+r.get('note','')[:160]
            return '' if _reviewed_cut(root,p,w,c,r,_review_scope(data,[left,right])) else missing
        except (KeyError,OSError,ValueError,StopIteration,TypeError,IndexError):
            return missing
    return missing


def pair_checked(root,p,data,w,left,right):
    return not pair_issue(root,p,data,w,left,right)


def require_take_review(root,p,s,t):
    w=state(root)
    if not w.get('plan') or w.get('binding')!=project_binding(root,p):
        raise ValueError('制作约定缺失或已过期，不能批准旧验收范围下的素材')
    binding=take_binding(root,p,s,t)
    r=next((r for r in reversed(w.get('reviews',[])) if r.get('kind')=='take' and r.get('take')==t['id']),None)
    if not r or r.get('revision')!=w.get('revision') or r['verdict']!='pass' or r['binding']!=binding:
        raise ValueError('需 workflow.py inspect 的实际逐镜视听检查记录，单条--note不能批准')


def authorize(root,p,data,shots,evidence,kind='initial',base_take=None):
    w=ready(root,p,data)
    if kind not in ('initial','retake') or not evidence.strip() or not shots or len(shots)!=len(set(shots)):
        raise ValueError('授权需明确镜头、类型和用户原话依据')
    allids={s['id'] for s in data['shots']}
    if any(s not in allids for s in shots):raise ValueError('授权镜号不存在')
    tasks=read(root/'tasks.json')['takes']
    if kind=='initial' and any(t['shot_id'] in shots for t in tasks):raise ValueError('已有任务不能再次授权为首次生成')
    if kind=='retake':
        if len(shots)!=1 or not any(t['id']==base_take and t['shot_id']==shots[0] for t in tasks):
            raise ValueError('重拍授权须单独指定一个镜头及已有候选--base-take')
    g={'id':'G'+stamp(),'shots':shots,'kind':kind,'user_evidence':evidence,'base_take':base_take,
       'prior_ids':[t['id'] for t in tasks if t['shot_id'] in shots], 'revision':w['revision'],
       'inputs':{s['id']:inputs(root,p,s) for s in data['shots'] if s['id'] in shots},'consumed':{}}
    w['grants'].append(g);save(root/'workflow.json',w)
    return g


def require_submission(root,p,data,s,retake,grant_id=None,issue_key=None,*,verified_asset=None,confirmed_retake=False):
    w=ready(root,p,data)
    if w.get('hold'):raise ValueError('制作已停止：'+w['hold']['reason']+'；只允许本地分析/剪辑和恢复原任务')
    check_graphics(data,w)
    tasks=read(root/'tasks.json')['takes'];prior=[t for t in tasks if t['shot_id']==s['id']]
    # Only an explicitly rejected request is proven not accepted; unknown and other states remain prior attempts.
    accepted_prior = [t for t in prior if t.get('status') != 'submission_rejected'] if auto_enabled(p) else prior
    prior_asset = auto_enabled(p) and verified_asset is not None
    if bool(accepted_prior or prior_asset)!=bool(retake):raise ValueError('首次与重拍类型不符，不能用新任务绕过重拍授权')
    if auto_enabled(p):
        if not retake and len(prior) >= 3:
            raise ValueError('该镜头首次提交已多次被明确拒绝，需检查供应商配置')
        if retake:
            if not isinstance(issue_key,str) or not issue_key.strip():
                raise ValueError('重做必须提供稳定的问题标识 --issue-key')
            issue_takes=[t for t in prior if t.get('auto_issue')==issue_key]
            if sum(1 for t in issue_takes if t.get('status')=='submission_rejected') >= 3:
                raise ValueError('该问题的重做请求已多次被明确拒绝，需检查供应商配置')
            count=sum(1 for t in issue_takes if t.get('status')!='submission_rejected')
            if count >= p['auto_flow']['same_issue_limit']:
                raise ValueError('该镜头同一问题已达到重做上限')
        if not retake or confirmed_retake:
            return 'auto-flow'
    elif not pilot_confirmed(root,p,data,w):
        if s['id'] not in w['plan']['pilot_shots']:
            raise ValueError('代表性样片尚未完成实际拼接视听与用户风格确认，禁止扩量')
    elif not retake:
        completed=list(w['plan']['pilot_shots'])
        for batch in w['plan']['batches']:
            if s['id'] in batch:break
            completed.extend(batch)
        for sid in completed:selected(root,p,data,sid)
        full=[x['id'] for x in data['shots']]
        for a,b in zip(full,full[1:]):
            if a in completed and b in completed and not pair_checked(root,p,data,w,a,b):
                raise ValueError(a+'→'+b+' 尚未实际拼接验收，禁止进入下一批')
    grants=[g for g in w['grants'] if not grant_id or g['id']==grant_id]
    for g in reversed(grants):
        if g['revision']!=w['revision'] or g['kind']!=('retake' if retake else 'initial') or s['id'] not in g['shots'] or s['id'] in g['consumed']:continue
        if g['inputs'].get(s['id'])!=inputs(root,p,s):continue
        if retake and g['prior_ids']!=[t['id'] for t in tasks if t['shot_id'] in g['shots']]:continue
        return g['id']
    raise ValueError('缺少当前镜头的有效首次/一次性重拍范围授权；--retake不能替代具体授权')


def consume(root,grant_id,sid,request_id):
    if grant_id == 'auto-flow':
        return
    w=state(root);g=next(g for g in w['grants'] if g['id']==grant_id)
    if sid in g['consumed']:raise ValueError('此镜授权已消费，不能重复提交')
    g['consumed'][sid]={'request':request_id};save(root/'workflow.json',w)


@verification()
def require_delivery(root,p,data):
    w=ready(root,p,data)
    if w.get('hold'):raise ValueError('当前整片未通过/制作停止，只能导出审阅版：'+w['hold']['reason'])
    check_graphics(data,w)
    if not auto_enabled(p) and not pilot_confirmed(root,p,data,w):
        raise ValueError('样片风格尚未实际确认，不能正式交付')
    ids=[s['id'] for s in data['shots']]
    chosen = [selected(root,p,data,sid) for sid in ids]
    if len(chosen)<2:return
    by_id = {c['id']:c for c in w['cuts']}
    snapshot = _cut_inputs(root,p,data,w,chosen)
    for i,(a,b) in enumerate(zip(ids,ids[1:])):
        current = dict(snapshot,clips=snapshot['clips'][i:i+2])
        issue=_pair_issue(root,p,data,w,a,b,chosen[i:i+2],by_id,current)
        if issue:raise ValueError(a+'→'+b+' '+issue)


def _require_final_inputs(root,p,data):
    from common import preflight
    preflight(root,p,data)  # Always the full current project, without generation exceptions.
    require_delivery(root,p,data)


@verification()
def require_final_review(root,p,data):
    _require_final_inputs(root,p,data)
    from review import final_export
    path, original = final_export(root,p,data)
    binding=digest({'input':original['input'],'media':original['video']})
    w=state(root)
    r=next((r for r in reversed(w['reviews']) if r.get('kind')=='final' and r.get('media')==str(path.relative_to(root))),None)
    if (not r or r['verdict']!='pass' or r['binding']!=binding or r.get('sha256')!=original['video']
            or r.get('manifest_sha256',original['manifest'])!=original['manifest']
            or any(r.get('checks',{}).get(k,{}).get('status')!='pass'
                   or not isinstance(r.get('checks',{}).get(k,{}).get('evidence'),str)
                   or not r['checks'][k]['evidence'].strip() for k in required_checks(p,w,'final',data['shots']))):
        raise ValueError('缺少当前正式导出的完整视听/叙事验收，技术导出不能当交付通过')


def assemble(root,p,data,kind,shot_ids,take_ids):
    w=ready(root,p,data)
    allids=[s['id'] for s in data['shots']]
    indexes=[allids.index(s) for s in shot_ids]
    if not indexes or indexes!=list(range(indexes[0],indexes[0]+len(indexes))):raise ValueError('须按片序拼接连续镜头')
    if kind=='pilot' and shot_ids!=w['plan'].get('pilot_shots'):raise ValueError('样片须按约定镜号拼接')
    if len(shot_ids)!=len(take_ids):raise ValueError('为每镜明确指定候选--takes，不默认最新最好')
    tasks=read(root/'tasks.json')['takes'];work=copy.deepcopy(data)
    for sid,tid in zip(shot_ids,take_ids):
        match = [t for t in tasks if t.get('id') == tid]
        if len(match) != 1 or match[0].get('shot_id') != sid:
            raise ValueError(sid + ' 指定候选不唯一或不属于该镜')
        t = match[0]
        if t['status'] not in ('downloaded','approved'):raise ValueError('拼接需要已下载素材')
        s=next(s for s in work['shots'] if s['id']==sid);take_binding(root,p,s,t);s['selected_take']=tid
    from edit import render
    preview=render(root,p,work,preview=True,preflight_shots=shot_ids)
    manifest=read(preview.with_suffix('.json'));timeline={};start=0
    for c in manifest['clips']:timeline[c['shot']]=(start,c);start+=c['duration']
    graph=[];labels=[]
    for i,sid in enumerate(shot_ids):
        start,c=timeline[sid]
        if c['placeholder'] or c['take']!=take_ids[i]:raise ValueError('序列包含占位或未指定素材')
        end=start+c['duration']
        graph.extend([f'[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{i}]',f'[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{i}]'])
        labels.append(f'[v{i}][a{i}]')
    graph.append(''.join(labels)+f'concat=n={len(shot_ids)}:v=1:a=1[v][a]')
    cid='C'+stamp();path=root/'outputs'/f'{kind}-{cid}.mp4'
    run([binary('ffmpeg'),'-v','error','-nostdin','-y','-i',str(preview),'-filter_complex',';'.join(graph),'-map','[v]','-map','[a]','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(path)])
    c={'id':cid,'kind':kind,'shots':shot_ids,'takes':take_ids,'file':str(path.relative_to(root)),
       'manifest_version':2, 'fps':p['fps'], 'clips':[timeline[sid][1] for sid in shot_ids],
       'sha256':file_hash(path),'binding':cut_binding(root,p,data,w,take_ids),'graphics_usage':graphics_usage({'shots':[s for s in data['shots'] if s['id'] in shot_ids]})}
    w=state(root);w['cuts'].append(c);save(root/'workflow.json',w)
    return c


def summary(root,p,data):
    w=state(root)
    result={'configured':bool(w.get('plan')),'hold':w.get('hold'),'graphics':graphics_usage(data)}
    try:
        ready(root,p,data,w);result.update(current=True,pilot_confirmed=pilot_confirmed(root,p,data,w))
    except (ValueError,KeyError,OSError,TypeError) as e:result.update(current=False,pilot_confirmed=False,reason=str(e))
    return result


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('command',choices=['configure','authorize','assemble','inspect','confirm','hold','release','status'])
    a.add_argument('project');a.add_argument('--file');a.add_argument('--shots',nargs='+');a.add_argument('--takes',nargs='+')
    a.add_argument('--kind',default='initial');a.add_argument('--evidence');a.add_argument('--base-take');a.add_argument('--cut');a.add_argument('--reason')
    args=a.parse_args();root,p,data=load(args.project)
    if args.command=='status':print(__import__('json').dumps(summary(root,p,data),ensure_ascii=False,indent=2));return
    with lock(root):
        if args.command=='configure':result=configure(root,p,data,read(args.file))
        elif args.command=='authorize':result=authorize(root,p,data,args.shots,args.evidence or '',args.kind,args.base_take)
        elif args.command=='assemble':
            if args.kind not in ('pilot','sequence'):raise ValueError('assemble --kind pilot/sequence')
            result=assemble(root,p,data,args.kind,args.shots or [],args.takes or [])
        elif args.command=='inspect':result=inspect(root,p,data,read(local(root,args.file)))
        elif args.command=='confirm':confirm(root,p,data,args.cut,args.evidence or '');result='仅记录用户已经作出的样片风格确认'
        else:
            w=state(root)
            if args.command=='hold':
                if not args.reason:raise ValueError('停止需具体原因')
                w['hold']={'reason':args.reason,'at':stamp()}
            else:
                if not args.evidence:raise ValueError('解除停止需用户明确继续依据，不授权任何新生成')
                w.setdefault('history',[]).append({'event':'release','old_hold':w.pop('hold',None),'user_evidence':args.evidence,'at':stamp()})
            save(root/'workflow.json',w);result=w.get('hold') or '已解除停止，范围授权/样片门槛仍有效'
        print(__import__('json').dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,TypeError,OSError,StopIteration) as e:raise SystemExit(str(e) or '缺少对应镜头/候选/证据')
