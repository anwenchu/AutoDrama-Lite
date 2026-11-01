"""Classify only clear client rejections; uncertain server/network outcomes stay blocked."""
from urllib.error import HTTPError


def failure(error):
    code = error.code if isinstance(error, HTTPError) else None
    # Do not treat 408 or 5xx as proof that no work was accepted.
    rejected = code in (400, 401, 403, 404, 405, 413, 415, 422, 429)
    return {'status': 'submission_rejected' if rejected else 'submission_unknown',
            'http_status': code, 'retryable_after_correction': rejected,
            'reason': '接口明确拒绝，请修正鉴权/参数或等待限流' if rejected else '提交结果不明，先核查远端任务'}
