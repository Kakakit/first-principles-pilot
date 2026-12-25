"""Platform adapter for the same CLI protocol over SSH or PBS/Slurm.

Only explicitly requested analyses are staged. Durable job.id and a local
dispatch state make recovery read-only: an uncertain submission is never retried.
"""
import copy
import io
import json
import re
import shlex
import subprocess
import sys
import tarfile
import uuid
from pathlib import Path
from . import execution as ex, remote_paths, servers, artifacts
from . import extension_protocol as protocol
from .storage import ROOT

SAFE_PULL = Path(__file__).resolve().parents[1]/'resources/preflight/safe_pull_from_cluster.py'


def runtimes():
    path=ROOT/'extensions-v2/runtimes.json'
    return json.loads(path.read_text()) if path.exists() else {}


def _runtime_lock():
    from filelock import FileLock
    directory=ROOT/'extensions-v2'
    directory.mkdir(parents=True,exist_ok=True)
    return FileLock(str(directory/'runtimes.lock'),timeout=8)


def use_site_runtime(alias):
    from .remote_transport import _interpreter
    with _runtime_lock():
        current=runtimes()
        if alias not in current:
            config=servers.validate(servers.select_profile(alias))
            current[alias]={'alias':alias,'python':_interpreter(alias),'config':config,
                            'node':'','cores':None,'reason':'使用已登记服务器的现有 Python'}
            protocol.atomic_json(ROOT/'extensions-v2/runtimes.json',current)
        return current[alias]


def save_runtime(value):
    if not isinstance(value,dict) or set(value)!={'alias','python','config','node','cores','reason'}: raise ValueError('远端运行时字段无效')
    value={**value,'config':servers.validate(value['config'])}
    if value['alias']!=value['config']['alias']: raise ValueError('主机与配置不一致')
    if not isinstance(value['python'],str) or not value['python'].startswith('/') or any(c in value['python'] for c in '\n\r\0'): raise ValueError('请输入已有 Python 的单行绝对路径')
    if value['node'] and not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',value['node']): raise ValueError('计算节点名称无效')
    if value['cores'] is not None and (type(value['cores']) is not int or value['cores']<1): raise ValueError('核数须为正整数或默认')
    with _runtime_lock():
        result=runtimes()
        result[value['alias']]=value
        protocol.atomic_json(ROOT/'extensions-v2/runtimes.json',result)
    return value


def cli_command(runtime,entrypoint,action,seconds):
    return ' '.join(shlex.quote(str(s)) for s in [runtime['python'],'extension-runner.py','cli',seconds,runtime['python'],'package/'+entrypoint,action])


def doctor(receipt,runtime,refresh=False):
    from . import remote_cache
    from .site_registration import connection_identity
    identity={'package':receipt['revision'],'runtime':runtime,'connection':connection_identity(runtime['alias'])}
    with remote_cache.singleflight('extension-doctor',identity):
        cached=remote_cache.read('extension-doctor',identity)
        if cached and not refresh:return cached
        result=_doctor(receipt,runtime)
        if result.get('ready'):remote_cache.write('extension-doctor',identity,result)
        return result


