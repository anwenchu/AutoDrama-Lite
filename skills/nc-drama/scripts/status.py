"""Read-only project progress derived from real artifacts, never from conversation memory."""
import argparse
import json
import os
from common import load, read, local, file_hash, inputs
from review import stage_status, latest_final, stage_fingerprint
from budget import used


def count_good(items, predicate):
    count=0
    for item in items:
        try:
            if predicate(item):count+=1
        except (ValueError,KeyError,OSError,StopIteration,TypeError):pass
    return count


def progress(root,p,data):
    shots=data.get('shots',[]);n=len(shots)
    assets=read(root/'assets.json')['items']
    tasks=read(root/'tasks.json')['takes']
    from art import approved_asset
    from speech import checked_speech
    good_art=count_good(assets,lambda a:bool(approved_asset(root,p,a['id'])))
    good_frames=count_good(shots,lambda s:bool(s.get('first_frame')) and local(root,s['first_frame']).is_file())
    voices=[s for s in shots if s.get('narration')]
    good_voices=count_good(voices,lambda s:bool(checked_speech(root,p,s)))
    def selected(s):
        t=next(t for t in tasks if t['id']==s.get('selected_take') and t['shot_id']==s['id'])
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
    if output:
        try:
            stage_fingerprint(root,p,data,'post')
            export_status='已导出，'+('全片验收通过' if reviews['post']=='pass' else '待全片验收')
        except (ValueError,KeyError,OSError,StopIteration):export_status='正式导出已过期/需重新合成'
    preview_files=list((root/'outputs').glob('*preview*.mp4'))
    if not script_current:next_action='完成/重新核对剧本节拍与分镜'
    elif reviews['script']!='pass':next_action='调用 $nc-drama-script 完成剧本审查并记录版本'
    elif good_art<len(assets) or good_frames<n:next_action='调用 $nc-drama-art 完成定妆/场景/首帧并批准绑定'
    elif reviews['art']!='pass':next_action='调用 $nc-drama-art 完成美术阶段审查并记录版本'
    elif good_voices<len(voices):next_action='调用 $nc-drama-post 完成配音；保持导演设定镜长'
    elif reviews['director']!='pass':next_action='调用 $nc-drama-director 完成分镜审查'
    elif reviews['preflight']!='pass':next_action='调用 $nc-drama-review 进行生成前审查'
    elif selected_count<n:next_action='检查费用授权后生成/恢复剩余视频并选片'
    elif reviews['post']!='pass':next_action='调用 $nc-drama-post 合成或完成全片验收'
    else:next_action='当前版本已验收，可交付'
    if any(b['state'] in ('submitting','submission_unknown') for b in blocked):
        next_action='先核查提交结果不明的任务，用已确认远端 ID 恢复，禁止重复付费提交'
    config=read(root/'provider.json')
    return {'project':p.get('title',root.name),'shots':n,'stages':[
        {'name':'剧本','artifact':'草稿已核对' if script_current else '未完成/已变化','review':reviews['script']},
        {'name':'美术','artifact':f'批准 {good_art}/{len(assets)}；已绑定首帧 {good_frames}/{n}','review':reviews['art']},
        {'name':'导演分镜','artifact':f'{n} 镜草稿','review':reviews['director']},
        {'name':'配音','artifact':f'有效缓存 {good_voices}/{len(voices)}','review':'实际听感需审查'},
        {'name':'生成前审查','artifact':'当前输入版本','review':reviews['preflight']},
        {'name':'视频','artifact':f'已批准选片 {selected_count}/{n}；任务 {len(tasks)}','review':'逐镜检查'},
        {'name':'交付','artifact':export_status+f'；技术预演 {len(preview_files)} 份','review':reviews['post']}],
        'budget':{'policy':p.get('budget',{'authorized':False,'limit_usd':'0'}),'reserved_or_settled_usd':str(used(root))},
        'api_key_in_current_process':bool(os.environ.get(config.get('api_key_env','XAI_API_KEY'))),
        'task_problems':blocked,'next_action':next_action}


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('project')
    a.add_argument('--json',action='store_true');a.add_argument('--write',action='store_true')
    args=a.parse_args();root,p,data=load(args.project);state=progress(root,p,data)
    if args.json:print(json.dumps(state,ensure_ascii=False,indent=2));return
    lines=[f"项目：{state['project']}",'','| 环节 | 产物 | 审查状态 |','|---|---|---|']
    labels={'pending':'待审查','stale':'已过期','pass':'通过','fail':'未通过'}
    for row in state['stages']:lines.append(f"| {row['name']} | {row['artifact']} | {labels.get(row['review'],row['review'])} |")
    lines+=['',f"费用：{state['budget']}",f"当前进程 API 密钥：{'已设置（未验证权限）' if state['api_key_in_current_process'] else '未设置'}",
            f"下一步：{state['next_action']}"]
    if state['task_problems']:lines.append('异常任务：'+json.dumps(state['task_problems'],ensure_ascii=False))
    text='\n'.join(lines)+'\n';print(text)
    if args.write:(root/'progress.md').write_text(text,encoding='utf-8')


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,OSError,TypeError) as e:raise SystemExit('进度读取失败，请先修复项目数据：'+str(e))
