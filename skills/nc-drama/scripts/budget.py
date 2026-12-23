"""Local conservative reservation ledger. Network operations run under the project lock."""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from common import read, save, load, lock

DEFAULT_PRICING = {
    'verified_at': '2026-11-02', 'source': 'https://docs.x.ai/developers/pricing',
    'video': {'grok-imagine-video-1.5-lite': {'480p': '.02', '720p': '.03', '1080p': '.14'},
              'grok-imagine-video-1.5': {'480p': '.08', '720p': '.14', '1080p': '.25'}},
    'video_image_input': '.01',
    'image': {'grok-imagine-image-2.0': {'low': '.04', 'medium': '.06'}},
    'image_input': '.01'
}


def money(value):
    if isinstance(value, bool):
        raise ValueError('金额不得为布尔值')
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise ValueError('金额格式无效')
    if not result.is_finite() or result < 0:
        raise ValueError('金额必须是非负有限数')
    return result


def ledger(root):
    return read(root/'charges.json') if (root/'charges.json').exists() else {'entries': []}


def used(root, retakes_only=False):
    return sum((money(e.get('settled_usd', e['reserved_usd'])) for e in ledger(root)['entries']
                if not retakes_only or e.get('auto_retake') is True), Decimal(0))


def quote(config, kind, body, auto=False):
    if config.get('kind') != 'grok':
        amount = money(config['cost_upper_bound_usd'])
        if amount <= 0:
            raise ValueError('付费接口需正数单次费用上界')
        return amount
    pricing = config.get('pricing', DEFAULT_PRICING)
    age = (datetime.now(timezone.utc).date() - date.fromisoformat(pricing['verified_at'])).days
    # Verification may be dated in the user's local timezone, one calendar day ahead of UTC.
    if not -1 <= age <= 30:
        if auto and kind == 'video':
            try:
                from video_flow.pricing import quote as official_quote
                result = official_quote(body['model'], body['resolution'], body['duration'], int(bool(body.get('image'))))
                return money(result['amount'])
            except (ImportError, ValueError, KeyError, TypeError) as exc:
                raise ValueError('价格待核实：无法刷新官方报价') from exc
        raise ValueError('价格快照超过30天或日期异常，请核对官方价格后更新 provider.pricing')
    try:
        if kind == 'video':
            rate = money(pricing['video'][body['model']][body['resolution']])
            amount = rate * money(body['duration'])
            amount += money(pricing['video_image_input']) if body.get('image') else 0
        else:
            # Pin 1K explicitly; quality/size changes require a matching reviewed price table.
            if body.get('resolution') != '1k' or body.get('n', 1) != 1:
                raise ValueError('当前报价仅支持单张1K图片')
            rate = money(pricing['image'][body['model']][body['quality']])
            refs = len(body.get('images', [])) + int(bool(body.get('image')))
            amount = rate + money(pricing['image_input']) * refs
    except KeyError:
        raise ValueError('当前模型/规格无已核对价格，禁止提交')
    if amount <= 0:
        raise ValueError('费用上界必须为正数')
    return amount


def reserve(root, project, request_id, kind, amount, retake=False, *, managed_job_id=None, request_sha256=None):
    from auto_flow import enabled
    if enabled(project):
        amount = money(amount)
        state = ledger(root)
        if any(e['id'] == request_id for e in state['entries']):
            raise ValueError('请求已预留费用，不能重复预留/提交')
        if amount <= 0:
            raise ValueError('费用上界必须为正数')
        # First attempts are recorded for transparency but do not consume the user's retake budget.
        if retake:
            consumed = sum((money(e.get('settled_usd', e['reserved_usd'])) for e in state['entries']
                            if e.get('auto_retake') is True), Decimal(0))
            limit = money(project['auto_flow']['retake_budget_usd'])
            if consumed + amount > limit:
                raise ValueError(f'视频重做预算不足：已占用 ${consumed}，本次 ${amount}，上限 ${limit}')
        entry = {'id':request_id, 'kind':kind, 'reserved_usd':str(amount),
                 'state':'reserved', 'auto_retake':bool(retake)}
        if managed_job_id:
            if not request_sha256 or any(e.get('managed_job_id') == managed_job_id for e in state['entries']):
                raise ValueError('工作台请求缺少摘要或已预留，不能重复提交')
            entry.update(managed_job_id=managed_job_id, request_sha256=request_sha256)
        state['entries'].append(entry)
        save(root/'charges.json', state)
        return
    policy = project.get('budget', {})
    if policy.get('authorized') is not True:
        raise ValueError('尚未配置结构化付费授权 project.budget.authorized=true')
    limit = money(policy.get('limit_usd', 0))
    amount = money(amount)
    state = ledger(root)
    if any(e['id'] == request_id for e in state['entries']):
        raise ValueError('请求已预留费用，不能重复预留/提交')
    if amount <= 0 or used(root) + amount > limit:
        raise ValueError(f'预算不足：已占用 ${used(root)}，本次 ${amount}，上限 ${limit}')
    state['entries'].append({'id':request_id, 'kind':kind, 'reserved_usd':str(amount), 'state':'reserved'})
    save(root/'charges.json', state)


def settle_explicit_rejection(root, request_id, http_status):
    """An explicit synchronous client rejection proves no video task was accepted."""
    if http_status not in (400, 401, 403, 404, 405, 413, 415, 422, 429):
        raise ValueError('不能将未知结果视为拒收')
    state = ledger(root)
    entry = next((e for e in state['entries'] if e['id'] == request_id), None)
    if not entry:
        raise ValueError('费用记录不存在')
    entry.update(settled_usd='0', state='rejected', evidence='供应商明确同步拒收 HTTP ' + str(http_status))
    save(root/'charges.json', state)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('command', choices=['status', 'configure', 'settle'])
    a.add_argument('project')
    a.add_argument('--limit')
    a.add_argument('--authorize', action='store_true', help='仅在用户明确授权付费时使用')
    a.add_argument('--request')
    a.add_argument('--actual')
    a.add_argument('--evidence', help='供应商账单/未受理证据；不得猜测免费')
    args = a.parse_args()
    root, p, _ = load(args.project)
    with lock(root):
        if args.command == 'configure':
            if args.limit is None:
                raise ValueError('configure 需要 --limit')
            limit = money(args.limit)
            if limit < used(root):
                raise ValueError('新上限低于已占用金额')
            p['budget'] = {'authorized':args.authorize, 'limit_usd':str(limit)}
            save(root/'project.json', p)
        elif args.command == 'settle':
            if not args.evidence or args.actual is None:
                raise ValueError('结算需实际账单金额和 --evidence')
            state = ledger(root)
            entry = next(e for e in state['entries'] if e['id'] == args.request)
            actual = money(args.actual)
            entry.update(settled_usd=str(actual), state='settled', evidence=args.evidence)
            save(root/'charges.json', state)
        from auto_flow import enabled
        if enabled(p):
            print(f"视频重做预算：${p['auto_flow']['retake_budget_usd']}；已占用/结算：${used(root, retakes_only=True)}")
        else:
            print(f"预算：{p.get('budget', {})}；已占用/结算：${used(root)}")


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, StopIteration, OSError) as e:
        raise SystemExit(str(e) or '请求记录不存在')