def _doctor(receipt,runtime):
    """Run only doctor in an isolated small-package directory; never dispatch."""
    directory=remote_paths.validate_root(runtime['config'].get('remote_workspace_root')).rstrip('/')+'/extension-checks/'+uuid.uuid4().hex
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w:gz') as archive:
        archive.add(receipt['root'],arcname='package',filter=lambda info:None if '__pycache__' in info.name else info)
        archive.add(Path(__file__).with_name('extension_process.py'),arcname='extension-runner.py')
    doctor_timeout = protocol.DOCTOR_TIMEOUT_SECONDS
    from . import file_lifecycle, site_registration
    key=directory.rsplit('/',1)[1]
    asset=file_lifecycle.temporary(runtime['alias'],directory,key,site_registration.connection_identity(runtime['alias']),runtime['python'])
    cleanup="trap 'status=$?; cd /; if test \"$status\" -eq 124; then : > \"$dest/.fpilot-doctor-unconfirmed\"; else rm -rf -- \"$dest\"; fi' EXIT\n"
    lock="import fcntl,os,sys; f=open('.fpilot-doctor.lock','a'); fcntl.flock(f,fcntl.LOCK_EX); os.set_inheritable(f.fileno(),True); os.execl('/bin/sh','sh','-c',sys.argv[1])"
    inner=('set -e\nprintf %s '+shlex.quote(key)+' > .fpilot-doctor-owner\ntar -xzf - -C .\n'
           +'export PYTHONDONTWRITEBYTECODE=1\nexport OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1\n'
           +cli_command(runtime,receipt['manifest']['entrypoint'],'doctor',doctor_timeout)+'\n')
    command=('set -e\ndest='+remote_paths.shell_path(directory)+'\nmkdir -p -- "$(dirname -- "$dest")"\nmkdir -- "$dest"\n'+cleanup
             +'cd "$dest"\n'+shlex.quote(runtime['python'])+' -c '+shlex.quote(lock)+' '+shlex.quote(inner)+'\n')
    try:
        response=ex.ssh(runtime['alias'],command,stream.getvalue(),timeout=doctor_timeout+45)
        incomplete=response.get('exit_code') in (None,124) and response.get('transport_state')!='NOT_SENT'
        file_lifecycle.finish_temporary(asset,incomplete,response.get('stderr'))
        if response.get('exit_code')!=0:raise ValueError(response.get('stderr') or '服务器环境检查失败')
        result=json.loads(response['stdout'])
        if result.get('schema')!='fpilot.extension-doctor.v2' or type(result.get('ready')) is not bool:raise ValueError('doctor 回执格式无效')
        return protocol.doctor_result(result,runtime['python'])
    except Exception as exc:
        if 'response' not in locals():file_lifecycle.finish_temporary(asset,True,str(exc))
        return {'schema':'fpilot.extension-doctor.v2','ready':False,'python':runtime['python'],'missing':[],'reason':str(exc)[-1500:]}


def resource_preview(runtime):
    config=runtime['config']
    report=servers.capacity_probe(config,purpose='analysis')
    if report['availability']['exit_code'] or report['diagnostics']['exit_code']: raise ValueError('主机离线或容量/队列诊断失败')
    if runtime['node'] in servers.excluded_nodes(config): raise ValueError('节点已由此服务器配置排除')
    try:
        selection=servers.selector.select_resources(report['preflight'],config['alias'],runtime['node'],user_override=runtime['cores'],user_override_evidence=runtime['reason'])
    except ValueError as exc:
        nodes=[n for h in report['preflight']['hosts'] for n in h.get('nodes',[]) if n.get('NODE')==runtime['node']]
        if len(nodes)==1 and (int(nodes[0].get('CPUS_FREE',0))<=0 or runtime['cores'] and int(nodes[0].get('CPUS_FREE',0))<runtime['cores']):
            return {'ready':False,'waiting':True,'reason':'所选节点繁忙，等待资源；尚未提交','probe':report['id']}
        raise ValueError(str(exc))
    queue=next((q for q in report['queues'] if q['name']==config['queue']),None)
    if not queue: raise ValueError('未发现所选队列/分区')
    scheduler=servers.normalize_scheduler(config['scheduler'])
    if scheduler=='pbs' and (queue.get('enabled')!='True' or queue.get('started')!='True'): raise ValueError('PBS 队列未启用')
    if scheduler=='slurm' and queue.get('available')!='up': raise ValueError('Slurm 分区不可用')
    maximum=queue.get('resources_max.walltime')
    if maximum and servers.seconds(config['walltime'])>servers.seconds(maximum): raise ValueError('运行时间超过队列上限')
    return {'ready':True,'waiting':False,'selection':selection,'probe':report['id']}


def progress_marker(label):
    return 'printf %s ' + shlex.quote(label) + ' > .progress.tmp && mv -- .progress.tmp .progress'


def linked_input(item):
    return item['size_bytes'] > artifacts.MAX_PULL_BYTES or item['name'].lower().endswith(('.amn', '.mmn'))


