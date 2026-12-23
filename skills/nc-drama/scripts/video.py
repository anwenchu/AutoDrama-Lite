"""Small JSON API bridge and local media import. No automatic resubmission."""
import argparse
import json
import os
import sqlite3
from pathlib import Path
import shutil
import urllib.request
import urllib.parse
from common import read, save, load, shot, inputs, preflight, lock, probe, local, file_hash, stamp, digest, managed_database


def field(data, path):
    for key in path.split('.'):
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def urlcheck(url):
    u = urllib.parse.urlparse(url)
    if u.scheme not in ('https', 'http') or not u.hostname or u.username or u.password:
        raise ValueError('接口/下载地址必须为 HTTP(S)，不能内嵌凭据')
    if u.hostname.endswith('.invalid'):
        raise ValueError('请先按官方文档替换示例供应商配置')
    return url


def request(url, config, body=None):
    urlcheck(url)
    key = os.environ.get(config['api_key_env'])
    if not key:
        raise ValueError('缺少环境变量 ' + config['api_key_env'])
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
          headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    # Do not send provider credentials across redirects.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as r:
        return json.load(r)


def substitute(value, values):
    if isinstance(value, dict):
        return {k: substitute(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v, values) for v in value]
    return values.get(value, value) if isinstance(value, str) else value


def latest(tasks, sid):
    return next(t for t in reversed(tasks['takes']) if t['shot_id'] == sid)


