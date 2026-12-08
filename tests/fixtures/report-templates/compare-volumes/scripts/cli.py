"""Compare the frozen geometry reports from two calculation attempts."""
import base64
import json
import math
from fractions import Fraction

from protocol_cli import main


def report(options, role):
    try:
        header, encoded = options[role].split(',', 1)
        if not header.endswith(';base64'):
            raise ValueError()
        data = json.loads(base64.b64decode(encoded, validate=True))
        if data['schema'] != 'fpilot.structure-statistics.v1' or data['volume_unit'] != 'Å³':
            raise ValueError()
        volume, count, elements = data['volume_angstrom3'], data['atom_count'], data['elements']
        if (not isinstance(data['attempt_id'], str) or not data['attempt_id'] or
                type(volume) not in (float, int) or not math.isfinite(volume) or volume <= 0 or
                type(count) is not int or count <= 0 or not isinstance(elements, dict) or
                any(type(n) is not int or n <= 0 for n in elements.values()) or sum(elements.values()) != count):
            raise ValueError()
        return data['attempt_id'], volume/count, {e: Fraction(n, count) for e,n in elements.items()}
    except (TypeError, KeyError, ValueError, AttributeError, OverflowError) as exc:
        title = '参照结构' if role == 'reference' else '比较结构'
        raise ValueError(title+'需要来自计算运行的有效结构统计报告，请核对版本、体积单位和元素计数') from exc


def compare(request):
    first, second = [report(request['options'], role) for role in ('reference', 'comparison')]
    if first[0] != request['sources'][0].get('attempt_id'):
        raise ValueError('参照结构与当前计算运行不一致')
    if first[0] == second[0]:
        raise ValueError('请选择两次不同的计算运行')
    if first[2] != second[2]:
        raise ValueError('两份报告的元素比例不同')
    return second[1] - first[1]


def check(request):
    compare(request)
    return '计算来源、报告版本、体积单位和组成已核对'


def analyze(request):
    delta = compare(request)
    return {'summary': '比较结构减去参照结构的每原子体积',
            'tables': [{'title': '每原子体积差', 'columns': [
                {'key': 'delta', 'label': '体积差', 'unit': 'Å³/atom'}], 'rows': [{'delta': delta}]}]}


if __name__ == '__main__':
    raise SystemExit(main(check, analyze))