# A hard link shares the calculation's inode. Probe the mounts used by the
# runner, but only require that sandbox at launch if a link actually succeeded.
_PROBE_READONLY = """can_link=no
if command -v bwrap >/dev/null && mkdir -p .scratch &&
   bwrap --ro-bind / / --dev-bind /dev /dev --proc /proc \
         --bind "$PWD/outputs" "$PWD/outputs" --bind "$PWD/.scratch" "$PWD/.scratch" \
         -- true 2>/dev/null; then can_link=yes; fi"""

# Choose the cp syntax once. Never retry a partial copy on quota or I/O errors.
_COPY_INPUT = """if cp --help 2>&1 | grep -q -- '--reflink'; then
    copy_input() { cp --reflink=auto -- "$1" "$2"; }
else
    copy_input() { cp -- "$1" "$2"; }
fi"""


def script(runtime, directory, entrypoint, mode, cores=None, timeout=300):
    config=runtime['config'];scheduler=servers.normalize_scheduler(config['scheduler'])
    header=['#!/bin/bash']
    if mode=='scheduler':
        if not runtime['node']: raise ValueError('调度运行需明确计算节点')
        cores=cores or runtime['cores']
        if not cores: raise ValueError('调度运行需经过实时资源预览')
        if scheduler=='pbs':
            header += ['#PBS -N fp_analysis','#PBS -q '+config['queue'],'#PBS -l nodes='+runtime['node']+':ppn='+str(cores),'#PBS -l walltime='+config['walltime']]
        else:
            header += ['#SBATCH --job-name=fp_analysis','#SBATCH --partition='+config['queue'],'#SBATCH --nodelist='+runtime['node'],'#SBATCH --cpus-per-task='+str(cores),'#SBATCH --time='+config['walltime']]
    def command(action, seconds):
        return cli_command(runtime,entrypoint,action,seconds)
    # Keep command failures observable: errexit would skip the durable exit receipt.
    header += ['set -u','cd '+remote_paths.shell_path(directory)+' || exit "$?"','export PYTHONDONTWRITEBYTECODE=1',
               'export OMP_NUM_THREADS='+str(cores or runtime.get('cores') or 1),
               'export OPENBLAS_NUM_THREADS=$OMP_NUM_THREADS MKL_NUM_THREADS=$OMP_NUM_THREADS NUMEXPR_NUM_THREADS=$OMP_NUM_THREADS',
               progress_marker('环境自检'),
               command('doctor',protocol.DOCTOR_TIMEOUT_SECONDS)+' > doctor.json 2> doctor.err',
               'code=$?', 'if test "$code" -eq 0; then',
               shlex.quote(runtime['python'])+" -c 'import json,sys; sys.exit(0 if json.load(open(\"doctor.json\")).get(\"ready\") is True else 4)'",'code=$?','fi', 'if test "$code" -eq 0; then',
               progress_marker('检查输入适用性'),
               command('check',min(timeout,60))+' --request request.json > check.json 2> check.err','code=$?','fi',
               'if test "$code" -eq 0; then',
               shlex.quote(runtime['python'])+" -c 'import json; import sys; sys.exit(0 if json.load(open(\"check.json\")).get(\"status\")==\"APPLICABLE\" else 3)'",'code=$?','fi',
               'if test "$code" -eq 0; then',
               progress_marker('执行扩展分析'),
               command('run',timeout)+' --request request.json > stdout.log 2> stderr.log','code=$?','fi',
               'if test "$code" -eq 0; then '+progress_marker('扩展已结束，等待收集结果')+'; fi',
               "printf '{\"exit_code\":%s}\\n' \"$code\" > exit.json.tmp",'mv exit.json.tmp exit.json','exit "$code"']
    return '\n'.join(header)+'\n'


def analysis_directory(record):
    """Use the destination frozen at preview/start, never a runtime HOME default."""
    root=record.get('remote_analysis_root')
    if not root:
        raise ValueError('此分析未冻结项目分析目录，请重新预览并新建分析；原记录保留')
    if not re.fullmatch(r'[a-f0-9]{32}',record['id']):raise ValueError('analysis ID 无效')
    return remote_paths.join_workspace(root,record['id'])


