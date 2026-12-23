"""Compare UTF-8 source and a marked transcript without normalizing punctuation."""
import argparse
from itertools import zip_longest
from pathlib import Path
import re


def check(source, draft):
    original = ''.join(source.splitlines())
    if not original.strip() or re.search(r'[\ue000-\uf8ff\ufffd]', original):
        raise ValueError('原文为空或含私用区字符、替换符，需核对原件')
    chunks = []
    for line, row in enumerate(draft.splitlines(), 1):
        if not row:
            continue
        match = re.fullmatch(r'(B[0-9]{3,}) \[([^\[\]]+)\] (.+)', row)
        if not match or match[1] != f'B{len(chunks)+1:03d}' or not match[2].strip():
            raise ValueError(f'第{line}行编号或标记错误')
        chunks.append(match[3])
    for index, (a, b) in enumerate(zip_longest(original, ''.join(chunks)), 1):
        if a != b:
            raise ValueError(f'去换行后第{index}字不同，原文{a!r}，剧本{b!r}')
    return len(chunks)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('draft', type=Path)
    args = parser.parse_args()
    try:
        count = check(args.source.read_text(encoding='utf-8-sig'),
                      args.draft.read_text(encoding='utf-8-sig'))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f'{count} 个节拍正文逐字一致，仍需人工核对来源、标签和语境')
