"""Keep the transport summary small and WF evidence separate from matrix cells."""
import argparse
import csv
import json
from pathlib import Path

MAX_BYTES = 10 * 1024**2
ROW_EVIDENCE = {'identity_components_i', 'identity_components_j'}


def result_bytes(result):
    for table in result['tables']:
        keys = [column['key'] for column in table['columns']]
        table['rows'] = [{key: row[key] for key in keys if key in row} for row in table['rows']]
    payload = json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    if len(payload) > MAX_BYTES:
        raise ValueError('页面结果超过 10 MiB；完整产物已保留')
    return payload


def recover(source, target):
    """Derive bounded files from a completed legacy run in a separate directory."""
    result = json.loads((source / 'result.json').read_text(encoding='utf-8'))
    if result.get('schema') != 'fpilot.extension-result.v2' or result.get('status') != 'COMPLETED':
        raise ValueError('原 TB2J 结果没有完成回执')
    target.mkdir(parents=True, exist_ok=False)
    with (source / 'orbitals.csv').open(newline='', encoding='utf-8') as original:
        reader = csv.DictReader(original)
        columns = [name for name in reader.fieldnames if name not in ROW_EVIDENCE]
        with (target / 'orbitals.csv').open('w', newline='', encoding='utf-8') as compact:
            writer = csv.DictWriter(compact, fieldnames=columns, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(reader)
    if (target / 'orbitals.csv').stat().st_size > MAX_BYTES:
        raise ValueError('精简轨道 CSV 仍超过回传上限')
    result['artifacts'].append({'path': target.relative_to(source).as_posix() + '/orbitals.csv',
                                'label': '轨道矩阵 CSV（可下载）', 'media_type': 'text/csv'})
    (target / 'result.json').write_bytes(result_bytes(result))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    recover(args.source, args.target)