def stage(record,directory,request):
    runtime=record['runtime'];remote_dir=analysis_directory(record)
    request=copy.deepcopy(request)
    request['output_dir']='__WORKDIR__/outputs';request['result_file']='__WORKDIR__/outputs/result.json'
    copies=[];existing={};probe_link=False
    numbers={s['id']:i for i,s in enumerate(request['sources'],1)}
    for role,items in request['inputs'].items():
        for item in items:
            number=numbers[item['source_id']]
            target=protocol.input_path(number,item['name'])
            if item.get('remote_path'):
                raw=remote_paths.validate_root(item['remote_path'])
                identity=(target,raw,item['size_bytes'],item['mtime_epoch'])
                if identity in existing:
                    target=existing[identity]
                else:
                    existing[identity]=target
                    source=remote_paths.shell_path(raw)
                    expected=str(item['size_bytes'])+':'+str(item['mtime_epoch'])
                    quoted=shlex.quote(target)
                    link = linked_input(item) and not item.get('external')
                    label = f"来源 {number} · {role} · {item['name']}"
                    if not copies:
                        copies.append(_COPY_INPUT)
                    if link and not probe_link:
                        copies.append(_PROBE_READONLY)
                        probe_link=True
                    copies.append('mkdir -p -- '+shlex.quote(str(Path(target).parent)))
                    failure = shlex.quote(label+' · 无法创建独立副本，请检查分析目录的可用空间、配额和读写权限。')
                    prepare = (progress_marker('准备服务器独立副本 · '+label)+'; '
                               'copy_input '+source+' '+quoted+' || { echo '+failure+' >&2; exit 1; }; '
                               'chmod 400 '+quoted)
                    if link:
                        prepare = ('if test "$can_link" = yes && ln -- '+source+' '+quoted+' 2>/dev/null; '
                                   'then touch .readonly-inputs; else '+prepare+'; fi')
                    changed=shlex.quote(label+' · 来源大小或修改时间已变化，请刷新来源文件清单并重新预检。')
                    copies += [progress_marker(label), 'test -f '+source+' && test ! -L '+source+' || { echo "原始文件已移走或不是普通文件" >&2; exit 1; }',
                               'before=$(stat -c \'%s:%Y\' -- '+source+'); test "$before" = '+shlex.quote(expected)+' || { echo '+changed+' >&2; exit 1; }',
                               'if test -e '+quoted+' || test -L '+quoted+'; then echo "输入目标已存在，停止准备" >&2; exit 1; fi',
                               prepare,
                               'test "$(stat -c \'%s:%Y\' -- '+source+')" = "$before" || { echo '+changed+' >&2; exit 1; }',
                               'test "$(stat -c %s -- '+quoted+')" = '+str(item['size_bytes'])]
            item['path']='__WORKDIR__/'+target
    protocol.atomic_json(directory/'request.remote.json',request)
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w:gz') as archive:
        archive.add(directory/'package',arcname='package',filter=lambda info: None if '__pycache__' in info.name else info)
        archive.add(directory/'request.remote.json',arcname='request.json')
        archive.add(directory/'launch.sh',arcname='launch.sh')
        archive.add(Path(__file__).with_name('extension_process.py'),arcname='extension-runner.py')
        if (directory/'inputs').exists(): archive.add(directory/'inputs',arcname='inputs')
    python=shlex.quote(runtime['python'])
    # Rewrite only host paths. Literal placeholders in user parameters are data.
    rewrite="""import json, os
with open('request.json') as f:
    request=json.load(f)
def absolute(path):
    return os.path.join(os.getcwd(),path[len('__WORKDIR__/'):])
for key in ('output_dir','result_file'):
    request[key]=absolute(request[key])
for items in request['inputs'].values():
    for item in items:
        item['path']=absolute(item['path'])
with open('request.json','w') as f:
    json.dump(request,f)
"""
    command='set -e\ndest='+remote_paths.shell_path(remote_dir)+'\nmkdir -p -- "$(dirname -- "$dest")"\nmkdir -- "$dest"\ncd "$dest"\nprintf %s '+shlex.quote(record['id'])+' > .fpilot-analysis-owner\ntrap \'s=$?; if test "$s" -ne 0 && test -f .progress; then cat .progress >&2; fi\' EXIT\n'+progress_marker('上传扩展与运行配置')+'\ntar -xzf - -C "$dest"\nmkdir -p inputs outputs\n'+python+' -c '+shlex.quote(rewrite)+'\n'+'\n'.join(copies)+'\n'+progress_marker('输入已就绪，等待启动')+'\npwd -P\n'
    # Allow the same server-side copy window as calculation input staging.
    copy_bytes=sum(identity[2] for identity in existing)
    receipt=ex.ssh(runtime['alias'],command,stream.getvalue(),timeout=900 if copy_bytes>artifacts.MAX_PULL_BYTES else 180)
    if receipt.get('exit_code')!=0: raise ValueError('独立分析目录准备失败：'+receipt.get('stderr','')[-1000:])
    absolute=receipt['stdout'].strip().splitlines()[-1]
    if not absolute.startswith('/') or not absolute.endswith('/'+record['id']): raise ValueError('分析目录回执无效')
    return absolute


