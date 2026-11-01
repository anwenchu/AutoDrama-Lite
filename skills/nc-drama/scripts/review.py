"""Version-bound stage review records. Records evidence; does not pretend to inspect media."""
import argparse
from common import read, save, load, digest, file_hash, local, fingerprint, lock, stamp, inputs

STAGES = ('script', 'art', 'director', 'preflight', 'post')


def post_inputs(root, p, data):
    tasks = read(root/'tasks.json')['takes']
    media = []
    for s in data['shots']:
        t = next((t for t in tasks if t['id'] == s.get('selected_take')), None)
        media.append({'shot':{k:s.get(k) for k in ('id','narration','edit','speech','sfx','highlights','selected_take')},
            'take_id':t.get('id') if t else None, 'generation_input':inputs(root,p,s),
            'video_hash':file_hash(local(root,t['file'])) if t and t.get('file') else None,
            'voice_hash':file_hash(local(root,s['speech']['file'])) if s.get('speech') else None,
            'words_hash':file_hash(local(root,s['speech']['words_file'])) if s.get('speech') else None,
            'sfx_hashes':[file_hash(local(root,c['file'])) for c in s.get('sfx',[])]})
    return digest({'project':{k:p.get(k) for k in ('width','height','fps','ratio','audio_mode','tts','subtitles','bgm')},'media':media,
                   'bgm_hash':file_hash(local(root,p['bgm']['file'])) if p.get('bgm') else None})


def latest_final(root):
    choices = sorted((root/'outputs').glob('final-*.json'))
    return choices[-1] if choices else None


def stage_fingerprint(root, p, data, stage):
    if stage == 'script':
        cast = [{k:v for k,v in c.items() if k!='reference'} for c in p.get('characters',[])]
        return digest({'script':file_hash(root/'script.md'), 'cast':cast, 'target':p['target_seconds'],
                       'source':file_hash(root/'source.md') if (root/'source.md').exists() else None})
    if stage == 'art':
        library = read(root/'assets.json')['items']
        from art import approved_asset
        return digest({'style':p.get('style'),'assets':[
            {'definition':{k:v for k,v in a.items() if k not in ('candidates','selected')},
             'selected':approved_asset(root,p,a['id'])['sha256']} for a in library]})
    if stage == 'director':
        return digest({'script':file_hash(root/'script.md'), 'shots':[
            {k:v for k,v in s.items() if k not in ('speech','selected_take','edit','frame_history','sfx','highlights')}
            for s in data['shots']]})
    if stage == 'preflight':
        return fingerprint(root,p,data)
    if stage == 'post':
        manifest_path = latest_final(root)
        if not manifest_path:
            raise ValueError('没有正式导出，预演不能作为正式验收')
        m = read(manifest_path)
        if m.get('preview') is not False or m.get('inputs_fingerprint') != post_inputs(root,p,data):
            raise ValueError('导出已过期或未绑定输入，请重新合成')
        video = manifest_path.with_suffix('.mp4')
        return digest({'input':m['inputs_fingerprint'],'video':file_hash(video),
                       'manifest':file_hash(manifest_path)})
    raise ValueError('未知审查阶段')


def stage_status(root,p,data,stage):
    reviews = read(root/'reviews.json')
    record = reviews.get('stages',{}).get(stage)
    if not record:
        return 'pending'
    try:
        current = stage_fingerprint(root,p,data,stage)
    except (ValueError, KeyError, OSError, StopIteration):
        return 'stale'
    if record.get('fingerprint') != current:
        return 'stale'
    return record['status']


def record(root,p,data,stage,verdict,note,findings,reviewer='codex'):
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
    fp = stage_fingerprint(root,p,data,stage)
    state = read(root/'reviews.json')
    entry = {'stage':stage,'status':verdict,'fingerprint':fp,'note':note,'reviewer':reviewer,
             'findings':findings,'recorded_at':stamp()}
    state.setdefault('stages',{})[stage] = entry
    state.setdefault('history',[]).append(entry)
    if stage == 'preflight':
        state.update(fingerprint=fp,preflight=verdict,findings=findings)
    save(root/'reviews.json',state)
    return entry


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('project');a.add_argument('stage',choices=STAGES)
    a.add_argument('--verdict',choices=['pass','fail'],required=True)
    a.add_argument('--note',required=True)
    a.add_argument('--findings',help='项目内问题清单 JSON 路径')
    a.add_argument('--reviewer',choices=['codex','user'],default='codex')
    args=a.parse_args();root,p,data=load(args.project)
    with lock(root):
        findings=read(local(root,args.findings)) if args.findings else []
        record(root,p,data,args.stage,args.verdict,args.note,findings,args.reviewer)
        print(args.stage,args.verdict,'已记录；修改后自动判定过期')


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,OSError,StopIteration) as e:raise SystemExit(str(e) or '缺少所需产物')
