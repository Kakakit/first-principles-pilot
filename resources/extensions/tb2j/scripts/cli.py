#!/usr/bin/env python3
"""Independent v2 CLI: selected Python → official TB2J CLI → native output reader."""
import argparse
import contextlib
import importlib.util
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from runtime_v1 import InputNotApplicable,check_result,failure

def doctor():
    result={'schema':'fpilot.extension-doctor.v2','ready':False,'missing':[],'python':sys.executable,'version':None,'reason':''}
    try:
        with contextlib.redirect_stdout(sys.stderr):
            for name in ('numpy','ase','TB2J','TB2J.io_exchange.io_exchange'):
                try:importlib.import_module(name)
                except Exception as exc:result['missing'].append(name);result['reason']=str(exc)
            if result['missing']:return result
            module=importlib.import_module('TB2J.versioninfo');result['version']=str(module.__version__)
            reader=importlib.import_module('TB2J.io_exchange.io_exchange').SpinIO
            if not callable(getattr(reader,'load_pickle',None)):raise ValueError('TB2J 缺少 SpinIO.load_pickle 读取接口')
        if importlib.util.find_spec('TB2J.scripts.wann2J') is None:raise ImportError('缺少 TB2J.scripts.wann2J')
        result.update(ready=True,reason='已检查 TB2J 命令入口与结果读取接口')
    except Exception as exc:result['reason']=str(exc)
    return result


def request_read(path):
    request=json.loads(path.read_text())
    if request.get('schema')!='fpilot.extension-request.v2':raise ValueError('请求协议无效')
    output=Path(request['output_dir']).resolve();target=Path(request['result_file']).resolve()
    if target.parent!=output:raise ValueError('result_file 须在 output_dir 中')
    for items in request['inputs'].values():
        for item in items:
            parent=Path(item['path']).resolve().parent
            if output==parent or parent in output.parents:raise InputNotApplicable('输出目录不得覆盖或位于原输入目录内')
    output.mkdir(parents=True,exist_ok=True)
    return request,output,target


def run(request,output,target):
    from inputs_v2 import inspect,normalize
    from command_args import argv
    from results_v2 import dump,parse
    checked=inspect(request)
    environment={'python':sys.executable,'version':str(importlib.import_module('TB2J.versioninfo').__version__)}
    dump(output/'environment.json',environment)
    model,prefixes=normalize(checked,output);raw=output/'TB2J_results';raw.mkdir()
    args=argv(checked,request['options'],model,prefixes,raw)
    receipt={'python':sys.executable,'TB2J_version':environment['version'],'argv':args,'command_display':shlex.join(args),'options':request['options'],'energy_reference':checked['energy_reference'],'sources':request['sources']}
    dump(output/'command.json',receipt)
    with (output/'tb2j.stdout.log').open('w') as stdout,(output/'tb2j.stderr.log').open('w') as stderr:
        response=subprocess.run(args,cwd=str(output),stdout=stdout,stderr=stderr,env={**os.environ,'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1'})
    receipt['exit_code']=response.returncode;dump(output/'command.json',receipt)
    if response.returncode:
        with (output/'tb2j.stderr.log').open('rb') as log:
            log.seek(max(0,log.seek(0,2)-1200))
            detail=log.read().decode(errors='replace').strip()
        raise ValueError(f'TB2J 退出码 {response.returncode} · {detail or "查看 tb2j.stdout.log"}')
    with contextlib.redirect_stdout(sys.stderr):result=parse(raw,checked,request['options'],output)
    result.update(schema='fpilot.extension-result.v2',status='COMPLETED',scientific_validation='NOT_PERFORMED',sources=request['sources'])
    # Raw products are retained, including large artifacts that remain remote.
    for file in sorted(output.rglob('*')):
        if not file.is_file() or file.is_symlink() or file==target:continue
        relative=str(file.relative_to(output))
        if any(a['path']==relative for a in result['artifacts']):continue
        result['artifacts'].append({'path':relative,'label':relative,'media_type':'application/json' if file.suffix=='.json' else 'text/plain' if file.suffix in ('.log','.out','.txt','.win','.wout','.xyz','.dat') else 'application/octet-stream'})
    from compact_output import result_bytes
    target.write_bytes(result_bytes(result))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['doctor','check','run']);parser.add_argument('--request',type=Path);args=parser.parse_args()
    if args.action=='doctor':print(json.dumps(doctor(),ensure_ascii=False));return 0
    try:
        if not args.request:raise ValueError('--request 必填')
        if args.action=='check':
            from inputs_v2 import inspect
            request,_,_=request_read(args.request)
            inspect(request)
            return check_result('输入就绪，按所选参数执行 wann2J')
        request,output,target=request_read(args.request)
        run(request,output,target);print(json.dumps({'schema':'fpilot.extension-run.v2','result_file':str(target)}));return 0
    except Exception as exc:
        if args.action=='check' and isinstance(exc,InputNotApplicable):return check_result(str(exc),False)
        return failure(args.action,exc)

if __name__=='__main__':sys.exit(main())