def submit(record):
    runtime=record['runtime'];directory=record['remote_dir'];scheduler=servers.normalize_scheduler(runtime['config']['scheduler'])
    command='set -e\ncd '+remote_paths.shell_path(directory)+'\nif test -s job.id; then cat job.id; else '+('qsub launch.sh' if scheduler=='pbs' else 'sbatch --parsable launch.sh')+' > job.id; cat job.id; fi\n'
    result=ex.ssh(runtime['alias'],command,timeout=90)
    job=result.get('stdout','').strip().split(';')[0]
    pattern=r'\d+(?:\.[A-Za-z0-9_.-]+)?' if scheduler=='pbs' else r'\d+'
    if result.get('exit_code')!=0 or not re.fullmatch(pattern,job): raise ValueError('未收到精确 job ID，状态未知；只允许核对回执，不重复提交')
    return job


def direct(record):
    command='set -e\ncd '+remote_paths.shell_path(record['remote_dir'])+'\n'+shlex.quote(record['runtime']['python'])+' extension-runner.py start . --timeout '+str(record['manifest']['execution']['timeout_seconds'])
    response=ex.ssh(record['runtime']['alias'],command,timeout=30,mutating=True)
    if response.get('exit_code')!=0:raise ValueError('未收到启动回执；保留原目录，只核对，不重新执行')
    receipt=json.loads(response['stdout'])
    if receipt.get('reserved') is not True:raise ValueError('启动回执无效；只核对原目录')
    return {**response,'launch':receipt}


def inspect(record):
    directory=record['remote_dir'];runtime=record['runtime']
    python=shlex.quote(runtime['python'])
    code=Path(__file__).with_name('extension_process.py').read_text()
    result=ex.ssh(runtime['alias'],'set -e\ncd '+remote_paths.shell_path(directory)+'\n'+python+' -c '+shlex.quote(code)+' inspect .',timeout=30)
    if result.get('exit_code')!=0: raise ValueError('无法读取原分析回执：'+result.get('stderr','')[-800:]+'；保留原目录，不重新执行')
    return json.loads(result['stdout'])


def pull(record,name,destination):
    if not name or Path(name).is_absolute() or '..' in Path(name).parts: raise ValueError('产物路径越界')
    destination.parent.mkdir(parents=True,exist_ok=True)
    remote=record['remote_dir']+'/'+name
    from .safe_files import pull_many
    pull_many(record['runtime']['alias'],[{'remote_path':remote,'destination':str(destination)}],timeout=120)
    return destination


