"""Read-only project progress derived from real artifacts, never from conversation memory."""
import argparse
import json
import os
from common import load, read, local, file_hash, inputs, verification
from review import stage_status, latest_final
from budget import used
from auto_flow import enabled as auto_enabled


def count_good(items, predicate):
    count=0
    for item in items:
        try:
            if predicate(item):count+=1
        except (ValueError,KeyError,OSError,StopIteration,TypeError):pass
    return count


@verification()
def progress(root,p,data):
    auto=auto_enabled(p)
    shots=data.get('shots',[]);n=len(shots)
    assets=read(root/'assets.json')['items']
    tasks=read(root/'tasks.json')['takes']
    from art import approved_asset
    from speech import checked_speech
    good_art=count_good(assets,lambda a:bool(approved_asset(root,p,a['id'])))
    good_frames=count_good(shots,lambda s:bool(s.get('first_frame')) and local(root,s['first_frame']).is_file())
    native = p.get('audio_mode') == 'native'
    voices=[s for s in shots if s.get('narration')] if not native else []
    good_voices=count_good(voices,lambda s:bool(checked_speech(root,p,s)))
    def selected(s):
        t=next(t for t in tasks if t['id']==s.get('selected_take') and t['shot_id']==s['id'])
        from workflow import require_take_review
        require_take_review(root,p,s,t)
        return t['status']=='approved' and t['fingerprint']==inputs(root,p,s) and file_hash(local(root,t['file']))==t['sha256']
    selected_count=count_good(shots,selected)
    reviews={s:stage_status(root,p,data,s) for s in ('script','art','director','preflight','post')}
    script_current=bool(shots) and data.get('script_sha256')==file_hash(root/'script.md')
    blocked=[{'id':t['id'],'shot':t['shot_id'],'state':t['status']} for t in tasks
             if t['status'] in ('submitting','submission_unknown','submission_rejected','failed')]
    blocked.extend({'id':c['id'],'asset':a['id'],'state':c['status']} for a in assets
                   for c in a.get('candidates',[]) if c['status'] in ('submission_unknown','submission_rejected','failed'))
    output=latest_final(root)
    export_status='未正式导出'
    delivery={'accepted':False,'file':None,'reason':export_status}
    if output:
        movie=output.with_suffix('.mp4')
        if movie.is_file() and not movie.is_symlink() and movie.parent.resolve()==root.resolve()/'outputs':
            delivery['file']=str(movie.relative_to(root))
        if reviews['post']=='pass':
            export_status='已导出，全片验收通过'
            delivery.update(accepted=True,reason='')
        else:
            from workflow import require_final_review
            try:
                require_final_review(root,p,data)
                reason='后期审查尚未通过'
            except (ValueError,KeyError,OSError,StopIteration,TypeError) as exc:
                reason=str(exc) or '审查依据缺失'
            delivery['reason']=reason
            export_status='正式导出需复审，'+reason
    preview_files=list((root/'outputs').glob('*preview*.mp4'))
    from workflow import summary
    production = summary(root,p,data)
    available = count_good(shots, lambda s:any(t.get('file') and t['shot_id']==s['id'] and t.get('fingerprint')==inputs(root,p,s) and file_hash(local(root,t['file']))==t.get('sha256') for t in tasks))
    if not script_current:next_action='完成/重新核对剧本节拍与分镜'
    elif reviews['script']!='pass':next_action='在看板核对定稿与完整剧本审查' if auto else '调用 $nc-drama-script 完成剧本审查并记录版本'
    elif auto:
        if not production['current']:
            next_action='在看板核对制作约定和相邻镜头衔接'
        elif reviews['post']=='pass':
            next_action='当前版本已验收，可交付'
        elif available==n and selected_count<n:
            next_action='在看板审查已有候选，未实际视听不通过，不自动重拍'
        elif selected_count==n:
            next_action='在看板核对全片审查、剪点与交付'
        else:
            next_action='按看板当前段落的进度和检查结果继续，不重复提交'
    elif reviews['director']=='fail':next_action='调用 $nc-drama-director 修复未通过的分镜，再继续首帧制作'
    elif (good_art<len(assets) or good_frames<n) and available<n:next_action='调用 $nc-drama-art 完成定妆/场景/首帧并批准绑定'
    elif reviews['art']!='pass':next_action='调用 $nc-drama-art 完成美术阶段审查并记录版本'
    elif good_voices<len(voices):next_action='调用 $nc-drama-post 完成配音；保持导演设定镜长'
    elif reviews['director']!='pass':next_action='调用 $nc-drama-director 完成分镜审查'
    elif reviews['preflight']!='pass':next_action='调用 $nc-drama-review 进行生成前审查'
    elif not production['current']:next_action='配置/复核制作约定、代表性样片、分批与相邻镜头衔接'
    elif available==n and selected_count<n:next_action='审查已有素材并择优选片；不得自动重拍或重复生成'
    elif not production['pilot_confirmed']:next_action='只完成约定样片，实际拼接视听后记录用户风格确认；禁止扩量'
    elif selected_count<n:next_action='按范围授权继续当前批；上一批选片与相邻拼接检查完成后才能扩量'
    elif reviews['post']!='pass':next_action='调用 $nc-drama-post 合成或完成全片验收'
    else:next_action='当前版本已验收，可交付'
    from quality import enabled, assessment_status
    creative = {'policy':p.get('creative_policy') or 'legacy', 'checks':{s:assessment_status(root,p,data,s) for s in ('script','director')}}
    if not enabled(p):
        creative['limitation']='旧项目未启用企业创作门槛，不代表已通过新标准'
    elif creative['checks']['script']!='pass' or (not auto and creative['checks']['director']!='pass'):
        next_action='先完成 creative.json 与表演/声音方案，并记录当前版本创作审查；禁止用通用note代替'
    if production.get('hold'):
        next_action='制作停止/整片未通过：'+production['hold']['reason']+'；先审视人物戏与衔接，只做本地分析，不新增付费生成'
        export_status='当前作品未通过，禁止当成可交付成片'
    if any(b['state'] in ('submitting','submission_unknown') for b in blocked):
        next_action='先核查提交结果不明的任务，用已确认远端 ID 恢复，禁止重复付费提交'
    config=read(root/'provider.json')
    budget_policy = ({'mode':'confirmed_retake','authorized':False,'requires_confirmation':True,'limit_usd':p['auto_flow']['retake_budget_usd']}
                     if auto else p.get('budget',{'authorized':False,'limit_usd':'0'}))
    return {'project':p.get('title',root.name),'shots':n,'stages':[
        {'name':'剧本','artifact':'草稿已核对' if script_current else '未完成/已变化','review':reviews['script']},
        {'name':'美术','artifact':f'批准 {good_art}/{len(assets)}；已绑定首帧 {good_frames}/{n}','review':reviews['art']},
        {'name':'导演分镜','artifact':f'{n} 镜草稿','review':reviews['director']},
        {'name':'原生对白' if native else '配音',
         'artifact':f'有对白镜头 {sum(bool(s.get("dialogue")) for s in shots)}/{n}；随视频生成声音' if native else f'有效缓存 {good_voices}/{len(voices)}',
         'review':'实际台词/口型待视频验收' if native else '实际听感需审查'},
        {'name':'生成前审查','artifact':'当前输入版本','review':reviews['preflight']},
        {'name':'视频','artifact':f'有效已下载 {available}/{n}；已批准选片 {selected_count}/{n}；任务 {len(tasks)}','review':'逐镜检查'},
        {'name':'交付','artifact':export_status+f'；技术预演 {len(preview_files)} 份','review':reviews['post']}],
        'budget':{'policy':budget_policy,'reserved_or_settled_usd':str(used(root,retakes_only=auto))},
        'api_key_in_current_process':bool(os.environ.get(config.get('api_key_env','XAI_API_KEY'))),
        'delivery':delivery,'production':production, 'creative':creative, 'task_problems':blocked,'next_action':next_action}


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('project')
    a.add_argument('--json',action='store_true');a.add_argument('--write',action='store_true')
    args=a.parse_args();root,p,data=load(args.project);state=progress(root,p,data)
    if args.json:print(json.dumps(state,ensure_ascii=False,indent=2));return
    lines=[f"项目：{state['project']}",'','| 环节 | 产物 | 审查状态 |','|---|---|---|']
    labels={'pending':'待审查','stale':'已过期','pass':'通过','fail':'未通过'}
    for row in state['stages']:lines.append(f"| {row['name']} | {row['artifact']} | {labels.get(row['review'],row['review'])} |")
    lines+=['', '创作门槛：'+json.dumps(state['creative'],ensure_ascii=False),f"费用：{state['budget']}",f"当前进程 API 密钥：{'已设置（未验证权限）' if state['api_key_in_current_process'] else '未设置'}",
            f"下一步：{state['next_action']}"]
    if state['task_problems']:lines.append('异常任务：'+json.dumps(state['task_problems'],ensure_ascii=False))
    text='\n'.join(lines)+'\n';print(text)
    if args.write:(root/'progress.md').write_text(text,encoding='utf-8')


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,OSError,TypeError) as e:raise SystemExit('进度读取失败，请先修复项目数据：'+str(e))
