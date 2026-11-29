import json
import sys


def inspect(request):
    options = request['options']
    if options.get('local_reference') and options.get('vasp_quantity','auto') != 'occupation':
        from pymatgen.core import Structure
        from local_reference import inherit
        for sample in request['samples']:
            if not sample['complete'] or not (options.get('vasp_quantity') == 'pdos' or (sample['stage'] == 'dos' and 'doscar' in sample['roles'])):
                continue
            structure = Structure.from_str(sample['text'], fmt='poscar')
            try:
                inherit(options, structure)
            except ValueError as exc:
                return dict(status='NOT_APPLICABLE', reason=str(exc) + '。请核对参考和来源，或移除导入的参考。')
    return dict(status='BASIC', reason='已完成初步核对，完整矩阵与投影数据将在运行时解析。')


if __name__ == '__main__':
    print(json.dumps(inspect(json.load(sys.stdin)), ensure_ascii=False))