def source_identity(source,name):
    path=source['remote_root'].rstrip('/')+'/'+name
    command='set -e\ntest -f '+remote_paths.shell_path(path)+' || { echo FPILOT_SOURCE_MISSING; exit 3; }\ntest ! -L '+remote_paths.shell_path(path)+'\nstat -c \'FPILOT_SOURCE=%s:%Y\' -- '+remote_paths.shell_path(path)+'\ncd '+remote_paths.shell_path(source['remote_root'])+'\nprintf \'FPILOT_PATH=%s/%s\\n\' "$(pwd -P)" '+shlex.quote(name)
    result=ex.ssh(source['alias'],command,timeout=30)
    label=(source.get('name') or source['id'])+' / '+name
    if 'FPILOT_SOURCE_MISSING' in result.get('stdout',''):raise ValueError(label+'：来源文件缺失')
    if result.get('exit_code')!=0:raise ValueError(label+'：SSH 来源校验失败：'+result.get('stderr','')[-400:])
    facts=re.findall(r'^FPILOT_SOURCE=(\d+:\d+)\s*$',result.get('stdout',''),re.M)
    paths=re.findall(r'^FPILOT_PATH=(/[^\r\n]+)$',result.get('stdout',''),re.M)
    if len(facts)!=1 or len(paths)!=1:raise ValueError(label+'：来源校验回执格式异常')
    return facts[0],paths[0]


def source_pull(source,name,destination):
    fact=next(f for f in source['files'] if f['name']==name)
    from datetime import datetime
    expected=str(fact['size_bytes'])+':'+str(int(datetime.fromisoformat(fact['modified_at']).timestamp()))
    actual,path=source_identity(source,name)
    label=(source.get('name') or source['id'])+' / '+name
    if actual!=expected:raise ValueError(label+'：来源大小或修改时间变化（大小 bytes:mtime epoch，预期 '+expected+'，实际 '+actual+'），请刷新来源文件清单后重新准备')
    destination.parent.mkdir(parents=True,exist_ok=True)
    if fact['size_bytes']<=artifacts.MAX_PULL_BYTES:
        from .safe_files import pull_many
        pull_many(source['alias'],[{'remote_path':path,'destination':str(destination)}],timeout=120)
    else:
        from .file_transfers import prepare_source
        prepare_source(source,name,destination)
    after,after_path=source_identity(source,name)
    if after!=expected or after_path!=path:raise ValueError(label+'：传输过程中来源变化（预期 '+expected+'，实际 '+after+'），请重新准备')
    if destination.stat().st_size!=fact['size_bytes']:raise ValueError(label+'：来源文件回传大小变化，请重新准备')
    return destination


def output_info(record,names):
    # One bounded stat operation for the complete output list; no large hashing.
    code="""import json,pathlib,sys
root=pathlib.Path('outputs').resolve(); out={}
for name in json.loads(sys.argv[1]):
 p=root/name
 if not name or pathlib.Path(name).is_absolute() or '..' in pathlib.Path(name).parts or p.is_symlink() or not p.is_file() or root not in p.resolve().parents: raise ValueError('invalid output path')
 stamp=p.stat();out[name]={'size_bytes':stamp.st_size,'mtime_ns':stamp.st_mtime_ns}
print(json.dumps(out))"""
    command='set -e\ncd '+remote_paths.shell_path(record['remote_dir'])+'\n'+shlex.quote(record['runtime']['python'])+' -c '+shlex.quote(code)+' '+shlex.quote(json.dumps(names))
    result=ex.ssh(record['runtime']['alias'],command,timeout=30)
    if result.get('exit_code')!=0:raise ValueError('分析产物清单无效或无法读取')
    return json.loads(result['stdout'])


def queued(record):
    job=record.get('job_id')
    if not job:return False
    if not re.fullmatch(r'\d+(?:\.[A-Za-z0-9_.-]+)?',job):raise ValueError('job ID 无效')
    scheduler=servers.normalize_scheduler(record['runtime']['config']['scheduler'])
    command=('qstat -f '+shlex.quote(job)) if scheduler=='pbs' else ('squeue -h -j '+shlex.quote(job)+' -o %T')
    response=ex.ssh(record['runtime']['alias'],command,timeout=30)
    if scheduler=='pbs':
        # Only explicit live queue states count; historical finished records don't.
        return response.get('exit_code')==0 and bool(re.search(r'job_state\s*=\s*[QRHETW]',response.get('stdout','')))
    return response.get('exit_code')==0 and bool(response.get('stdout','').strip())
