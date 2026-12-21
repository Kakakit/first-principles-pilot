"""Machine-local SSH aliases and runtime paths, without inherited run evidence."""
import glob,hashlib,json,re,shlex,sqlite3,subprocess
from contextlib import contextmanager, closing
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from .storage import ROOT
from .execution_control import write_json

ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
_RESOLVED = {}
_HOST_HELD=ContextVar('site_operation_locks',default=frozenset())


def ssh_config_files():
    """Discover concrete Host names in ordinary Include files; OpenSSH resolves semantics."""
    base=Path.home()/'.ssh';pending=[base/'config'];seen=set();result=[]
    while pending and len(seen)<128:
        path=pending.pop().resolve()
        if path in seen or not path.is_file():continue
        seen.add(path);result.append(path)
        for line in path.read_text(encoding='utf-8',errors='replace').splitlines():
            try:parts=shlex.split(line,comments=True)
            except ValueError:continue
            if parts and parts[0].lower()=='include':
                for pattern in parts[1:]:
                    value=Path(pattern).expanduser()
                    if not value.is_absolute():value=base/value
                    pending.extend(Path(p) for p in glob.glob(str(value)))
    return result


def connection_identity(alias):
    files=ssh_config_files()
    revision=tuple((str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in files)
    key=(str(Path.home()),alias)
    if key not in _RESOLVED or _RESOLVED[key][0]!=revision:
        _RESOLVED[key]=(revision,check_ssh(alias)['resolved'])
    return _RESOLVED[key][1]


def registry():
    path=ROOT/'site-registry.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'schema':'fpilot.site-registry.v1','hosts':{}}


def records():
    return registry().get('hosts',{})


def removed_records():
    return registry().get('removed_hosts',{})


@contextmanager
def registry_operation():
    from .platform_runtime import exclusive_lock
    ROOT.mkdir(parents=True,exist_ok=True)
    with exclusive_lock(ROOT/'site-registry.lock') as acquired:
        if not acquired:raise ValueError('正在更新服务器登记，请稍后重试')
        yield


@contextmanager
def host_operation(alias):
    from .platform_runtime import exclusive_lock
    if not isinstance(alias,str) or not ALIAS.fullmatch(alias):raise ValueError('SSH 别名无效')
    identity=(str(ROOT),alias);owned=_HOST_HELD.get()
    if identity in owned:
        yield;return
    base=ROOT/'site-operation-locks';base.mkdir(parents=True,exist_ok=True)
    with exclusive_lock(base/(alias+'.lock')) as acquired:
        if not acquired:
            from .attempt_operations import AttemptBusy
            raise AttemptBusy('服务器正在派发或更新登记，请稍后重试')
        token=_HOST_HELD.set(owned|{identity})
        try:yield
        finally:_HOST_HELD.reset(token)


def removal_preview(alias):
    from . import servers
    host=servers.load_registry()['hosts'].get(alias)
    if host is None:raise ValueError('服务器未登记或已移除')
    attempts=[];path=ROOT/'execution.sqlite3'
    if path.exists():
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='attempts'").fetchone():
                for row in db.execute('SELECT body FROM attempts'):
                    record=json.loads(row[0])
                    if (record.get('config') or {}).get('alias')==alias:
                        attempts.append({'id':record['id'],'state':record['state'],'job_id':record.get('job_id')})
    revision=hashlib.sha256(json.dumps(host,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'alias':alias,'revision':revision,'attempts':attempts,
            'blocked':any(a['state']=='DISPATCHING' for a in attempts),
            'note':'仅移除本机登记；远端作业、目录、SSH 配置、历史和脚本保留。恢复前不能在该服务器派发新任务。'}


def remove(alias, revision):
    with host_operation(alias),registry_operation():
        preview=removal_preview(alias)
        if preview['blocked']:raise ValueError('存在正在派发的任务，请等待提交回执完成后再移除')
        if preview['revision']!=revision:raise ValueError('服务器登记已变化，请重新预览')
        value=registry();local=value.setdefault('hosts',{}).pop(alias,None)
        from . import servers
        snapshot=servers.load_registry()['hosts'][alias]
        value.setdefault('removed_hosts',{})[alias]={'host':local,'host_snapshot':snapshot,'removed_at':datetime.now(timezone.utc).isoformat()}
        write_json(ROOT/'site-registry.json',value)
    return status()


def restore(alias):
    with host_operation(alias),registry_operation():
        value=registry();removed=value.setdefault('removed_hosts',{}).pop(alias,None)
        if removed is None:raise ValueError('没有可恢复的服务器登记')
        if removed.get('host') is not None:value.setdefault('hosts',{})[alias]=removed['host']
        write_json(ROOT/'site-registry.json',value)
    return status()


def status():
    from . import servers
    return {**servers.read_config(),'removed_hosts':removed_records()}


def resource_policy(value):
    if value not in ('scheduler_queue','wait_idle'):raise ValueError('资源提交方式无效')
    return value


def register(value):
    with host_operation(value.get('alias')),registry_operation():
        return _register(value)


def _register(value):
    from .execution_modes import validate_mode, direct_limit
    alias=value.get('alias','')
    if not isinstance(alias,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',alias):raise ValueError('请输入 SSH config 中的明确别名，只允许英文、数字、点、横线与下划线')
    if alias not in ssh_aliases():
        resolved=check_ssh(alias)['resolved']
        if resolved.get('hostname')==alias:raise ValueError('SSH 配置中没有该明确别名，请先配置本机 SSH')
    scheduler=str(value.get('scheduler','')).lower()
    if scheduler not in ('pbs','slurm','custom'):raise ValueError('请选择 PBS、Slurm 或其它／自定义')
    queue=value.get('queue','')
    script_mode=scheduler=='custom' or value.get('runtime_source','registered')=='script'
    if scheduler != 'custom' and (queue or not script_mode) and not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',queue):raise ValueError('请填写队列或分区名称')
    for key in ('python','mpi_executable','vasp_executable','environment_script','ncl_executable'):
        item=value.get(key,'')
        if not isinstance(item,str) or any(c in item for c in '\r\n\x00'):raise ValueError('路径包含无效字符：'+key)
        if item and not item.startswith('/'):raise ValueError('服务器路径应为 Linux 绝对路径：'+key)
    if not script_mode and (not value.get('python') or not value.get('vasp_executable')):raise ValueError('请填写服务器已有 Python 和 VASP 程序路径')
    if not script_mode and scheduler=='pbs' and (not value.get('mpi_executable') or not value.get('environment_script')):raise ValueError('PBS 需填写 MPI 与环境脚本路径')
    module=value.get('module','')
    if not script_mode and scheduler=='slurm' and not re.fullmatch(r'[A-Za-z0-9_.+-]+/[A-Za-z0-9_.+-]+',module):raise ValueError('Slurm 需填写 module/version')
    from .remote_paths import new_directory
    remote_root=new_directory(value.get('remote_workspace_root'))
    runtimes=[]
    for variant,key in (('vasp_std','vasp_executable'),('vasp_ncl','ncl_executable')):
        if value.get(key):runtimes.append({'variant':variant,'status':'USER_CONFIGURED','executable':value[key],'mpi':value.get('mpi_executable',''),
            'environment_script':value.get('environment_script',''),'module':module,'launcher':'mpirun','environment':{}})
    if not value.get('remote_workspace_root'): raise ValueError('请填写服务器默认工作区绝对路径')
    host={'status':'USER_CONFIGURED','scheduler':scheduler,'queue':queue,'partition':queue,'runtimes':runtimes,
        'python':{'known_interpreter':value.get('python','')},'remote_workspace_root':remote_root,
        'registration_evidence':'USER_CONFIGURATION_ONLY','program_validation':'NOT_PERFORMED'}
    if scheduler!='custom':host['resource_policy']=resource_policy(value.get('resource_policy','scheduler_queue'))
    if script_mode:host['runtime_source']='script'
    if scheduler == 'custom':
        host.update(command_mode=validate_mode({**value, 'scheduler': scheduler}),
                    direct_limit=direct_limit(value.get('direct_limit', 1)))
    host['pyw90']={'python':value.get('pyw90_python',''),'package':value.get('pyw90_package','')}
    from . import servers
    current=servers.load_registry(include_removed=True)['hosts'].get(alias)
    path=ROOT/'site-registry.json';previous=path.read_bytes() if path.exists() else None
    registry_value=registry();registry_value.setdefault('hosts',{})[alias]=host
    registry_value.setdefault('removed_hosts',{}).pop(alias,None)
    write_json(path,registry_value)
    try:
        config=servers.select_profile(alias);config['remote_workspace_root']=remote_root
        servers.save_config(config)
    except Exception:
        if previous is None:path.unlink(missing_ok=True)
        else:write_json(path,json.loads(previous))
        raise
    return {'alias':alias,'config':config,'registered_profiles':servers.registered_profiles(),'evidence':'USER_CONFIGURATION_ONLY'}


def ssh_aliases():
    aliases=[]
    for config in ssh_config_files():
        for line in config.read_text(encoding='utf-8',errors='replace').splitlines():
            try:parts=shlex.split(line,comments=True)
            except ValueError:continue
            if parts and parts[0].lower()=='host':aliases += [v for v in parts[1:] if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',v)]
    return sorted(set(aliases))


def ssh_failure(error):
    """Only show actionable diagnoses. OpenSSH may octal-escape localized output."""
    text=(error or '').lower()
    if 'remote host identification has changed' in text or 'offending ' in text or 'host key has changed' in text:
        return '服务器主机指纹已变化。请先让管理员核对新指纹，确认前不要继续连接或删除原记录。'
    if 'host key verification failed' in text or 'no host key is known' in text:
        return '主机指纹尚未通过验证。请打开登录助手，在终端与管理员提供的指纹核对后再确认。'
    if 'bad permissions' in text or 'bad owner' in text or 'unprotected private key' in text:
        return '本机 SSH 文件权限不符合要求，请检查配置和私钥是否仅允许当前用户写入。'
    if 'could not resolve' in text or 'name or service not known' in text:
        return '找不到服务器地址。请核对主机名或 IP，并确认已连接校园网或 VPN。'
    if 'connection refused' in text:
        return '服务器拒绝连接。请核对 SSH 端口，并确认服务器已开放登录。'
    if any(word in text for word in ('timed out','timeout','no route','network is unreachable')):
        return '无法连通服务器。请检查校园网或 VPN、端口以及是否需要跳板机。'
    if 'permission denied' in text or 'authentication failed' in text or 'no such identity' in text:
        return '软件进程无法免交互登录。请核对用户名，使用免密助手登记公钥，或将带口令的私钥载入 ssh-agent。需要动态码时可使用临时会话。'
    if '隔离验收' in text or '禁用远端' in text:
        return '当前工作区已禁用远端连接。'
    return 'SSH 连接未通过。请核对地址、端口和跳板机设置，再在系统终端检查登录提示。'


def check_ssh(alias):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}',str(alias)):raise ValueError('SSH 别名无效')
    argv=['ssh','-G',alias]
    path=Path.home()/'.ssh/config'
    if path.is_file():argv[1:1]=['-F',str(path)]
    try:result=subprocess.run(argv,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=10)
    except (OSError,subprocess.TimeoutExpired) as exc:raise ValueError('无法读取 OpenSSH 配置，请启用 Windows OpenSSH Client 并确认 ssh 在 PATH 中') from exc
    if result.returncode:raise ValueError('无法解析本机 SSH 配置。请检查 ~/.ssh/config 的语法、文件权限和 OpenSSH 版本。')
    fields={}
    for line in result.stdout.splitlines():
        parts=line.split(None,1)
        if len(parts)==2 and parts[0] in ('hostname','user','port','proxyjump','proxycommand','identityfile','controlpath','controlmaster','controlpersist'):
            fields[parts[0]]=parts[1] if parts[0] not in fields else fields[parts[0]]+';'+parts[1]
    return {'alias':alias,'resolved':fields,'evidence':'LOCAL_CONFIG_ONLY','note':'本机配置已解析，未连接服务器。首次使用可选择「配置免密登录」，已有密钥可直接验证。'}


@contextmanager
def fresh_options():
    # OpenSSH propagates -F to its implicit ProxyJump children. Set the first
    # values globally so every hop authenticates afresh, even on gateways that
    # allow forwarding but do not allow opening a shell.
    import os
    import tempfile
    with tempfile.TemporaryDirectory(prefix='fpilot-ssh-check-') as directory:
        config=Path(directory)/'config'
        lines=['BatchMode yes','ControlMaster no','ControlPath none','StrictHostKeyChecking yes']
        system=Path(os.environ.get('PROGRAMDATA','C:/ProgramData'))/'ssh/ssh_config' if os.name=='nt' else Path('/etc/ssh/ssh_config')
        for path in (Path.home()/'.ssh/config',system):
            if path.is_file():
                name=path.as_posix().replace('\\','\\\\').replace('"','\\"')
                lines.extend(['Host *','Include "'+name+'"'])
        config.write_text('\n'.join(lines)+'\n',encoding='utf-8')
        yield ['-F',str(config),'-S','none']


def test_connection(alias, python='', remote_workspace_root=None, *, fresh=False):
    from .platform_runtime import ssh_options
    resolved=check_ssh(alias)
    if python and (not isinstance(python,str) or not python.startswith('/') or any(c in python for c in '\r\n\x00')):
        raise ValueError('服务器 Python 应为单行 Linux 绝对路径')
    candidates=[python] if python else ['python3','python']
    code='import sys,json,base64,concurrent.futures,subprocess,signal; print("FPILOT_PYTHON="+json.dumps({"path":sys.executable,"version":list(sys.version_info[:3]),"supported":sys.version_info >= (3,8)}))'
    command="printf 'FPILOT_SSH_OK\\nFPILOT_CONNECTION_OK\\n'\n"
    for name in ('qsub','qstat','sbatch','squeue','sacct','sinfo'):
        command+='printf '+shlex.quote('FPILOT_TOOL_'+name+'=%s\n')+' "$(command -v '+name+' || true)"\n'
    for candidate in candidates:
        command+=shlex.quote(candidate)+' -c '+shlex.quote(code)+' 2>/dev/null || true\n'
    if remote_workspace_root:
        from .remote_paths import workspace_probe_command
        command+='(\n'+workspace_probe_command(remote_workspace_root)+"\n) && printf 'FPILOT_ROOT_READY=1\\n' || printf 'FPILOT_ROOT_READY=0\\n'\n"
    from . import remote_transport
    from contextlib import nullcontext
    context=fresh_options() if fresh else nullcontext(ssh_options(alias,resolved['resolved']))
    with context as options:
        receipt=remote_transport.legacy(['ssh','-T','-o','BatchMode=yes','-o','ConnectTimeout=8',*options,alias,command],timeout=25,retry='manual')
    from types import SimpleNamespace
    result=SimpleNamespace(returncode=receipt['exit_code'] if receipt['exit_code'] is not None else 255,
                           stdout=receipt['stdout'],stderr=receipt['stderr'])
    if result.returncode or not re.search(r'^FPILOT_SSH_OK$',result.stdout,re.M):
        raise ValueError(ssh_failure(result.stderr))
    interpreters=[]
    for line in result.stdout.splitlines():
        if line.startswith('FPILOT_PYTHON='):
            try:interpreters.append(json.loads(line.split('=',1)[1]))
            except ValueError:continue
    interpreter=next((p for p in interpreters if p.get('supported') and str(p.get('path','')).startswith('/')),None)
    tools=dict(re.findall(r'^FPILOT_TOOL_(\w+)=(.*)$',result.stdout,re.M))
    schedulers=[]
    if tools.get('qsub') and tools.get('qstat'):schedulers.append('pbs')
    if tools.get('sbatch') and tools.get('sinfo'):schedulers.append('slurm')
    workspace=None
    if remote_workspace_root:
        from .remote_paths import parse_workspace_probe
        if re.search(r'^FPILOT_ROOT_READY=1$',result.stdout,re.M):
            workspace={'ready':True,**parse_workspace_probe({'exit_code':0,'stdout':result.stdout},remote_workspace_root)}
        else:workspace={'ready':False,'note':'工作区路径或最近存在父目录不可用/不可写，请检查目录与权限；尚未创建目录。'}
    return {**resolved,'evidence':'SSH_CONNECTION_ONLY','connected':True,'python':interpreter,
            'tools':tools,'schedulers':schedulers,'workspace':workspace,'remote_mutation':False,
            'note':'软件可免交互连接；'+('已发现控制通道 Python，未执行计算程序。' if interpreter else '未发现可用的 Python 3.8+；请展开高级设置填写服务器已有解释器。')}


def update_paths(alias, value):
    from . import servers, remote_paths
    from .execution_modes import command_mode, validate_mode, direct_limit
    with host_operation(alias), registry_operation():
        host=dict(servers.load_registry()['hosts'][alias])
        if 'resource_policy' in value:
            if command_mode(host):raise ValueError('仅调度器服务器支持排队偏好')
            host['resource_policy']=resource_policy(value['resource_policy'])
        if command_mode(host):
            if 'command_mode' in value:
                host['command_mode'] = validate_mode({**host, 'command_mode': value['command_mode']})
            if 'direct_limit' in value:
                host['direct_limit'] = direct_limit(value['direct_limit'])
        if 'remote_workspace_root' in value:
            if not value['remote_workspace_root']: raise ValueError('请填写服务器默认工作区绝对路径')
            host['remote_workspace_root']=remote_paths.new_directory(value['remote_workspace_root'],host.get('remote_workspace_root'))
        if 'pyw90_python' in value or 'pyw90_package' in value:
            runtime=dict(host.get('pyw90') or {})
            for field,key in (('pyw90_python','python'),('pyw90_package','package')):
                if field in value:
                    path=value[field]
                    if path and (not isinstance(path,str) or not path.startswith('/') or any(c in path for c in '\x00\r\n')):
                        raise ValueError('PyW90 路径需为 Linux 绝对路径')
                    runtime[key]=path
            host['pyw90']=runtime
        data=registry();data.setdefault('hosts',{})[alias]=host
        write_json(ROOT/'site-registry.json',data)
        config_path=ROOT/'server-config.json'
        if config_path.exists():
            config=json.loads(config_path.read_text(encoding='utf-8'))
            if config.get('alias')==alias:
                if 'resource_policy' in value:config['resource_policy']=host['resource_policy']
                config['remote_workspace_root']=host.get('remote_workspace_root',config.get('remote_workspace_root'))
                write_json(config_path,config)
    return status()
