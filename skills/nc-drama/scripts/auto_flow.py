"""Explicit, versioned opt-in for the local auto-production workflow."""
import argparse
from common import load, lock, save


def enabled(project):
    policy = project.get('auto_flow', {})
    return policy.get('version') == 1 and policy.get('authorized') is True


def configure(root, project, evidence):
    if not evidence or not evidence.strip():
        raise ValueError('自动模式需要项目用户明确授权的可定位依据')
    project['auto_flow'] = {'version': 1, 'authorized': True,
                            'same_issue_limit': 2, 'evidence': evidence.strip()}
    save(root / 'project.json', project)
    return project['auto_flow']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project')
    parser.add_argument('--evidence', required=True)
    args = parser.parse_args()
    root, project, _ = load(args.project)
    with lock(root):
        configure(root, project, args.evidence)
    print('已启用本项目自动工作流；仍需完成真实审查，重拍须逐镜明确授权')

if __name__ == '__main__':
    try: main()
    except (ValueError, OSError) as exc: raise SystemExit(str(exc))
