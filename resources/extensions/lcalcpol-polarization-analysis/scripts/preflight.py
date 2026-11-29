import json
import sys
from calc_lcalcpol import ION_PATTERN, ELC_PATTERN


def inspect(request):
    verified = 0
    for sample in request['samples']:
        text = sample['text']
        ion = ION_PATTERN.search(text)
        if ion and ELC_PATTERN.search(text, ion.end()):
            verified += 1
        elif sample['complete']:
            missing = 'p[ion]' if not ion else '配对的 p[elc]'
            return dict(status='NOT_APPLICABLE', reason='OUTCAR 缺少' + missing + '。请选择含 LCALCPOL 极化输出的计算结果。')
    if verified == request['source_count']:
        return dict(status='APPLICABLE', reason='所选 OUTCAR 均含配对的离子和电子偶极矩记录。')
    return dict(status='BASIC', reason='抽查范围内未能确认全部极化记录，运行时将读取完整 OUTCAR。')


if __name__ == '__main__':
    print(json.dumps(inspect(json.load(sys.stdin)), ensure_ascii=False))
