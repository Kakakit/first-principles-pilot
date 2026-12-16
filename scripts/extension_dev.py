"""Create or exercise an independent v2 package using only local fixtures."""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from jsonschema import Draft7Validator, ValidationError, SchemaError

TEMPLATE = Path(__file__).resolve().parents[1] / 'tests/fixtures/report-templates/structure-statistics'
MANIFEST = 'extension.manifest.json'


def read(path):
    value = json.loads(path.read_text(encoding='utf-8'))
    json.dumps(value, allow_nan=False)
    return value


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inside(root, name):
    path = root / name
    require(not Path(name).is_absolute() and '..' not in Path(name).parts and path.is_file()
            and not path.is_symlink() and root in path.resolve().parents, f'文件缺失或路径越界 {name}')
    return path


def validate(kind, data):
    Draft7Validator(read(TEMPLATE/'protocol'/f'{kind}.schema.json')).validate(data)


def create(target):
    require(re.fullmatch('[a-z][a-z0-9-]{1,79}', target.name), '目录名须为小写扩展 ID')
    require(TEMPLATE not in target.resolve().parents,'目标目录不能位于模板内')
    require(not target.exists(), '目标目录已存在，不覆盖')
    shutil.copytree(TEMPLATE, target, ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    spec = read(target/MANIFEST)
    spec.update(id=target.name, name=target.name, version='0.1.0')
    (target/MANIFEST).write_text(json.dumps(spec, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(f'已创建 {target}，修改 {MANIFEST} 和 scripts/cli.py 即可开始。')


def build_request(package, work, spec, case):
    schema = spec['options_schema']
    Draft7Validator.check_schema(schema)
    fields = schema.get('properties', {})
    options = {k:v['default'] for k,v in fields.items() if 'default' in v}
    options.update(case.get('options', {}))
    Draft7Validator(schema).validate(options)
    for group in spec['ui_schema'].get('ui:groups', []):
        for key in group['fields']:
            require(key in fields, f'参数分组引用了不存在的字段 {key}')
    for key, field in fields.items():
        ui = spec['ui_schema'].get(key, {}).get('ui:options', {})
        require(ui.get('reuse','copy') in ('copy','reset') and isinstance(ui.get('unit',''),str), f'{key} 单位或复制设置无效')
        control = ui.get('control')
        if control is None:
            continue
        count = {'interval':2,'mesh':3,'vector':3}.get(control)
        item = field.get('items', {})
        require(count and field.get('type')=='array' and field.get('minItems')==field.get('maxItems')==count
                and item.get('type') in ('integer','number') and Draft7Validator(field).is_valid(field.get('default'))
                and ('labels' not in ui or (isinstance(ui['labels'],list) and len(ui['labels'])==count
                    and all(isinstance(v,str) and v.strip() for v in ui['labels']))), f'{key} 控件定义不完整')
        if control=='mesh':
            require(item['type']=='integer' and item.get('minimum',0)>=1, f'{key} 需要正整数网格')
        if control=='interval':
            for low,high in (field['default'],options[key]):
                require(low<=high,f'{key} 下限大于上限')
    sources, inputs = [], {}
    require(spec['sources']['min']<=len(case['sources'])<=spec['sources']['max'], '样本来源数量不符')
    roles = {r['role']:r for r in spec['inputs']}
    require(len(roles)==len(spec['inputs']), '文件角色重复')
    mode = None
    for number, raw in enumerate(case['sources'],1):
        source = dict(raw)
        files = source.pop('files')
        source.setdefault('id',f'sample-{number}')
        require(source['kind'] in spec['contexts'] and (not spec['stages'] or source['stage'] in spec['stages']), '样本来源类型或阶段不符')
        active = roles
        if spec.get('analysis_modes'):
            chosen = next((m for m in spec['analysis_modes'] if source['stage'] in m['stages']),None)
            require(chosen and (not mode or chosen==mode),'分析模式不匹配')
            mode = chosen
            active = {key:roles[key] for key in mode['input_roles']}
        sources.append(source)
        require(files.keys()<=active.keys(), '样本引用了未知文件角色')
        for key,rule in active.items():
            if key not in files and not rule.get('required',True):
                continue
            require(key in files,f'来源 {number} 缺少 {key}')
            path = inside(package,files[key])
            size = path.stat().st_size
            require(path.name in rule['names'] and 0<size<=rule['max_bytes'],f'{key} 文件名或大小不匹配')
            dest = work/'inputs'/f'source_{number:02d}'/path.name
            dest.parent.mkdir(parents=True,exist_ok=True)
            if dest.exists():
                require(dest.read_bytes()==path.read_bytes(),f'来源 {number} 同名文件内容冲突')
            else:
                shutil.copyfile(path,dest)
            inputs.setdefault(key,[]).append(dict(path=str(dest),name=path.name,source_id=source['id'],size_bytes=size))
    require(len({s['id'] for s in sources})==len(sources),'来源 ID 重复')
    output = work/'outputs'
    output.mkdir()
    return dict(schema='fpilot.extension-request.v2',analysis_id='fixture',inputs=inputs,sources=sources,
                options=options,output_dir=str(output),result_file=str(output/'result.json'))


def check(package, case_name):
    package = package.resolve()
    spec = read(inside(package, MANIFEST))
    validate('manifest',spec)
    case = read(inside(package,case_name))
    for name in spec['fixtures']:
        inside(package,name)
    files = [p for p in package.rglob('*') if '__pycache__' not in p.parts and p.suffix!='.pyc']
    require(not any(p.is_symlink() for p in files), '包内不能含符号链接')
    actual = [p for p in files if p.is_file()]
    require(len(actual)<=1000 and sum(p.stat().st_size for p in actual)<=20*1024**2, '扩展包超过工作台上限')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        root = shutil.copytree(package,work/'package',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        cli = inside(root,spec['entrypoint'])
        request = build_request(root,work,spec,case)
        validate('request',request)
        path = work/'request.json'
        path.write_text(json.dumps(request),encoding='utf-8')
        def invoke(action):
            args = [sys.executable,'-B',str(cli),action]
            if action!='doctor':
                args.extend(['--request',str(path)])
            proc = subprocess.run(args,cwd=work,capture_output=True,text=True,timeout=60)
            require(proc.returncode==0,f'{action} 失败 {proc.stderr[-500:]}')
            receipt = json.loads(proc.stdout)
            require(receipt.get('schema')==f'fpilot.extension-{action}.v2',f'{action} 回执格式错误')
            return receipt
        doctor = invoke('doctor')
        require(doctor.get('ready') is True, f'环境不可用 {doctor}')
        checked = invoke('check')
        require(checked.get('status')=='APPLICABLE',checked.get('reason','不适用'))
        receipt = invoke('run')
        require(receipt.get('result_file')==request['result_file'],'结果路径不匹配')
        out = work/'outputs'
        result = read(inside(out,'result.json'))
        validate('result',result)
        require(result['status']=='COMPLETED' and result['sources']==request['sources'],'结果状态或来源不符')
        names = [item['path'] for item in result['artifacts']]
        for name in names:
            inside(out,name)
        expect = case.get('expect',{})
        require(set(expect.get('artifacts',[]))<=set(names),'缺少预期产物')
        for key,value in expect.get('first_row',{}).items():
            require(result['tables'][0]['rows'][0][key]==value,f'首行 {key} 与预期不符')
        source_files = {s['id']: raw['files'] for s,raw in zip(request['sources'],case['sources'])}
        for role,items in request['inputs'].items():
            for item in items:
                original = inside(package,source_files[item['source_id']][role])
                require(Path(item['path']).read_bytes()==original.read_bytes(),f'{role} 输入已被修改')
        print(f"{spec['id']} · doctor / check / run 通过 · {result['summary']} · {len(names)} 个产物")


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='action',required=True)
    commands.add_parser('new').add_argument('folder',type=Path)
    verify=commands.add_parser('check')
    verify.add_argument('folder',type=Path)
    verify.add_argument('--case',default='tests/case.json')
    args=parser.parse_args()
    try:
        if args.action=='new':
            create(args.folder)
        else:
            check(args.folder,args.case)
    except (ValueError, OSError, KeyError, TypeError, IndexError, ValidationError, SchemaError, subprocess.TimeoutExpired) as exc:
        parser.exit(1,f'检查未通过 · {exc}\n')