def require_managed_submission(root, project, shot_id, retake, issue_key):
    """Require the local coordinator's single-use permit for managed projects.

    This is an accidental-bypass guard, not isolation against the same OS user.
    Old standalone projects have no parent workflow database and are unchanged.
    """
    from auto_flow import enabled
    db_path = managed_database(root)
    if db_path is None:
        if os.environ.get('VIDEO_FLOW_SUBMISSION_TOKEN') or os.environ.get('VIDEO_FLOW_MANAGED_ENGINE') == '1':
            raise ValueError('受管视频提交缺少工作台数据库')
        return
    if not enabled(project):
        raise ValueError('工作台项目缺少受管视频配置，未提交')
    try:
        from video_flow.submission_permit import consume
        permit = consume(root)
        if (permit.get('shot_id') != shot_id or permit.get('retake') is not retake
                or permit.get('issue_key') != issue_key):
            raise ValueError('视频提交许可与镜头或重做参数不符')
        # The caller holds the engine operation lock. Recheck the coordinator's
        # authoritative storyboard review against the file read under that lock.
        from video_flow.engine import project_engine_dir
        from video_flow.store import Store
        with sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT j.*,s.engine_id FROM jobs j "
                             "JOIN shots s ON s.id=j.shot_id WHERE j.id=?", (permit.get('job_id'),)).fetchone()
            expected = ('video_retake' if retake else 'video', 'submitting', shot_id, issue_key)
            actual = (row['kind'], row['state'], row['engine_id'], row['issue_key'] or None) if row else None
            if actual != expected:
                raise ValueError('本地视频任务不存在、已处理或参数不符')
            flow_project = db.execute('SELECT * FROM project').fetchone()
            segment = db.execute('SELECT * FROM segments WHERE id=?', (row['segment_id'],)).fetchone()
            if (not flow_project or flow_project['paused'] or flow_project['state'] == '讨论' or not segment
                    or segment['stage'] != '视频' or segment['version'] != row['segment_version']
                    or segment['script_id'] != row['script_id']):
                raise ValueError('本地项目暂停或任务版本已变化，未提交视频')
            if project_engine_dir({**dict(flow_project), 'path':str(db_path.parent)}) != root.resolve():
                raise ValueError('引擎项目目录与本地工作流不一致')
            pending = db.execute("SELECT 1 FROM events WHERE (kind IN "
                "('script_impact_pending','script_sync_pending','video_settings_sync_pending') "
                "OR (kind='budget_sync_pending' AND ?='video_retake')) AND state='pending' LIMIT 1",
                (row['kind'],)).fetchone()
            if pending or Store.segment_needs_timeline_sync(db, row['segment_id']) or Store.pending_storyboard_write(db):
                raise ValueError('剧本、创作、分镜或视频设置尚未同步，未提交视频')
            problem = Store.storyboard_review_problem(db, db_path.parent, flow_project, segment)
            if problem:
                raise ValueError(problem + '；未提交视频')
            frame_problem = Store.first_frame_problem(db, db_path.parent, flow_project, segment, allow_prior=True)
            if frame_problem:
                raise ValueError(frame_problem + '；未提交视频')
        return permit
    except (OSError, sqlite3.Error, KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError('无法核验本地工作流视频提交许可') from exc


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('command', choices=['submit', 'poll', 'download', 'import', 'frame', 'approve', 'status', 'plan', 'recover'])
    a.add_argument('project')
    a.add_argument('shot_id', nargs='?')
    a.add_argument('file', nargs='?')
    a.add_argument('--retake', action='store_true')
    a.add_argument('--managed-plan', action='store_true', help=argparse.SUPPRESS)
    a.add_argument('--issue-key', help='自动模式下重做问题的稳定标识；相同问题最多两次')
    a.add_argument('--grant', help='workflow.py authorize的一次性范围授权ID；省略时匹配有效授权')
    a.add_argument('--note')
    a.add_argument('--take', help='查询、下载或选择指定历史候选 ID')
    a.add_argument('--remote-id', help='核实过的远端任务 ID，用于 recover')
    args = a.parse_args()
    root = Path(args.project).resolve()
    with lock(root):
        # Read the storyboard only after acquiring the same lock used by writers.
        database = managed_database(root)
        if database is not None or args.managed_plan or os.environ.get('VIDEO_FLOW_SUBMISSION_TOKEN'):
            # Managed secrets may only be supplied by the coordinator. Never
            # load keys from mutable project files, including for a plan.
            p, data = read(root / 'project.json'), read(root / 'shots.json')
        else:
            root, p, data = load(root)
        tasks = read(root / 'tasks.json')
        if args.command == 'status':
            for t in tasks['takes']:
                print(t['shot_id'], t['id'], t['status'])
            return
        s = shot(data, args.shot_id)
        if args.command == 'frame':
            from art import store_image
            if not args.file:
                raise ValueError('frame 需要本地图片路径')
            c = {'id': s['id'] + '-' + stamp()}
            store_image(root, Path(args.file).read_bytes(), c)
            old = s.get('first_frame')
            if old and old != c['file']:
                s.setdefault('frame_history', []).append(old)
            library = read(root / 'assets.json')
            frame_ids = {a['id'] for a in library['items'] if a['kind'] == 'frame'}
            s['art_refs'] = [aid for aid in s.get('art_refs', []) if aid not in frame_ids]
            s['first_frame'] = c['file']
            s['selected_take'] = None
            save(root / 'shots.json', data)
            print(local(root, c['file']))
            return
        # Recovery must depend on the submitted task, not mutable/deleted source assets.
        current = inputs(root, p, s) if args.command in ('submit', 'import', 'plan', 'approve') else None
        if (database is not None and p.get('film_review') == 1 and
                ((args.command == 'submit' and os.environ.get('VIDEO_FLOW_SUBMISSION_TOKEN')) or
                 (args.command == 'plan' and args.managed_plan))):
            # Use the same read-only segment projection as the coordinator. Keep
            # raw generation inputs and all request hashes bound to the original.
            from video_flow.scoped_preflight import review_refs
            from film_story import ReviewProject
            with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
                db.row_factory = sqlite3.Row
                db.execute('BEGIN')
                p = ReviewProject(p, review_refs(db, root, shot_ids=[s['id']]))
        if args.command == 'plan':
            config = read(root / 'provider.json')
            if config.get('kind') != 'grok':
                raise ValueError('plan 当前用于 Grok 配置')
            from grok import build_body
            body = build_body(root, p, s, config)
            if args.managed_plan:
                from video_flow.payment import request_evidence
                body['_managed_request'] = request_evidence(config, body, current)
            if 'image' in body:
                body['image']['url'] = '(本地首帧将以 data URI 发送，未提交)'
            print(json.dumps(body, ensure_ascii=False, indent=2))
            return
        if args.command in ('submit', 'import'):
            managed_job = None
            if args.command == 'submit':
                permit = require_managed_submission(root, p, s['id'], args.retake, args.issue_key)
                if permit:
                    managed_job = permit['job_id']
            if managed_job:
                # The service switch can stop a job, never downgrade its review route.
                from video_flow.runtime_settings import require_enabled
                require_enabled()
                from video_flow.managed_preflight import validate as managed_preflight
                managed_preflight(root, p, data, managed_job, s['id'])
            else:
                preflight(root, p, data, shot_ids=[s['id']], allow_generation_exception=True)
            prior = [t for t in tasks['takes'] if t['shot_id'] == s['id']]
            if any(t['status'] in ('submitting', 'submission_unknown', 'submitted', 'running') for t in prior):
                raise ValueError('已有运行中或提交不明任务，先核查原任务')
            if args.command == 'submit' and prior and not args.retake:
                from auto_flow import enabled
                if not (enabled(p) and all(t['status'] == 'submission_rejected' for t in prior)):
                    raise ValueError('已有结果；下载用 download，确需新生成才加 --retake')
            config = read(root / 'provider.json') if args.command == 'submit' else None
            if managed_job:
                from video_flow.payment import require_target
                require_target(config)
            if config:
                urlcheck(config['submit_url'])
                if not os.environ.get(config['api_key_env']):
                    raise ValueError('缺少环境变量 ' + config['api_key_env'])
            # Validate/compile before persisting submission intent; local errors cannot incur a charge.
            body = None
            if config:
                if config.get('kind') == 'grok':
                    from grok import build_body
                    body = build_body(root, p, s, config)
                    if p.get('audio_mode') == 'narration' and s.get('narration'):
                        from speech import checked_speech
                        checked_speech(root, p, s)
                else:
                    from quality import generation_prompt
                    body = substitute(config['body'], {'$prompt': generation_prompt(p, s), '$seconds': s['seconds'],
                                      '$ratio': p['ratio'], '$id': ''})
            t = {'id': 'T' + stamp(), 'shot_id': s['id'], 'fingerprint': current,
                 'status': 'submitting', 'provider': config, 'provider_hash': digest(config)}
            if args.retake and args.issue_key:
                t['auto_issue'] = args.issue_key
            if args.command == 'import':
                if not args.file:
                    raise ValueError('import 需要本地视频路径')
                meta = probe(args.file)
                dest = root / 'videos' / (t['id'] + '.mp4')
                shutil.copyfile(args.file, dest)
                t.update(status='downloaded', file=str(dest.relative_to(root)), media=meta, sha256=file_hash(dest))
                tasks['takes'].append(t)
                save(root / 'tasks.json', tasks)
            else:
                from budget import quote, reserve
                from workflow import require_submission, consume
                from auto_flow import enabled as auto_enabled
                if managed_job:
                    from video_flow.payment import verify_final
                    amount, request_sha256 = verify_final(database, permit, config, body, current)
                    t.update(managed_job_id=managed_job, request_sha256=request_sha256)
                else:
                    amount = quote(config, 'video', body, auto=auto_enabled(p))
                # Only an exact source verified against the coordinator's immutable authorization
                # may count as an existing take when the engine never imported that media.
                asset = (permit['authorization'].get('confirmation') or {}).get('asset') if managed_job else None
                grant = require_submission(root, p, data, s, args.retake, amount, args.grant, args.issue_key,
                                           verified_asset=asset)
                reserve(root, p, t['id'], 'video', amount, retake=args.retake,
                        managed_job_id=managed_job, request_sha256=t.get('request_sha256'))
                # Consume before any network call; failures/unknown outcomes never restore permission.
                consume(root, grant, s['id'], t['id'], amount)
                t['workflow_grant'] = grant
                tasks['takes'].append(t)
                save(root / 'tasks.json', tasks)  # Persist intent before network.
                try:
                    if config.get('kind') != 'grok':
                        from quality import generation_prompt
                        body = substitute(config['body'], {'$prompt': generation_prompt(p, s), '$seconds': s['seconds'],
                                          '$ratio': p['ratio'], '$id': t['id']})
                    response = request(config['submit_url'], config, body)
                    remote_id = field(response, config['task_id_path'])
                    if not remote_id:
                        raise ValueError('响应缺少远端任务 ID')
                    t.update(status='submitted', remote_id=str(remote_id))
                except Exception as error:
                    from submission import failure
                    t.update(failure(error))
                    save(root / 'tasks.json', tasks)
                    if auto_enabled(p) and t['status'] == 'submission_rejected':
                        from budget import settle_explicit_rejection
                        settle_explicit_rejection(root, t['id'], t['http_status'])
                    raise ValueError(t['reason'])
                save(root / 'tasks.json', tasks)
        else:
            t = (next(t for t in tasks['takes'] if t['id'] == args.take and t['shot_id'] == s['id'])
                 if args.take else latest(tasks, s['id']))
            if args.command == 'recover':
                if t['status'] not in ('submitting', 'submission_unknown') or not args.remote_id or not args.note:
                    raise ValueError('恢复需提交不明记录、已核实 --remote-id 和 --note')
                t.update(remote_id=args.remote_id, status='submitted', recovery_note=args.note)
                save(root/'tasks.json', tasks)
            elif args.command == 'poll':
                if t['status'] not in ('submitted', 'running', 'remote_succeeded'):
                    raise ValueError('任务不在可查询状态')
                config = t['provider']
                if database is not None:
                    from video_flow.payment import require_target
                    require_target(config)
                url = config['poll_url'].replace('{task_id}', urllib.parse.quote(t['remote_id'], safe=''))
                response = request(url, config)
                status = field(response, config['status_path'])
                if status in config['success_values']:
                    if config.get('kind') == 'grok' and response.get('video', {}).get('respect_moderation') is False:
                        t['status'] = 'failed'
                    else:
                        t.update(status='remote_succeeded', url=urlcheck(field(response, config['video_url_path'])))
                elif status in config['failure_values']:
                    t['status'] = 'failed'
                else:
                    t['status'] = 'running'
                save(root / 'tasks.json', tasks)
            elif args.command == 'download':
                if t['status'] != 'remote_succeeded':
                    raise ValueError('先查询至远端生成成功')
                dest = root / 'videos' / (t['id'] + '.mp4')
                tmp = dest.with_suffix('.part')
                try:
                    with urllib.request.urlopen(urlcheck(t['url']), timeout=60) as r, tmp.open('wb') as f:
                        shutil.copyfileobj(r, f)
                    meta = probe(tmp)
                    os.replace(tmp, dest)
                finally:
                    tmp.unlink(missing_ok=True)
                t.update(status='downloaded', file=str(dest.relative_to(root)), media=meta, sha256=file_hash(dest))
                save(root / 'tasks.json', tasks)
            elif args.command == 'approve':
                if not args.note or t['status'] not in ('downloaded', 'approved'):
                    raise ValueError('需已下载视频和实际视听检查 --note')
                if t['fingerprint'] != current or file_hash(local(root, t['file'])) != t['sha256']:
                    raise ValueError('输入或媒体已改变，不能批准旧素材')
                if p.get('audio_mode') == 'native' and s.get('dialogue') and not probe(local(root,t['file']))['audio']:
                    raise ValueError('原生对白视频缺少音轨，不能批准')
                from workflow import require_take_review
                require_take_review(root, p, s, t)
                t.update(status='approved', review=args.note)
                s['selected_take'] = t['id']
                save(root / 'tasks.json', tasks)
                save(root / 'shots.json', data)
        print(s['id'], t['id'], t['status'])


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        # Do not echo remote response bodies or signed result URLs.
        if isinstance(e, (ValueError, KeyError, StopIteration, FileNotFoundError)):
            raise SystemExit(str(e) or '未找到镜头或任务')
        raise SystemExit('操作失败（' + type(e).__name__ + '）；保留原任务，检查配置或稍后恢复')
