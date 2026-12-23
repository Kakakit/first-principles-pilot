"""One frozen-input PBS/Slurm attempt with at-most-once dispatch and evidence refresh."""
import hashlib
import base64
import io
import json
import re
import shlex
import sqlite3
import subprocess
import tarfile
import tempfile
import uuid
import os
import sys
import zipfile
import copy
from functools import lru_cache
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from . import batch_scheduler
from .storage import ROOT
from . import servers
from . import remote_paths
from . import job_templates
from . import recycle
from .execution_evidence import read_record, electronic as electronic_evidence


def now():return datetime.now(timezone.utc).isoformat()


def scheduler_name(record):
    return servers.normalize_scheduler(record.get('config',{}).get('scheduler'))


def script_name(scheduler):
    return 'run.command.sh' if scheduler=='custom' else 'run.slurm' if scheduler == 'slurm' else 'run.pbs'


def template_resources(profile):
    result = {'name':profile['name'], 'queue':profile.get('queue',profile.get('partition')),
            'node':profile['node'], 'ppn':profile.get('ppn',profile.get('ntasks')),
            'walltime':profile['walltime']}
    if profile.get('resource_mode') == 'gpu':
        result.update(mpi_ranks=profile['mpi_ranks'], gpus=profile['gpus'],
                      gpu_resource_registered='yes' if profile['gpu_resource_registered'] else 'no')
        if profile.get('required_gpus'):result['required_gpus']=profile['required_gpus']
        if profile.get('gpu_type'): result['gpu_type'] = profile['gpu_type']
    return result


def validate_parallel(incar, ranks, gpu=False):
    from .source_contracts import validate_pead
    validate_pead(incar, ranks, gpu)
    parallel = {name: int(match.group(1)) for name in ('KPAR', 'NCORE')
                if (match := re.search(r'^\s*' + name + r'\s*=\s*(\d+)\s*$', incar, re.M))}
    if not parallel:
        return
    if not isinstance(ranks, int) or ranks < 1:
        raise ValueError('无法确认实际 MPI 核数，不能审核 KPAR/NCORE')
    kpar, ncore = parallel.get('KPAR', 1), parallel.get('NCORE', 1)
    if kpar < 1 or ncore < 1:
        raise ValueError('KPAR/NCORE 必须是正整数')
    # VASP's OpenACC GPU port resets NCORE to 1; preserve the input as evidence.
    if gpu: ncore = 1
    if ranks % kpar or ranks // kpar % ncore:
        raise ValueError(f'KPAR={kpar}、NCORE={ncore} 与本次 MPI 核数 {ranks} 不整除')


def review_parallel(manifest,incar,profile,source):
    from . import input_policy,source_contracts
    args=(incar,profile.get('mpi_ranks',profile.get('ppn',profile.get('ntasks'))))
    gpu=profile.get('resource_mode')=='gpu'
    warnings=[]
    if input_policy.advisory(manifest):
        input_policy.advise(warnings,validate_parallel,*args,gpu=gpu)
        input_policy.advise(warnings,source_contracts.validate_wave_parallel,source,*args,gpu=gpu)
    else:
        validate_parallel(*args,gpu=gpu)
        source_contracts.validate_wave_parallel(source,*args,gpu=gpu)
    return warnings


def with_exit_trap(script, scheduler=None):
    if scheduler == 'custom': return script
    marker='trap \'rc=$?; printf "%s\\n" "$rc" > .exit-status\' EXIT'
    for line in ('set -euo pipefail','set -eo pipefail'):
        if line in script:
            return script.replace(line,line+'\n'+marker,1)
    lines=script.splitlines(keepends=True)
    index=1 if lines and lines[0].startswith('#!') else 0
    while index<len(lines) and (not lines[index].strip() or lines[index].lstrip().startswith('#PBS') or lines[index].lstrip().startswith('#SBATCH')):
        index+=1
    lines.insert(index,marker+'\n')
    return ''.join(lines)


def db():
    ROOT.mkdir(parents=True,exist_ok=True)
    connection=sqlite3.connect(ROOT/'execution.sqlite3',timeout=10)
    connection.execute('CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY,state TEXT NOT NULL,body TEXT NOT NULL)')
    connection.execute('CREATE TABLE IF NOT EXISTS execution_events(id INTEGER PRIMARY KEY,attempt_id TEXT NOT NULL,at TEXT NOT NULL,event TEXT NOT NULL,details TEXT NOT NULL)')
    connection.commit();return connection


def save(record, expected_updated_at=False):
    if recycle.purged('attempts',record['id']):return record
    from . import execution_control as control
    with closing(db()) as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT body FROM attempts WHERE id=?',(record['id'],)).fetchone()
        if not row or recycle.purged('attempts',record['id']):
            c.rollback();return record
        existing=read_record(row[0]) if row else {}
        if expected_updated_at is not False and existing.get('updated_at') != expected_updated_at:
            c.rollback();return existing
        if existing.get('state') in ('COMPLETED','FAILED','CANCELLED'):
            allowed=('watcher_pid','watcher_error','notification')
            old_cancel, new_cancel = existing.get('cancellation', {}), record.get('cancellation', {})
            if (old_cancel.get('operation_id') and old_cancel.get('operation_id') == new_cancel.get('operation_id')
                    and old_cancel.get('state') != 'CONFIRMED'):
                allowed += ('cancellation',)
            if record.get('state') == existing.get('state'):
                # Terminal state is immutable, but a scheduler accounting row
                # may settle just after the wrapper evidence.  Permit only
                # evidence/receipt enrichment for the same terminal state.
                allowed += ('status_receipt','evidence','updated_at')
            record={**record,**existing,**{k:record[k] for k in allowed if k in record}}
        if existing.get('state') != record['state']:
            from .task_activity import attempt_changed
            attempt_changed(c, record)
            control.journal(c,record['id'],'STATE_CHANGED',{'from':existing.get('state'),'to':record['state'],'job_id':record.get('job_id')})
        from . import branch_bindings
        branch_bindings.commit(c,record)
        from . import summary_collection
        if summary_collection.eligible(record) and not summary_collection.eligible(existing):
            summary_collection.enqueue(c, record)
        c.execute('UPDATE attempts SET state=?,body=? WHERE id=?',(record['state'],json.dumps(record,ensure_ascii=False),record['id']));c.commit()
    if record['state']=='FAILED':
        from . import problem_records
        problem_records.try_capture('attempts',record['id'],record)
    return record


def get(key):
    with closing(db()) as c:
        row=c.execute('SELECT body FROM attempts WHERE id=?',(key,)).fetchone()
    if not row:raise ValueError('任务记录不存在')
    return read_record(row[0])


def history(project_id=None, limit=100):
    with closing(db()) as c:
        rows = [read_record(row[0]) for row in c.execute('SELECT body FROM attempts ORDER BY rowid DESC')]
    from .calculation_nodes import case_info
    return [{**row, **case_info(row)} for row in rows if (project_id is None or row.get('project_id') == project_id) and
            not recycle.inactive('attempts',row['id'],row)][:limit]


def bundle(key, allow_dependencies=False):
    if not re.fullmatch('[a-f0-9]{64}',key):raise ValueError('冻结输入 ID 无效')
    from .file_cache import identity
    return copy.deepcopy(_bundle_cached(identity(ROOT/'inputs'/(key+'.zip')), key, allow_dependencies))


@lru_cache(maxsize=32)
def _bundle_cached(file_identity, key, allow_dependencies):
    raw=Path(file_identity[0]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=key:raise ValueError('冻结包 hash 校验失败')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        manifest=json.loads(z.read('manifest.json'))
        dependencies=manifest.get('dependencies') or []
        if manifest.get('errors'):
            raise ValueError('该冻结包存在输入错误，不能提交')
        bound = bool(manifest.get('source_contract', {}).get('schema') == 'fpilot.source-contract.v2' and manifest['source_contract']['mode'] != 'planned')
        if dependencies and not allow_dependencies and not bound:
            raise ValueError('该冻结包尚有未满足依赖，不能作为独立任务提交')
        if not dependencies and not manifest.get('ready') and not bound and not (allow_dependencies and manifest.get('restart_required')):
            raise ValueError('该冻结包未就绪，不能提交')
        allowed=('scf','relax') if not dependencies else ('relax','scf','dos','bands','vasp-wannier')
        if manifest.get('stage') not in allowed:
            raise ValueError('该节点尚不支持提交')
        poscar = 'POSCAR' if 'POSCAR' in manifest.get('files', {}) else 'POSCAR.reference'
        native = manifest.get('sampling_mode') == 'spacing'
        if native and (manifest['stage'] not in ('relax','scf') or 'KPOINTS' in z.namelist() or 'KPOINTS' in manifest['files']):
            raise ValueError('冻结输入的 k 点模式与文件不一致')
        names = ('INCAR','POTCAR',poscar) if native else ('INCAR','KPOINTS','POTCAR',poscar)
        try:
            files={name:z.read(name) for name in names}
        except KeyError as exc:
            raise ValueError('冻结输入缺少必须文件') from exc
        for name,data in files.items():
            if hashlib.sha256(data).hexdigest()!=manifest['files'][name]['sha256']:raise ValueError('冻结输入文件校验失败')
        if native:
            from . import incar_text
            incar_text.native_spacing(incar_text.parse(files['INCAR'].decode())[0])
    return manifest,files


def _effective_initialization(incar):
    result = {}
    for key in ('ISTART', 'ICHARG'):
        value = _incar_value(incar, key)
        result[key] = int(value) if value and re.fullmatch(r'[+-]?\d+', value) else value
    return result


def _restart_policy(manifest, files):
    policy = manifest.get('source_plan')
    if manifest.get('source_contract', {}).get('schema') == 'fpilot.source-contract.v2' and policy:
        init = policy['initialization']
        from . import input_policy, incar_text
        if input_policy.advisory(manifest):
            tags = incar_text.parse(files['INCAR'].decode())[0]
            missing = set(incar_text.conditional_files(tags)) - set(policy['required_files'])
            if missing:
                raise ValueError('冻结来源缺少 INCAR 所需文件：' + '、'.join(sorted(missing)))
            init = _effective_initialization(files['INCAR'])
        elif any(_incar_value(files['INCAR'], name) != str(value) for name, value in init.items()):
            raise ValueError('冻结初始化参数与来源文件角色不一致')
        return {'schema': 'fpilot.vasp-restart.v2', 'stage': manifest['stage'], **init,
                'required_files': policy['required_files'], 'uses_wavecar': 'WAVECAR' in policy['required_files'] and init['ISTART'] != 0,
                'note': '读取本次角色合同绑定的具体文件；不代表物理有效性。'}
    dependencies=manifest.get('dependencies') or []
    stage=manifest.get('stage')
    expected={'relax': {'CONTCAR'}, 'scf': {'CONTCAR', 'CHGCAR'} if any(item.get('file') == 'CHGCAR' for item in dependencies) else {'CONTCAR'}, 'dos': {'CONTCAR','CHGCAR'},
              'bands': {'CONTCAR','CHGCAR'}, 'vasp-wannier': {'CONTCAR','CHGCAR'}}.get(stage)
    actual={item.get('file') for item in dependencies}
    if not expected or len({item.get('node_id') for item in dependencies}) != 1:
        raise ValueError('依赖集不符合当前阶段的固定合同')
    if not manifest.get('source_contract') and actual!=expected:raise ValueError('依赖集不符合当前阶段的固定合同')
    if manifest.get('source_contract',{}).get('schema')=='fpilot.source-contract.v1':
        draft=manifest.get('source_draft',{})
        if stage in ('relax','scf') and draft.get('mode')=='upstream':
            expected={'CONTCAR','CHGCAR'} | ({'WAVECAR'} if draft.get('files')=='both' else set())
        elif stage in ('relax','scf') and draft.get('mode')=='new':expected={'CONTCAR'}
        if actual!=expected:raise ValueError('文件来源合同与阶段不一致')
    text=files['INCAR'].decode('utf-8')
    def tag(name):
        matches=re.findall(r'^\s*'+name+r'\s*=\s*([^!#\s]+)',text,re.I|re.M)
        return matches[-1] if matches else None
    expected_icharg='11' if stage in ('dos','bands','vasp-wannier') else '1' if 'CHGCAR' in expected else '2'
    expected_start='1' if 'WAVECAR' in expected else '0'
    if tag('ISTART') != expected_start or tag('ICHARG') != expected_icharg:
        raise ValueError('依赖策略必须显式为 ISTART=0 且 ICHARG='+expected_icharg)
    return {'schema':'fpilot.vasp-restart.v1','stage':stage,'ISTART':int(expected_start),'ICHARG':int(expected_icharg),
            'required_files':sorted(expected),'uses_wavecar':'WAVECAR' in expected,
            'note':'只复用经哈希复核的上游文件；不继承 WAVECAR，不代表科学有效性。'}


def _incar_value(raw, tag):
    from .source_contracts import tag as value
    return value(raw, tag)


def _review_input_audit(audit, dependency=None, restart=None, stage=None):
    """Defer restart files supplied by a verified remote source; report real errors briefly."""
    errors = list(audit.get('errors') or [])
    snapshot = restart or dependency
    if snapshot:
        supplied = set(snapshot.get('files', {}))
        deferred = [item for item in errors if any(
            item == f'{name} required by INCAR restart settings' for name in supplied)]
        if deferred:
            errors = [item for item in errors if item not in deferred]
            audit = {**audit, 'errors': errors, 'deferred_errors': deferred,
                     'dependency_snapshot': dependency, 'restart_snapshot': restart,
                     'note': '续算文件由已核对的远端来源物化；提交前再次复核哈希。',
                     'status': 'FAIL' if errors else 'PASS_WITH_REMOTE_DEPENDENCY'}
    if audit.get('status') not in ('PASS', 'PASSED', 'PASS_WITH_REMOTE_DEPENDENCY'):
        raise ValueError('提交前输入审查未通过：' + '；'.join(errors or ['审查状态异常'])[:1200])
    return audit


def source_file_plan(snapshot, incar):
    """Copy the small structure; hardlink large read-only inputs; isolate writable outputs."""
    if not snapshot:
        return {}
    false_values = {'F', 'FALSE', '.FALSE.'}
    charge_read_only = _incar_value(incar, 'LCHARG') in false_values
    wave_read_only = _incar_value(incar, 'LWAVE') in false_values
    result = {}
    manual_restart = (snapshot.get('schema') == 'fpilot.restart-snapshot.v1' or
                      snapshot.get('schema') == 'fpilot.role-source.v1' and snapshot.get('mode') in ('self','manual') or
                      snapshot.get('schema') == 'fpilot.chain-source.v1' and
                      str(snapshot.get('kind', '')).endswith('-restart'))
    for name, info in snapshot['files'].items():
        structure_role = (snapshot.get('source_contract') or {}).get('roles', {}).get('structure', {})
        if (snapshot.get('schema') == 'fpilot.chain-source.v1' and snapshot.get('actual_poscar')
                and structure_role.get('file') == name and structure_role.get('usage') == 'geometry-reference'):
            continue
        if snapshot.get('schema') == 'fpilot.role-source.v1' and info.get('usage') == 'geometry-reference' and name in ('POSCAR', 'CONTCAR'):
            continue  # verified baseline; the bundle contains the scaled POSCAR
        target = 'POSCAR' if name == 'CONTCAR' else name
        writable = (name == 'CHGCAR' and not charge_read_only or name == 'WAVECAR' and not wave_read_only
                    or manual_restart and name in ('CHGCAR', 'WAVECAR'))
        mode = 'copy' if name in ('CONTCAR', 'POSCAR') else 'reflink-or-copy' if writable or info.get('external') else 'hardlink'
        result[name] = {**info, 'target': target, 'mode': mode}
    return result


def source_file_commands(snapshot, plan):
    source = remote_paths.shell_path(snapshot['source_path'])
    commands = []
    for name, item in sorted(plan.items()):
        origin, target = remote_paths.shell_path(item.get('source_path',snapshot['source_path'])) + '/' + name, shlex.quote(item['target'])
        mode = item['mode']
        if mode not in ('hardlink', 'reflink-or-copy', 'copy'):
            raise ValueError('依赖文件存储策略无效')
        from .source_files import guard
        commands.extend(guard(origin, item))
        commands.extend(['rm -f -- '+target,
            ('ln '+origin+' '+target if mode == 'hardlink' else
             'cp -- '+origin+' '+target if mode == 'copy' else
             'cp --reflink=auto '+origin+' '+target),
        ])
        commands.extend(guard(target, item, copied=True))
        if item.get('mtime'):
            commands.extend(guard(origin, item))
        if mode == 'hardlink':
            commands.append('test "$(stat -c %d:%i '+origin+')" = "$(stat -c %d:%i '+target+')"')
    return '\n'.join(commands) + ('\n' if commands else '')


def _restart_incar(raw, mode, start_override=None):
    start, charge = (1, 0) if mode == 'wave' else (1, 1) if mode == 'both' else (0, 1)
    if start_override is not None:
        start = start_override
    text = raw.decode('utf-8')
    from .incar_text import merge
    for tag, value in [('ISTART', start), ('ICHARG', charge)]:
        text = merge(text, f'{tag} = {value}\n')
    return text.encode('utf-8')


def chain_source_snapshot(bundle_id, manifest, source_id, alias, kind):
    if manifest.get('source_contract', {}).get('schema') == 'fpilot.source-contract.v2':
        return _v2_chain_source(bundle_id, manifest, source_id, alias, kind)
    return _legacy_chain_source(bundle_id, manifest, source_id, alias, kind)


def _v2_chain_source(bundle_id, manifest, source_id, alias, kind):
    from . import source_contracts as sources
    if kind not in ('dependency', 'scf-restart', 'relax-restart'):
        raise ValueError('计算链来源文件合同无效')
    source = get(source_id)
    if source.get('config', {}).get('alias') != alias or source.get('project_id') != frozen_project(bundle_id)['id']:
        raise ValueError('计算链来源须属于同一项目和主机')
    policy = copy.deepcopy(manifest['source_plan'])
    _, raw = bundle(bundle_id, allow_dependencies=True)
    report = {**manifest, 'files': {name: value.decode() for name, value in raw.items() if name != 'POTCAR'}}
    if kind != 'dependency':
        report.pop('node_poscar', None)  # A continuation starts from its actual previous geometry.
        stage = kind.split('-', 1)[0]
        if stage != manifest['stage'] or source['node_id'] != manifest['node_id'] or source['state'] != 'COMPLETED':
            raise ValueError('续算来源与当前节点或已完成状态不符')
        start = sources.wave_start(stage, raw['INCAR'], continuing=stage == 'relax')
        policy.update(mode='self', parent_id=None, parent_stage=None, purpose='continue' if stage == 'relax' else 'charge',
                      structure_file='CONTCAR' if stage == 'relax' else 'POSCAR',
                      files='wave' if stage == 'relax' else 'both',
                      required_files=['CONTCAR', 'WAVECAR'] if stage == 'relax' else ['POSCAR', 'CHGCAR', 'WAVECAR'],
                      electronic_usage='none' if stage == 'relax' else 'initial',
                      initialization={'ISTART': start, 'ICHARG': 0 if stage == 'relax' else 1})
        report['files']['INCAR'] = _restart_incar(raw['INCAR'], 'wave' if stage == 'relax' else 'both', start).decode()
    contract = sources.bind(policy, source, report, manifest.get('verification_mode', 'full'))
    roles = contract['roles']
    electronic = ('wavefunction' in roles, 'charge' in roles)
    file_mode = {(True,True): 'both', (True,False): 'wave', (False,True): 'charge', (False,False): 'structure'}
    return {'schema': 'fpilot.chain-source.v1', 'source_attempt_id': source_id,
            'source_path': next(iter(roles.values()))['source_path'], 'source_state': source['state'],
            'source_job_id': source.get('job_id'), 'kind': kind,
            'verification_mode': contract['verification_mode'], 'source_contract': contract,
            'mode': file_mode[electronic],
            'initialization': _effective_initialization(report['files']['INCAR'].encode()), 'actual_poscar': report['files']['POSCAR'],
            'files': {role['file']: {**role['metadata'], **({'external': True} if source.get('path_schema')=='fpilot.external-vasp.v1' else {})} for role in roles.values()}}


def _legacy_chain_source(bundle_id, manifest, source_id, alias, kind):
    """Only file identity and attempt lineage are binding for an approved chain."""
    required = ({'dependency': sorted({item['file'] for item in manifest.get('dependencies', [])}),
                 'relax-restart': ['CONTCAR', 'WAVECAR'],
                 'scf-restart': ['CONTCAR', 'CHGCAR', 'WAVECAR']}).get(kind)
    if not required or any(name not in ('CONTCAR', 'CHGCAR', 'WAVECAR') for name in required):
        raise ValueError('计算链来源文件合同无效')
    if kind.endswith('-restart') and manifest.get('stage') != kind.split('-', 1)[0]:
        raise ValueError('续算阶段与冻结输入不符')
    source = get(source_id)
    if source.get('state') != 'COMPLETED' or source.get('path_schema') != 'fpilot.remote-attempt-path':
        raise ValueError('计算链来源不是已完成的受控 attempt')
    if source.get('config', {}).get('alias') != alias:
        raise ValueError('计算链依赖须在同一主机读取')
    if source.get('project_id') != frozen_project(bundle_id).get('id'):
        raise ValueError('计算链来源不属于同一项目')
    if kind == 'dependency' and source.get('node_id') not in {
            item.get('node_id') for item in manifest.get('dependencies', [])}:
        raise ValueError('来源 attempt 与冻结的直接上游不符')
    if kind.endswith('-restart') and source.get('node_id') != manifest.get('node_id'):
        raise ValueError('续算来源与当前节点不符')
    source_path = attempt_path(source)['shell']
    if manifest.get('verification_mode') in ('lightweight', 'full'):
        from .source_files import snapshot
        found = snapshot(alias, source_path, required, ssh, manifest['verification_mode'])
        return {'schema': 'fpilot.chain-source.v1', 'source_attempt_id': source_id,
                'source_path': source_path, 'source_state': source['state'],
                'source_job_id': source.get('job_id'), 'kind': kind,
                'verification_mode': manifest['verification_mode'],
                'mode': 'wave' if kind == 'relax-restart' else 'both' if kind == 'scf-restart' or 'WAVECAR' in required else None,
                'files': found}
    checks = '\n'.join("test -s {0}\nprintf 'FPILOT_CHAIN={0}|'\nsha256sum {0} | awk '{{printf $1\"|\"}}'\nwc -c < {0}".format(name) for name in required)
    receipt = ssh(alias, 'set -e\ncd ' + remote_paths.shell_path(source_path) + '\n' + checks, timeout=180)
    if receipt['exit_code'] != 0:
        raise ValueError('计算链来源文件不可读或为空')
    found = {m.group(1): {'sha256': m.group(2), 'size_bytes': int(m.group(3))}
             for m in re.finditer(r'^FPILOT_CHAIN=(CONTCAR|CHGCAR|WAVECAR)\|([a-f0-9]{64})\|(\d+)\s*$', receipt['stdout'], re.M)}
    if set(found) != set(required):
        raise ValueError('计算链来源文件哈希回执不完整')
    return {'schema': 'fpilot.chain-source.v1', 'source_attempt_id': source_id,
            'source_path': source_path, 'source_state': source['state'],
            'source_job_id': source.get('job_id'), 'kind': kind,
            'mode': 'wave' if kind == 'relax-restart' else 'both' if kind == 'scf-restart' or 'WAVECAR' in required else None,
            'files': found}


def restart_snapshot(bundle_id, manifest, files, source_id, alias, mode, reason):
    if mode not in ('both', 'charge') or not isinstance(reason, str) or len(reason) > 2000:
        raise ValueError('请选择 CHGCAR 或 WAVECAR+CHGCAR 续算')
    if manifest['stage'] not in ('relax', 'scf'):
        raise ValueError('当前仅 relax/SCF 支持从同节点续算')
    source = get(source_id)
    if source.get('path_schema') != 'fpilot.remote-attempt-path':
        raise ValueError('续算来源缺少可核对的远端 attempt 路径')
    if source.get('config',{}).get('alias') != alias:
        raise ValueError('续算文件须在当前主机可读；请选择同一主机的来源')
    identity = remote_paths.frozen_identity(manifest, frozen_project(bundle_id))
    warnings = []
    if source.get('state') != 'COMPLETED':
        warnings.append('来源未标记 COMPLETED；请自行核对程序结束与收敛')
    if (source.get('evidence') or {}).get('ediff_reached') is not True:
        warnings.append('来源没有已确认的电子收敛证据')
    if source.get('project_id') != identity['project_id']:
        warnings.append('来源与当前输入属于不同项目')
    old_files = {}
    try:
        old_manifest, old_files = bundle(source['bundle_id'], allow_dependencies=True)
    except (KeyError, OSError, ValueError):
        warnings.append('来源冻结输入不可读取；仅按远端文件哈希记录来源')
    else:
        if old_manifest.get('stage') not in ('relax', 'scf'):
            warnings.append('来源阶段不是 relax/SCF')
        if old_files.get('POTCAR') != files.get('POTCAR'):
            warnings.append('POTCAR 与来源不同')
        old_poscar = old_files.get('POSCAR', old_files.get('POSCAR.reference', b''))
        new_poscar = files.get('POSCAR', files.get('POSCAR.reference', b''))
        try:
            old_counts = old_poscar.decode('utf-8').splitlines()[6].split()
            new_counts = new_poscar.decode('utf-8').splitlines()[6].split()
            if old_counts != new_counts:
                warnings.append('结构物种顺序或原子数与来源不同')
        except (UnicodeError, IndexError):
            warnings.append('来源或当前结构物种计数不可读取')
        for tag in ('GGA','ISPIN','LDAU','LDAUTYPE','LDAUL','LDAUU','LDAUJ','LMAXMIX',
                    'ENCUT','PREC','LSORBIT','LNONCOLLINEAR','SAXIS','GGA_COMPAT'):
            old = _incar_value(old_files['INCAR'], tag)
            new = _incar_value(files['INCAR'], tag)
            if old != new:
                warnings.append(f'{tag} 不同：来源={old or "未设置"}，本次={new or "未设置"}')
        from .source_contracts import same_wave_sampling
        if mode == 'both' and not same_wave_sampling(old_files,files):
            warnings.append('KPOINTS 与来源不同，WAVECAR 可能无法读取')
    required = ['CHGCAR'] + (['WAVECAR'] if mode == 'both' else [])
    source_path = attempt_path(source)['shell']
    source_expr = remote_paths.shell_path(source_path)
    if manifest.get('verification_mode') in ('lightweight', 'full'):
        from .source_files import snapshot
        records = snapshot(alias, source_path, required, ssh, manifest['verification_mode'])
    else:
        checks = '\n'.join(f"test -s {name}\nprintf 'FPILOT_RESTART={name}|'\nsha256sum {name} | awk '{{printf $1\"|\"}}'\nwc -c < {name}" for name in required)
        receipt = ssh(alias, 'set -e\ncd '+source_expr+'\n'+checks, timeout=180)
        if receipt['exit_code'] != 0:
            raise ValueError('续算文件不可读或为空；未准备新 attempt')
        records = {}
        for match in re.finditer(r'^FPILOT_RESTART=(CONTCAR|CHGCAR|WAVECAR)\|([a-f0-9]{64})\|(\d+)\s*$', receipt['stdout'], re.M):
            records[match.group(1)] = {'sha256':match.group(2), 'size_bytes':int(match.group(3))}
        if set(records) != set(required):
            raise ValueError('续算文件哈希回执不完整')
    old_saxis = _incar_value(old_files['INCAR'], 'SAXIS') if old_files.get('INCAR') else None
    new_saxis = _incar_value(files['INCAR'], 'SAXIS')
    saxis_change = {'source':old_saxis, 'target':new_saxis} if old_saxis != new_saxis else None
    return {'schema':'fpilot.restart-snapshot.v1', 'source_attempt_id':source_id,
            'source_path':source_path, 'source_state':source['state'], 'files':records,
            'mode':mode, 'reason':reason.strip(), 'source_converged':bool((source.get('evidence') or {}).get('ediff_reached')),
            'source_bundle_id':source.get('bundle_id'), 'target_bundle_id':bundle_id,
            'compatibility_warnings':warnings, 'saxis_change':saxis_change}


def dependency_snapshot(bundle_id, manifest, files, upstream_attempt_id, alias, reason):
    if not upstream_attempt_id or not isinstance(reason,str) or len(reason) > 2000:
        raise ValueError('依赖任务必须绑定相连节点的上游 attempt')
    parent=get(upstream_attempt_id)
    if parent.get('path_schema') != 'fpilot.remote-attempt-path':
        raise ValueError('上游 attempt 目录结构不受支持')
    if parent.get('state') != 'COMPLETED':
        raise ValueError('上游 attempt 未以 COMPLETED 结束，依赖任务不推进')
    evidence=parent.get('evidence') or {}
    if evidence.get('wrapper_exit') not in (0, None) or not evidence.get('vasp_timing'):
        raise ValueError('上游缺少 VASP timing 或报告了非零退出，依赖任务不推进')
    if manifest['stage'] in ('dos','bands','vasp-wannier') and evidence.get('ediff_reached') is not True:
        raise ValueError('固定电荷下游需要已确认电子收敛的 SCF 来源')
    from .execution_modes import is_direct, has_execution_receipt
    if is_direct(parent['config']):
        if not has_execution_receipt(parent) or not evidence.get('output_sanity'):
            raise ValueError('上游直接任务缺少可核对的运行回执或有效结束证据')
        if manifest['stage'] in ('dos','bands','vasp-wannier'):
            from .source_contracts import electronic
            if not electronic(evidence):
                raise ValueError('固定电荷下游需要已确认最终电子收敛的 SCF 来源')
    elif not re.fullmatch(r'\d+(?:\.[A-Za-z0-9_.-]+)?',str(parent.get('job_id') or '')):
        raise ValueError('上游没有可核对的精确 job ID，依赖任务不推进')
    if parent.get('config',{}).get('alias') != alias:
        raise ValueError('依赖文件仅可在同一登记主机内复用')
    dependency_node=next(iter({item['node_id'] for item in manifest['dependencies']}))
    from .calculation_nodes import owner as attempt_owner
    if attempt_owner(parent) != dependency_node:
        raise ValueError('上游 attempt 与冻结包指定的依赖节点不一致')
    project=frozen_project(bundle_id)
    identity=remote_paths.frozen_identity(manifest,project)
    if parent.get('project_id') != identity['project_id'] or parent.get('flow_id') != identity['flow_id']:
        raise ValueError('上游 attempt 不属于同一项目和流程')
    parent_manifest,parent_files=bundle(parent['bundle_id'],allow_dependencies=True)
    allowed_parent = {'relax': ('relax',), 'scf': ('relax', 'scf'),
                      'dos': ('scf',), 'bands': ('scf',), 'vasp-wannier': ('scf',)}.get(manifest['stage'], ())
    if parent_manifest.get('stage') not in allowed_parent:
        raise ValueError('上游阶段不符合固定依赖链')
    compatibility_warnings=[]
    if parent_files['POTCAR'] != files['POTCAR']:
        compatibility_warnings.append('上游 POTCAR 与当前节点不同')
    if manifest['stage'] in ('dos','bands','vasp-wannier'):
        for tag in ('GGA','ISPIN','LDAU','LDAUTYPE','LDAUL','LDAUU','LDAUJ','LMAXMIX',
                    'LSORBIT','LNONCOLLINEAR','SAXIS','GGA_COMPAT'):
            if _incar_value(parent_files['INCAR'],tag) != _incar_value(files['INCAR'],tag):
                compatibility_warnings.append('上游 INCAR 与当前节点不同：'+tag)
    required=sorted({item['file'] for item in manifest['dependencies']})
    source=attempt_path(parent)['shell']
    source_expr=remote_paths.shell_path(source) if attempt_path(parent)['root'] else '"$HOME"/'+shlex.quote(parent['relative_path'])
    if manifest.get('verification_mode') in ('lightweight', 'full'):
        from .source_files import snapshot
        records = snapshot(alias, source, required, ssh, manifest['verification_mode'])
    else:
        checks='\n'.join(f"test -s {name}\nprintf 'FPILOT_DEP={name}|'\nsha256sum {name} | awk '{{printf $1\"|\"}}'\nwc -c < {name}" for name in required)
        receipt=ssh(alias,'set -e\ncd '+source_expr+'\n'+checks,timeout=30)
        if receipt['exit_code'] != 0:
            raise ValueError('上游依赖文件不可读或为空；没有推进')
        records={}
        for match in re.finditer(r'^FPILOT_DEP=(CONTCAR|CHGCAR)\|([a-f0-9]{64})\|(\d+)\s*$',receipt['stdout'],re.M):
            records[match.group(1)]={'sha256':match.group(2),'size_bytes':int(match.group(3))}
        if set(records) != set(required):
            raise ValueError('上游依赖回执不完整；没有推进')
    return {'schema':'fpilot.dependency-snapshot.v1','upstream_attempt_id':parent['id'],
            'upstream_job_id':parent.get('job_id'),'source_path':source,'source_path_absolute':parent.get('remote_path_absolute'),
            'source_node_id':parent['node_id'],'source_state':'COMPLETED','files':records,
            'reason':reason.strip(),'scientific_validation':evidence.get('scientific_validation','NOT_PERFORMED'),
            'compatibility_warnings':compatibility_warnings}
def frozen_project(key):
    if not re.fullmatch('[a-f0-9]{64}',key):raise ValueError('冻结输入 ID 无效')
    from .file_cache import identity
    return copy.deepcopy(_frozen_project(identity(ROOT/'inputs'/(key+'.zip')), key))


@lru_cache(maxsize=64)
def _frozen_project(file_identity, key):
    """Read the small project identity record embedded in a frozen ZIP.

    ``POTCAR`` is intentionally not read here; path planning only needs the
    project graph identity and the manifest.  Older synthetic bundles may not
    contain ``project.json`` and are rejected by ``frozen_identity`` unless
    their manifest carries an explicit project ID.
    """
    if not re.fullmatch('[a-f0-9]{64}',key):raise ValueError('冻结输入 ID 无效')
    raw = Path(file_identity[0]).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=key:raise ValueError('冻结包 hash 校验失败')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        try:
            return json.loads(archive.read('project.json'))
        except KeyError:
            return None


def attempt_path(record):
    """Return the only supported 当前 attempt path."""
    if record.get('path_schema') != 'fpilot.remote-attempt-path':
        raise ValueError('attempt 目录结构不受支持')
    root = record.get('remote_workspace_root')
    relative = record.get('remote_relative_path')
    if root and relative:
        root = remote_paths.normalize_workspace_root(root)
        relative = remote_paths.normalize_relative_path(relative)
        return {
            'root': root,
            'relative': relative,
            'shell': record.get('remote_path_absolute') or remote_paths.join_workspace(root, relative),
        }
    raise ValueError('当前 attempt 缺少冻结的工作区根目录或相对路径')


def path_preview(bundle_id,alias,remote_workspace_root=None):
    """Read-only layout preview, independent of scheduler and free capacity."""
    if alias not in servers.load_registry()['hosts']:
        raise ValueError('请选择登记的 SSH 别名')
    project=frozen_project(bundle_id)
    with zipfile.ZipFile(ROOT/'inputs'/(bundle_id+'.zip')) as archive:
        manifest=json.loads(archive.read('manifest.json'))
    identity=remote_paths.readable_identity(manifest,project)
    root, project_relative = remote_paths.project_location(project, alias, remote_workspace_root)
    receipt=ssh(alias,remote_paths.workspace_probe_command(root),timeout=30)
    snapshot=remote_paths.parse_workspace_probe(receipt,root)
    relative=remote_paths.attempt_relative_path(identity['project_slug'],identity['stage_sequence'],identity['stage_slug'],'YYYYMMDD-HHMMSS-XXXX', project_relative,
                                                policy=project.get('remotePathPolicy'))
    return {**identity,'alias':alias,'remote_workspace_root':root,'workspace':snapshot,
            'remote_path_absolute':remote_paths.absolute_attempt_path(snapshot['absolute_path'],relative),
            'remote_mutation':False,'path_schema':'fpilot.remote-attempt-path','note':'只读路径预览；时间与短后缀在准备执行时生成，不创建目录或提交任务。'}


def prepare(bundle_id,config,probe_id,node,cores=None,reason='',template_id=None,retry_of=None,
            dependency_attempt_id=None,dependency_reason='',project_id=None,
            restart_attempt_id=None,restart_mode=None,restart_reason='',attempt_id=None,
            chain_source_id=None,chain_source_kind=None,execution_scope=None):
    recycle.assert_available('inputs',bundle_id,{'project_id':project_id,'template_id':template_id,'source_attempt_ids':[v for v in (retry_of,dependency_attempt_id,restart_attempt_id,chain_source_id) if v]})
    if attempt_id is not None:
        recycle.assert_available('attempts',attempt_id)
        if not re.fullmatch(r'[a-f0-9]{32}',attempt_id): raise ValueError('attempt ID 无效')
        try: existing=get(attempt_id)
        except ValueError: existing=None
        if existing:
            if existing.get('bundle_id')!=bundle_id or existing.get('project_id')!=project_id or existing.get('config',{}).get('alias')!=config.get('alias') or existing.get('node')!=node:
                raise ValueError('确定性 case attempt ID 已被不同输入占用')
            return existing
    if (ROOT/'recycle'/'inputs'/bundle_id).exists():
        raise ValueError('冻结输入已移入回收区，请先恢复')
    if template_id and (ROOT/'recycle'/'job-templates'/template_id).exists():
        raise ValueError('提交脚本已移入回收区，请先恢复')
    project = frozen_project(bundle_id)
    if project_id is not None and (not project or project.get('id') != project_id):
        raise ValueError('冻结输入不属于当前项目')
    if project_id and recycle.inactive('projects',project_id):
        raise ValueError('当前项目已移入回收区')
    if retry_of:
        parent=get(retry_of)
        if parent.get('path_schema') != 'fpilot.remote-attempt-path':
            raise ValueError('attempt 目录结构不受支持，不能重试')
        if parent['state'] not in ('FAILED','COMPLETED','CANCELLED','PREPARED'):
            raise ValueError('在途任务请先核查；UNKNOWN 使用明确确认的恢复入口')
    from . import workbench_settings, execution_modes
    mode = execution_modes.validate_mode(config)
    if 'command_mode' in config and mode is None:
        config = {k:v for k,v in config.items() if k != 'command_mode'}
    if template_id is None:
        template_id=servers.selected_template(config)
    if config.get('runtime_source')=='script' and template_id:
        config=servers.with_script(config,template_id)
    settings_snapshot=workbench_settings.snapshot(config['alias'],servers.program_name(config),config,template_id)
    rendered=servers.preview_for_prepare(config,probe_id,node,cores,reason)
    probe_id=rendered.get('probe_id',probe_id)
    if not rendered['resource_ready']:raise ValueError('资源检查未通过：'+'; '.join(rendered['blockers']))
    template_snapshot = None
    scheduler=servers.normalize_scheduler(config.get('scheduler'))
    if template_id:
        template_snapshot = job_templates.render_template(template_id,
            template_resources(rendered['profile']), config['alias'], config)
        if not template_snapshot['submission_supported']:
            raise ValueError('模板执行检查未通过：' + '; '.join(template_snapshot['execution_blockers']))
        rendered['script'] = template_snapshot['rendered_text']
    manifest,files=bundle(bundle_id,allow_dependencies=True)
    from . import source_contracts, branch_bindings
    frozen_scope=manifest.get('execution_scope')
    if not frozen_scope:
        from .scans import case_scopes
        legacy_scopes=case_scopes().get(bundle_id,[])
        if legacy_scopes and execution_scope not in legacy_scopes:
            raise ValueError('旧扫描 case 只能通过其冻结批次运行')
    if frozen_scope and frozen_scope != manifest['node_id'] and execution_scope != frozen_scope:
        raise ValueError('扫描 case 只能通过其冻结批次运行，不能作为基础节点的单任务提交')
    if frozen_scope and execution_scope and execution_scope != frozen_scope:
        raise ValueError('执行身份与冻结输入不一致')
    execution_scope=execution_scope or frozen_scope
    contract = manifest.get('source_contract')
    binding = branch_bindings.check(project,manifest['node_id'],config['alias'],contract,execution_scope)
    role_source = None
    restart = None
    chain_source = None
    if contract and contract.get('mode')=='planned' and manifest.get('dependencies') and not chain_source_id and not dependency_attempt_id:
        raise ValueError('此输入绑定计算链计划节点，请从冻结计算链运行')
    if contract and contract.get('schema') == 'fpilot.source-contract.v2' and contract.get('mode') == 'planned' and dependency_attempt_id:
        chain_source_id, chain_source_kind = dependency_attempt_id, 'dependency'
        dependency_attempt_id, dependency_reason = None, ''
    if contract and not chain_source_id:
        if dependency_attempt_id or restart_attempt_id or restart_mode or restart_reason:
            raise ValueError('计算来源已冻结，请返回计算配置修改；提交页不能覆盖来源')
        role_source = source_contracts.materialize(contract,config['alias'])
    elif chain_source_id:
        if restart_attempt_id or dependency_attempt_id or retry_of:
            raise ValueError('计算链来源不能与手动来源或重试混用')
        chain_source = chain_source_snapshot(bundle_id, manifest, chain_source_id, config['alias'], chain_source_kind)
        if chain_source.get('actual_poscar'):
            files.pop('POSCAR.reference', None)
            files['POSCAR'] = chain_source['actual_poscar'].encode()
        if manifest.get('stage') == 'bands' and chain_source_kind == 'dependency':
            structure_file = manifest.get('source_plan', {}).get('structure_file', 'CONTCAR')
            if structure_file and (manifest.get('band_path_source_sha256') != chain_source['files'].get(structure_file, {}).get('sha256') or
                    manifest.get('band_path_source_attempt_id') != chain_source_id):
                raise ValueError('能带路径与本次 SCF 实际结构来源不一致')
        if chain_source_kind in ('relax-restart', 'scf-restart'):
            files['INCAR'] = _restart_incar(files['INCAR'], 'wave' if chain_source_kind == 'relax-restart' else 'both',
                                           chain_source.get('initialization', {}).get('ISTART'))
        restart = chain_source if chain_source_kind != 'dependency' else None
    elif restart_attempt_id:
        restart = restart_snapshot(bundle_id,manifest,files,restart_attempt_id,config['alias'],restart_mode,restart_reason)
        files['INCAR'] = _restart_incar(files['INCAR'],restart_mode)
    elif manifest.get('restart_required'):
        raise ValueError('此冻结输入指定 ICHARG=1；请先选择同项目、同服务器的兼容 CHGCAR 来源')
    elif restart_mode or restart_reason:
        raise ValueError('续算参数缺少来源 attempt')
    from . import incar_text
    external_issue = incar_text.external_update_issue(incar_text.parse(files['INCAR'].decode())[0])
    if external_issue:
        raise ValueError(external_issue)
    parameter_warnings=[]
    if scheduler != 'custom':
        parameter_warnings=review_parallel(manifest,files.get('INCAR',b'').decode('utf-8',errors='replace'),rendered['profile'],chain_source.get('source_contract') if chain_source else contract)
    restart_policy=None
    dependency=None
    if manifest.get('dependencies') and not restart and not chain_source and not contract:
        restart_policy=_restart_policy(manifest,files)
        dependency=dependency_snapshot(bundle_id,manifest,files,dependency_attempt_id,config['alias'],dependency_reason)
        if manifest['stage'] == 'bands':
            source_hash = manifest.get('band_path_source_sha256')
            final_hash = dependency['files']['CONTCAR']['sha256']
            source_attempt = manifest.get('band_path_source_attempt_id')
            if source_hash != final_hash or source_attempt and source_attempt != dependency_attempt_id:
                raise ValueError('能带路径尚未依据该 SCF 最终 CONTCAR 生成：请读取该文件、重新生成或编辑路径并冻结输入；未准备提交')
    elif (dependency_attempt_id or dependency_reason) and not restart and not chain_source:
        raise ValueError('该冻结输入没有图依赖；若要读取上游 CHGCAR，请在“续算来源”中选择 attempt')
    ncl_required=any(_incar_value(files['INCAR'],tag) in ('.TRUE.','TRUE','T') for tag in ('LSORBIT','LNONCOLLINEAR'))
    executable_name=PurePosixPath(config['vasp_executable']).name
    from . import input_policy
    if ncl_required and executable_name!='vasp_ncl':
        if input_policy.advisory(manifest):parameter_warnings.append('SOC／非共线输入通常需要 vasp_ncl，请核对所选脚本；保留当前选择')
        else:raise ValueError('非共线/SOC 输入必须明确选择 vasp_ncl 运行方式/脚本')
    if executable_name not in ('vasp_std','vasp_ncl'):
        if input_policy.advisory(manifest):parameter_warnings.append('请核对脚本中的实际 VASP 程序')
        else:raise ValueError('当前 VASP 程序应明确选择 vasp_std 或 vasp_ncl')
    with tempfile.TemporaryDirectory() as temp:
        for name,data in files.items():
            target='POSCAR' if name=='POSCAR.reference' else name
            (Path(temp)/target).write_bytes(data)
        audit=servers.pbs.audit_inputs(temp,profile='relax' if manifest['stage']=='relax' else 'static',executable=executable_name)
    audit=input_policy.input_audit(audit,manifest)
    audit.setdefault('warnings',[]).extend(parameter_warnings)
    audit=_review_input_audit(audit,dependency or (chain_source if chain_source_kind == 'dependency' else None),
                              role_source or restart,manifest['stage'])
    if rendered['profile'].get('resource_mode') == 'gpu' and _incar_value(files['INCAR'], 'NCORE') not in (None, '', '1'):
        audit.setdefault('warnings', []).append('GPU 模式按 VASP OpenACC 的 NCORE=1 检查 MPI/KPAR；原 INCAR 未修改，实际 GPU 程序能力仍需核对')
    storage_source = role_source or chain_source or restart or dependency
    storage_plan = source_file_plan(storage_source, files['INCAR'])
    preserve_geometry = manifest.get('selective_flags') or (manifest.get('node_poscar') and not (chain_source_kind or '').endswith('-restart'))
    if preserve_geometry and any(entry['target'] == 'POSCAR' for entry in storage_plan.values()):
        raise ValueError('此续算来源将覆盖节点 POSCAR，请在节点配置中明确结构来源并重新冻结。')
    identity = remote_paths.readable_identity(manifest, project)
    with closing(db()) as identity_db:
        prior_attempts = [json.loads(row[0]) for row in identity_db.execute('SELECT body FROM attempts')]
    for prior in prior_attempts:
        if prior.get('path_schema') != 'fpilot.remote-attempt-path' or prior.get('project_id') != identity['project_id']:
            continue
        # Local preparation cannot permanently claim a remote directory name.
        never_submitted = (prior.get('state') in ('PREPARED', 'FAILED') and
                           not prior.get('job_id') and
                           (prior.get('not_dispatched') is True or
                            (prior.get('state') == 'PREPARED' and
                             not prior.get('dispatch_started_at') and not prior.get('dispatch_receipt'))))
        if never_submitted:
            continue
        if prior.get('project_slug') != identity['project_slug']:
            raise ValueError('该项目已有远端派发记录，远程项目标识已锁定')
        if prior.get('node_id') == identity['node_id'] and (
            prior.get('stage_sequence') != identity['stage_sequence'] or
            prior.get('stage_slug') != identity['stage_slug']
        ):
            raise ValueError('该节点已产生 当前 attempt，远程阶段标识已锁定')
    root, project_relative = remote_paths.project_location(project, config['alias'], config.get('remote_workspace_root'))
    workspace_receipt = ssh(config['alias'], remote_paths.workspace_probe_command(root), timeout=30)
    snapshot = remote_paths.parse_workspace_probe(workspace_receipt, root)
    key=attempt_id or uuid.uuid4().hex
    attempt_segment=datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')+'-'+key[:4]
    relative = remote_paths.attempt_relative_path(identity['project_slug'],identity['stage_sequence'],identity['stage_slug'],attempt_segment, project_relative,
                                                  policy=project.get('remotePathPolicy'))
    remote_path = remote_paths.join_workspace(root, relative)
    absolute_path = remote_paths.absolute_attempt_path(snapshot['absolute_path'], relative)
    artifact_names = (
        'INCAR', 'POSCAR', 'KPOINTS', 'POTCAR', script_name(scheduler),
        '_fpilot/attempt.json', '_fpilot/materialization.json',
        '_fpilot/dependency.json',
        'input-manifest.sha256', 'OUTCAR', 'vasp.out', 'vasp.err',
        'CONTCAR', 'OSZICAR', 'CHGCAR', 'WAVECAR', 'vasprun.xml',
        '.job-id', '.exit-status',
    )
    artifact_paths = {name: absolute_path + '/' + name for name in artifact_names if name!='KPOINTS' or name in files}
    script=with_exit_trap(rendered['script'],scheduler)
    stored_config = dict(config)
    stored_config['remote_workspace_root'] = root
    record={'id':key,'state':'PREPARED','created_at':now(),'bundle_id':bundle_id,'config':stored_config,
            'parameter_review':manifest.get('parameter_review'), 'incar_mode':manifest.get('incar_mode','overlay'),
            'probe_id':probe_id,'node':node,'cores':cores,'reason':reason,'profile':rendered['profile'],
            'project_id':identity['project_id'],'flow_id':identity['flow_id'],'node_id':identity['node_id'],
            'project_name':project.get('name'),
            'node_label':next((n.get('data',{}).get('label') for n in project.get('nodes',[]) if n.get('id')==identity['node_id']),None),
            'project_slug':identity['project_slug'],'flow_slug':identity['flow_slug'],
            'stage_sequence':identity['stage_sequence'],'stage_slug':identity['stage_slug'],
            'attempt_segment':attempt_segment,
            'remote_workspace_root':root,'remote_workspace_root_abs':snapshot['absolute_path'],
            'remote_workspace_snapshot':snapshot,'remote_relative_path':relative,
            'relative_path':relative,'remote_path':remote_path,'remote_path_absolute':absolute_path,
            'remote_host':config['alias'],'artifact_paths':artifact_paths,
            'remote_path_policy': project.get('remotePathPolicy'),
            'remote_project_path_absolute':remote_paths.project_path(snapshot['absolute_path'],project_relative),
            'path_schema':'fpilot.remote-attempt-path','script':script,'input_audit':audit,
            'source_file_plan':storage_plan,'source_contract':contract, 'role_source_snapshot':role_source,
            'final_incar': files['INCAR'].decode(),
            'effective_input': {'schema': 'fpilot.effective-input.v1',
                                'files': {('POSCAR' if name == 'POSCAR.reference' else name):
                                          {'sha256': hashlib.sha256(raw).hexdigest(), 'size_bytes': len(raw)}
                                          for name, raw in files.items()},
                                'initialization': _effective_initialization(files['INCAR']),
                                'source_files': storage_plan},
            'execution_scope':execution_scope or identity['node_id'],'branch_scopes':binding['scopes'],
            'settings_snapshot':settings_snapshot,
            'script_sha256':hashlib.sha256(script.encode()).hexdigest(),'job_id':None,'scheduler':scheduler,
            'note':'准备完成尚未上传；点击提交授权仅此 attempt 一次 {}。'.format('运行自定义命令' if scheduler=='custom' else 'sbatch' if scheduler=='slurm' else 'qsub')}
    if contract and contract.get('roles') and manifest.get('dependencies'):
        first=next(iter(contract['roles'].values()))
        record['dependency_snapshot']={'schema':'fpilot.dependency-snapshot.v1','upstream_attempt_id':first['attempt_id'],'source_path':first['source_path'],'source_node_id':first['node_id'],'files':role_source['files'],'reason':'冻结来源合同','scientific_validation':'NOT_PERFORMED'}
    if dependency:
        record['dependency_snapshot']=dependency
        record['restart_policy']=restart_policy
        record['note']='依赖快照和显式重启参数已冻结；尚未上传，提交前会再次核对上游哈希。'
    if restart and not chain_source:
        record['restart_snapshot']=restart
        record['restart_policy']={'ISTART':1 if restart_mode=='both' else 0,'ICHARG':1,
                                  'required_files':sorted(restart['files']),'uses_wavecar':restart_mode=='both',
                                  'note':'只读文件使用硬链接；可能写出的 CHGCAR/WAVECAR 使用独立文件。'}
        record['final_incar']=files['INCAR'].decode('utf-8')
        record['note']='续算来源与文件哈希已冻结；提交前将再次核对。'
    if chain_source:
        record['chain_source_snapshot'] = chain_source
        if chain_source_kind.endswith('-restart'):
            record['restart_policy'] = {'ISTART': int(_incar_value(files['INCAR'], 'ISTART')), 'ICHARG': 0 if chain_source_kind == 'relax-restart' else 1,
                                        'required_files': sorted(chain_source['files']), 'uses_wavecar': True}
            record['final_incar'] = files['INCAR'].decode('utf-8')
        else:
            record['restart_policy'] = _restart_policy(manifest, files)
        record['note'] = '计算链来源文件已核对并冻结哈希；提交前再次复核。'
    if template_snapshot:
        record['template_snapshot'] = template_snapshot
    for info in storage_plan.values():
        if info['target'] == 'POSCAR':
            record['effective_input']['files']['POSCAR'] = {k: info[k] for k in ('sha256', 'size_bytes')}
    if retry_of:record['retry_of']=retry_of
    with closing(db()) as c:
        from .execution_control import journal
        c.execute('INSERT INTO attempts VALUES(?,?,?)',(key,'PREPARED',json.dumps(record,ensure_ascii=False)))
        journal(c,key,'PREPARED',{'retry_of':retry_of});c.commit()
    return record


def ssh(alias,command,data=None,timeout=90,stdout_limit=524288,mutating=None,lane='normal'):
    if os.environ.get('FPILOT_SSH_MODE', 'session') == 'session':
        from .remote_transport import run
        return run(alias,command,data,timeout,stdout_limit,mutating=mutating,lane=lane)
    args=['ssh',*ssh_multiplex_options(alias),'-o','BatchMode=yes','-o','ConnectTimeout=8','-o','ServerAliveInterval=10','-o','ServerAliveCountMax=2',
          '-o','StrictHostKeyChecking=yes',alias,command]
    from .remote_transport import legacy
    return legacy(args,data,timeout,stdout_limit,lane=lane)


def ssh_multiplex_options(alias):
    """Reuse a connection briefly without changing the user's SSH config."""
    from .platform_runtime import ssh_options
    return ssh_options(alias)


pbs_history_command=batch_scheduler.pbs_history_command
pbs_history_evidence=batch_scheduler.pbs_history_evidence
recovered_job_command=batch_scheduler.recovered_job_command


def start_watcher(key):
    record=get(key)
    try:
        with (ROOT/(key+'.watch.log')).open('ab') as log:
            process=subprocess.Popen([sys.executable,str(Path(__file__).resolve().parents[1]/'scripts/watch_execution.py'),key],
                stdout=log,stderr=log,start_new_session=True,env={**os.environ,'FPILOT_WORKSPACE':str(ROOT)})
        record=get(key);record['watcher_pid']=process.pid;save(record)
    except OSError as exc:
        record=get(key);record['watcher_error']=str(exc);save(record)


def project_directory_guard(record):
    """Reuse the selected parent; the attempt's exclusive mkdir prevents overwrite.

    Legacy .fpilot/project.json files describe an old local workspace identity,
    not ownership of the user's directory. Leave those files untouched.
    """
    project_dir = remote_paths.shell_path(record['remote_project_path_absolute'])
    return f'''project_dir={project_dir}
mkdir -p "$project_dir"
'''


from .attempt_operations import serialized_submit


@serialized_submit
def submit(key):
    from . import execution_control as control
    record=get(key)
    recycle.assert_available('attempts',key,record)
    if record.get('kind') == 'program':
        from . import program_tasks
        return program_tasks.submit(record)
    if record.get('kind') == 'wannier90-plot':
        from . import wannier_plot_restart
        return wannier_plot_restart.submit(key)
    if record.get('kind') == 'wannier90':
        from . import wannier_execution
        return wannier_execution.submit(key)
    if record['state']!='PREPARED':return record
    if record.get('recovery_operation_id'):
        from .task_recovery import authorized
        if not authorized(record):raise ValueError('恢复授权已暂停，请明确继续本次范围')
    from .workbench_settings import assert_current
    assert_current(record.get('settings_snapshot'))
    # Reject a locally changed frozen script before any remote read.
    snapshot = record.get('template_snapshot')
    if snapshot and (record['script'] != with_exit_trap(snapshot['rendered_text'],scheduler_name(record))):
        raise ValueError('冻结模板脚本不一致；没有提交')
    # Fresh resource probe before every dispatch; unchanged rendered resources required.
    from . import fast_dispatch
    fast=fast_dispatch.enabled(record)
    from .execution_modes import is_direct
    direct = is_direct(record['config'])
    fresh={'id':record['probe_id']} if fast or direct or record['config'].get('resource_policy')=='scheduler_queue' else servers.capacity_probe(record['config'])
    checked_config = record['config']
    if not record.get('template_snapshot') and not checked_config.get('runtime_source'):
        checked_config = {**checked_config, 'runtime_source': 'registered'}
    checked={'resource_ready':True,'profile':record['profile']} if fast else servers.preview(checked_config,fresh['id'],record['node'],record['cores'],record['reason'])
    if not checked['resource_ready'] or checked['profile']!=record['profile']:
        raise ValueError('实时资源已变化或不可用，请重新准备；没有提交')
    if record.get('template_snapshot'):
        snapshot = record['template_snapshot']
        fresh_template = job_templates.render_template(snapshot['id'],
            template_resources(checked['profile']), record['config']['alias'], record['config'])
        if (not fresh_template['submission_supported']
                or fresh_template['rendered_text'] != snapshot['rendered_text']):
            raise ValueError('模板或运行时已变化；没有提交')
        expected_script = with_exit_trap(fresh_template['rendered_text'],scheduler_name(record))
        if record['script'] != expected_script:
            raise ValueError('冻结模板脚本不一致；没有提交')
    manifest,files=bundle(record['bundle_id'],allow_dependencies=True)
    from . import source_contracts, branch_bindings
    if fast:
        for snap in ('role_source_snapshot', 'chain_source_snapshot'):
            source = record.get(snap) or {}
            if any(f.get('external') for f in source.get('files', {}).values()):
                source_contracts.verify_external_sources(source.get('source_contract') or record['source_contract'])
    if not fast and record.get('source_contract') and not record.get('chain_source_snapshot'):
        fresh_role=source_contracts.materialize(record['source_contract'],record['config']['alias'])
        if fresh_role != record.get('role_source_snapshot'):
            raise ValueError('冻结来源发生变化；没有提交')
    if record.get('chain_source_snapshot'):
        snap=record['chain_source_snapshot']
        fresh_chain=snap if fast else chain_source_snapshot(record['bundle_id'],manifest,snap['source_attempt_id'],
                                          record['config']['alias'],snap['kind'])
        if any(fresh_chain.get(k)!=snap.get(k) for k in ('source_attempt_id','source_path','files','kind')):
            raise ValueError('计算链来源文件已变化；没有提交')
        if snap['kind'].endswith('-restart'):
            files['INCAR']=_restart_incar(files['INCAR'],'wave' if snap['kind']=='relax-restart' else 'both',snap.get('initialization',{}).get('ISTART'))
            if files['INCAR'].decode('utf-8')!=record.get('final_incar'):
                raise ValueError('计算链续算 INCAR 与准备记录不一致')
    if record.get('restart_snapshot'):
        snap=record['restart_snapshot']
        fresh_restart=snap if fast else restart_snapshot(record['bundle_id'],manifest,files,snap['source_attempt_id'],
                                       record['config']['alias'],snap['mode'],snap['reason'])
        if any(fresh_restart.get(k)!=snap.get(k) for k in ('source_attempt_id','source_path','files','mode')):
            raise ValueError('续算来源文件或状态已变化；没有提交')
        files['INCAR']=_restart_incar(files['INCAR'],snap['mode'])
        if files['INCAR'].decode('utf-8')!=record.get('final_incar'):
            raise ValueError('续算最终 INCAR 与准备记录不一致；没有提交')
    if record.get('chain_source_snapshot', {}).get('actual_poscar'):
        files.pop('POSCAR.reference', None)
        files['POSCAR'] = record['chain_source_snapshot']['actual_poscar'].encode()
    if scheduler_name(record) != 'custom':
        review_parallel(manifest,files.get('INCAR',b'').decode(),record['profile'],record.get('chain_source_snapshot',{}).get('source_contract') or record.get('source_contract'))
    if not fast and record.get('dependency_snapshot') and not record.get('source_contract'):
        fresh_dependency=dependency_snapshot(record['bundle_id'],manifest,files,
            record['dependency_snapshot']['upstream_attempt_id'],record['config']['alias'],
            record['dependency_snapshot']['reason'])
        stable_fields=('upstream_attempt_id','upstream_job_id','source_path','source_node_id','source_state','files')
        if any(fresh_dependency.get(field) != record['dependency_snapshot'].get(field) for field in stable_fields):
            raise ValueError('上游依赖文件或证据已变化；没有提交，请重新准备')
    scheduler=scheduler_name(record)
    job_script=script_name(scheduler)
    files[job_script]=record['script'].encode()
    binding={k:record[k] for k in ('project_id','flow_id','node_id','remote_workspace_root','remote_path_absolute') if k in record}
    files['_fpilot/attempt.json']=json.dumps({'schema':'fpilot.web-attempt.v1','id':key,'stage':manifest['stage'],'bundle_id':record['bundle_id'],**binding,**{k:record[k] for k in ('scan_batch_id','scan_case_id','scan_case_table_hash','chain_run_id','chain_step_id','chain_plan_hash') if k in record}}).encode()
    files['_fpilot/materialization.json']=json.dumps({'schema':'fpilot.web-materialization.v1','input_audit':record['input_audit'],'config':record['config'],'script_sha256':record['script_sha256'],'template_snapshot':record.get('template_snapshot'),'restart_policy':record.get('restart_policy'),'restart_snapshot':record.get('restart_snapshot'),'dependency_snapshot':record.get('dependency_snapshot'),'chain_source_snapshot':record.get('chain_source_snapshot'),'source_file_plan':record.get('source_file_plan',{}),'source_contract':record.get('source_contract'),'effective_input':record.get('effective_input'),**binding}).encode()
    if record.get('dependency_snapshot'):
        files['_fpilot/dependency.json']=json.dumps(record['dependency_snapshot'],ensure_ascii=False,sort_keys=True).encode()
    files['input-manifest.sha256']=''.join(hashlib.sha256(data).hexdigest()+'  '+name+'\n' for name,data in files.items()).encode()
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w') as archive:
        for name,data in files.items():
            info=tarfile.TarInfo(name);info.size=len(data);info.mode=0o600;archive.addfile(info,io.BytesIO(data))
    source_snapshot = record.get('role_source_snapshot') or record.get('chain_source_snapshot') or record.get('restart_snapshot') or record.get('dependency_snapshot')
    expected_plan = source_file_plan(source_snapshot, files['INCAR'])
    if source_snapshot and 'source_file_plan' not in record:
        raise ValueError('此任务按旧版复制策略准备；请重新准备，确认新的链接/写入策略后再提交')
    if expected_plan != record.get('source_file_plan', {}):
        raise ValueError('上游文件的链接/写入策略与准备时不同，没有提交')
    from . import incar_text
    final_tags = incar_text.parse(files['INCAR'].decode())[0]
    external_issue = incar_text.external_update_issue(final_tags)
    if external_issue:
        raise ValueError(external_issue)
    available = set(files) | {entry['target'] for entry in expected_plan.values()}
    for name, trigger in incar_text.conditional_files(final_tags).items():
        if name not in available:
            raise ValueError(f'{trigger} 需要 {name}，当前提交文件缺少该项，请重新选择来源并准备运行')
    dependency_commands = source_file_commands(source_snapshot, expected_plan) if source_snapshot else ''
    paths = attempt_path(record)
    root_expr = remote_paths.shell_path(paths['root'])
    destination = remote_paths.shell_path(paths['shell'])
    parent = shlex.quote(str(PurePosixPath(record['remote_path_absolute']).parent))
    expected = shlex.quote(record['remote_workspace_root_abs'])
    project_guard=project_directory_guard(record)
    if scheduler=='custom':
        from .custom_commands import start_command
        submit_command=start_command(record,key,record['script'])
    else:
        submit_command=batch_scheduler.submit_command(scheduler,job_script)
    command=f'''set -e
printf 'FPILOT_SUBMIT_PHASE=WORKSPACE\\n'
root={root_expr}
{remote_paths.workspace_dispatch_guard(paths['root'],record['remote_workspace_root_abs'])}
printf 'FPILOT_SUBMIT_PHASE=PROJECT\\n'
{project_guard} 
dest={destination}
parent={parent}
printf 'FPILOT_SUBMIT_PHASE=DIRECTORY\\n'
mkdir -p "$parent"
mkdir "$dest"
printf 'FPILOT_SUBMIT_PHASE=INPUTS\\n'
tar -xf - -C "$dest"
cd "$dest"
sha256sum -c input-manifest.sha256
{dependency_commands}test -s POSCAR
mkdir .submit-once
printf 'FPILOT_SUBMIT_PHASE=SCHEDULER\\n'
{submit_command} > .job-id
printf 'FPILOT_JOB_ID='
cat .job-id
'''
    if scheduler=='custom':
        command=command.replace(' > .job-id',' > _fpilot/command-start.json').replace("printf 'FPILOT_JOB_ID='\ncat .job-id",'cat _fpilot/command-start.json')
    if direct:
        command=(fast_dispatch.stage_receipt_prefix()
                 + command.replace('mkdir "$dest"', 'mkdir "$dest"\nfpilot_created=1')
                 .replace('printf \'FPILOT_SUBMIT_PHASE=SCHEDULER', 'fpilot_submitting=1\nprintf \'FPILOT_SUBMIT_PHASE=SCHEDULER')
                 .replace('cat _fpilot/command-start.json','printf "FPILOT_DIRECT_START="\ncat _fpilot/command-start.json'))
    if fast:
        command=fast_dispatch.prefix(record)+command.replace('mkdir "$dest"','mkdir "$dest"\nfpilot_created=1').replace(submit_command+' > .job-id','fpilot_submitting=1\n'+submit_command+' > .job-id')
    payload=stream.getvalue()
    with closing(db()) as c:
        c.execute('BEGIN IMMEDIATE')
        current=c.execute('SELECT state FROM attempts WHERE id=?',(key,)).fetchone()
        if not current or current[0]!='PREPARED':c.rollback();return get(key)
        recycle.assert_available('attempts',key,record)
        from .structure_batch_runs import check_dispatch
        check_dispatch(c,record,control.ACTIVE)
        if record.get('auto_grant_id'):
            from .auto_recovery import dispatch_gate
            dispatch_gate(c,record)
        control.enforce_limits(c,record)
        branch_bindings.reserve(c,record)
        changed=c.execute('UPDATE attempts SET state=? WHERE id=? AND state=?',('DISPATCHING',key,'PREPARED')).rowcount
        if not changed:c.rollback();return get(key)
        fast_dispatch.clear_previous_dispatch(record)
        dispatch_timeout=900 if any(item['mode']=='reflink-or-copy' for item in record.get('source_file_plan',{}).values()) else 180
        record.update(state='DISPATCHING',dispatch_started_at=now(),final_probe_id=fresh['id'],dispatch_timeout_seconds=dispatch_timeout)
        if direct:
            record['command_run_id'] = key
        control.journal(c,key,'DISPATCHING',{'node':record['node'],'cores':record['profile'].get('ppn',record['profile'].get('ntasks'))})
        c.execute('UPDATE attempts SET body=? WHERE id=?',(json.dumps(record,ensure_ascii=False),key));c.commit()
    try:
        receipt=ssh(record['config']['alias'],command,payload,timeout=dispatch_timeout)
        if (fast or direct or receipt.get('transport_state')=='NOT_SENT') and fast_dispatch.known_not_submitted(record,receipt):return get(key)
        if scheduler=='custom':
            from .custom_commands import dispatch_result
            return dispatch_result(record,receipt)
        identity=batch_scheduler.job_identity(scheduler,receipt['stdout'])
        record.update(dispatch_receipt=receipt,state='SUBMITTED' if identity and receipt['exit_code']==0 else 'UNKNOWN',updated_at=now())
        record.update({'job_id':None,**identity})
        fast_dispatch.tracking_note(record)
        save(record)
        result=refresh(key) if record['job_id'] and not fast else record
        # The single local worker owns subsequent checks; a second per-attempt
        # watcher would duplicate every remote status query.
        return get(key)
    except BaseException:
        record['state']='UNKNOWN';fast_dispatch.tracking_note(record);save(record);raise


def assert_recovery_target(record):
    saved=record.get('settings_snapshot') or {}
    if saved.get('connection'):
        from .site_registration import connection_identity
        from .project_sync import continuation_connection
        if not continuation_connection(saved['connection'],connection_identity(record['config']['alias']),record['config']['alias']):
            raise ValueError('实际 SSH 连接目标已改变；请恢复原服务器连接后核查原作业，不会重投')


def file_status_command(record,path,command,names):
    """Cache only file evidence; scheduler history must remain outside this block."""
    cached=record.get('status_file_snapshot') or {}
    stamp="stat -c '%n|%d|%i|%s|%y|%z' -- "+' '.join(map(shlex.quote,names))+" 2>/dev/null || true"
    return ('cd '+path+' || exit 3\nfile_stamp=$('+stamp+')\n'
            +'printf "FPILOT_FILE_EVIDENCE_BEGIN\\n"\n'
            +'if test "$file_stamp" = '+shlex.quote(cached.get('stamp','!unobserved'))+'; then\n'
            +'printf %s '+shlex.quote(cached.get('output',''))+'\nelse\n'+command+'\nfi\n'
            +'test "$file_stamp" = "$('+stamp+')" || { printf "FPILOT_FILES_CHANGED\\n"; exit 42; }\n'
            +'printf "FPILOT_FILE_EVIDENCE_END\\nFPILOT_FILE_STAMP="\nprintf %s "$file_stamp" | base64 | tr -d "\\n"\nprintf "\\n"\n')


def remember_file_status(record,receipt):
    files=re.search(r'FPILOT_FILE_EVIDENCE_BEGIN\n(.*?)FPILOT_FILE_EVIDENCE_END\nFPILOT_FILE_STAMP=([^\n]*)',receipt.get('stdout',''),re.S)
    if files:record['status_file_snapshot']={'output':files.group(1),'stamp':base64.b64decode(files.group(2)).decode()}


def vasp_file_evidence_command():
    return '''if test -f OUTCAR; then
  if test -s .exit-status && ! grep -qx 0 .exit-status && grep -Fq 'ZBRENT: fatal error' OUTCAR; then
    echo 'FPILOT_FATAL=ZBRENT: fatal error'
  fi
  printf 'FPILOT_TIMING='; grep -c 'General timing and accounting informations' OUTCAR || true
  printf 'FPILOT_EDIFF='; grep -c 'aborting loop because EDIFF is reached' OUTCAR || true
  printf 'FPILOT_IONIC='; awk '/Iteration[[:space:]]+[0-9]+[[:space:]]*\\([[:space:]]*[0-9]+[[:space:]]*\\)/{converged=0} /reached required accuracy/{converged=1} END{print converged+0}' OUTCAR
fi
if test -f vasp.out; then
  printf 'FPILOT_MPI_SINGLETON='; grep -c 'PMI server not found' vasp.out || true
fi
if test -f INCAR && test -f OSZICAR; then
  printf 'FPILOT_IONIC_STEP='; awk '/^[[:space:]]*[0-9]+[[:space:]]+F=/{n=$1} END{print n+0}' OSZICAR
  ediff=$(awk 'BEGIN{IGNORECASE=1} /^[[:space:]]*EDIFF[[:space:]]*=/{gsub(/[!#].*/,"",$0); split($0,a,"="); gsub(/[[:space:]]/,"",a[2]); value=a[2]} END{print value}' INCAR)
  last=$(awk '/^[[:space:]]*(DAV|RMM):/{step=$2; de=$4; deps=$5} END{if(step!="") print step"|"de"|"deps}' OSZICAR)
  if test -n "$ediff" && test -n "$last"; then
    printf 'FPILOT_EDIFF_NUMERIC=%s|%s\n' "$ediff" "$last"
  fi
fi
'''


def vasp_file_evidence(out):
    def count(field):
        match = re.search(r'^FPILOT_' + field + r'=(\d+)', out, re.M)
        return int(match.group(1)) if match else None

    timing = count('TIMING') or 0
    singleton = count('MPI_SINGLETON') or 0
    ionic = count('IONIC')
    return {'vasp_timing': timing > 0, 'timing_count': timing,
            'mpi_singleton_count': singleton, 'output_sanity': timing == 1 and singleton == 0,
            **electronic_evidence(out), 'ionic_converged': ionic == 1 if ionic is not None else None,
            'last_ionic_step': count('IONIC_STEP')}


def trackable_vasp(record):
    return (record.get('kind') in (None, 'vasp') and record['state'] in
            ('DISPATCHING','SUBMITTED','QUEUED','RUNNING','HELD','EXITING','UNKNOWN')
            and record.get('path_schema') == 'fpilot.remote-attempt-path'
            and scheduler_name(record) in ('pbs','slurm')
            and record.get('cancellation', {}).get('state') not in ('IN_FLIGHT','ACCEPTED','UNKNOWN','RETRYABLE')
            and not recycle.inactive('attempts',record['id'],record))


def refresh(key, poll_receipt=None, automatic=False, *, tracking_only=False):
    record=get(key)
    if record.get('path_schema')=='fpilot.external-vasp.v1':return record
    if tracking_only:
        if not trackable_vasp(record):return record
        assert_recovery_target(record)
    if not automatic and recycle.inactive('attempts',key,record):return record
    if record.get('cancellation', {}).get('state') in ('IN_FLIGHT', 'ACCEPTED', 'UNKNOWN', 'RETRYABLE'):
        from .execution_cancel import recover
        recover(record['project_id'], key)
        return get(key)
    if record.get('kind')=='program' and scheduler_name(record)!='custom':
        from .program_batch import refresh as refresh_program
        return refresh_program(record,poll_receipt)
    if scheduler_name(record)=='custom':
        from .custom_commands import refresh as refresh_command
        return record if record['state']=='PREPARED' else refresh_command(key)
    if record['state'] == 'CANCELLED': return record
    if poll_receipt is not None and record['state'] in ('SUBMITTED','QUEUED','RUNNING','HELD','EXITING','UNKNOWN'):
        from .remote_monitor import active_state
        if poll_receipt.get('exit_code') in (None,255):
            previous=record.get('updated_at')
            record.update(tracking_error=poll_receipt.get('stderr') or 'SSH 连接未完成',tracking_checked_at=now(),updated_at=now())
            return save(record,expected_updated_at=previous)
        observed=active_state(record,poll_receipt)
        if observed and observed!='EXITING':
            previous=record.get('updated_at')
            evidence=dict(record.get('evidence') or {});evidence['scheduler']=scheduler_name(record)
            evidence['scheduler_state']={'QUEUED':'Q','RUNNING':'R','HELD':'H'}.get(observed,observed) if scheduler_name(record)=='pbs' else {'QUEUED':'PENDING','RUNNING':'RUNNING','HELD':'SUSPENDED'}.get(observed,observed)
            record.update(state=observed,updated_at=now(),status_receipt=poll_receipt,evidence=evidence,
                          tracking_error='',tracking_checked_at=now(),state_checked_at=now())
            return save(record,expected_updated_at=previous)
    if automatic and not tracking_only and record.get('automatic_audit_paused'):return record
    if not automatic:record.pop('automatic_audit_paused',None)
    if automatic and record['state']=='UNKNOWN' and not record.get('job_id'):
        previous=record.get('updated_at');assert_recovery_target(record)
        path=remote_paths.shell_path(attempt_path(record)['shell'])
        receipt=ssh(record['config']['alias'],'cd '+path+' || exit 3\nif test -s .job-id; then head -c 256 .job-id; fi',timeout=15,mutating=False)
        identity=batch_scheduler.job_identity(scheduler_name(record),'FPILOT_JOB_ID='+receipt.get('stdout','').strip())
        if receipt.get('exit_code') is None:record['automatic_audit_paused']=True
        if receipt.get('exit_code')==0:record.update(identity)
        record.update(tracking_checked_at=now(),updated_at=now(),
                      tracking_error=receipt.get('stderr') or ('' if record.get('job_id') else '尚未取得 job ID；保留 UNKNOWN，可手动核对原目录'))
        return save(record,expected_updated_at=previous)
    if record.get('kind') in ('wannier90', 'wannier90-plot'):
        from . import wannier_execution
        result=wannier_execution.refresh(key,automatic=automatic)
        if automatic and result.get('tracking_error') and not result.get('automatic_audit_paused'):
            result['automatic_audit_paused']=True;return save(result)
        return result
    if record['state'] in ('PREPARED','FAILED'):return record
    if record['state']=='COMPLETED':
        terminal={'pbs':'C','slurm':'COMPLETED'}[scheduler_name(record)]
        observed=(record.get('evidence') or {}).get('scheduler_state')
        # Older immutable terminal records did not always persist scheduler
        # state; preserve them rather than attempting a new remote read.
        if observed is None or observed == terminal:
            return record
    expected_updated_at=record.get('updated_at')
    assert_recovery_target(record)
    paths = attempt_path(record)
    path = remote_paths.shell_path(paths['shell'])
    command=f'''if ! test -d {path}; then printf 'FPILOT_ATTEMPT_MISSING=1\\n'; exit 3; fi
cd {path} || exit 3
if test -s .job-id; then printf 'FPILOT_JOB_ID='; cat .job-id; fi
if test -s .exit-status; then printf 'FPILOT_EXIT='; cat .exit-status; fi
''' + vasp_file_evidence_command()
    # Reuse file evidence while metadata is unchanged, but still query terminal scheduler receipts.
    if automatic:
        command=file_status_command(record,path,command,['OUTCAR','OSZICAR','INCAR','vasp.out','.exit-status','.job-id'])
    scheduler=scheduler_name(record)
    command+=batch_scheduler.query(scheduler,record)
    receipt=ssh(record['config']['alias'],command,timeout=30,**({'mutating':False} if tracking_only else {}))
    if receipt.get('exit_code') in (None,255):
        record.update(tracking_error=receipt.get('stderr') or 'SSH 连接未完成',tracking_checked_at=now(),updated_at=now(),automatic_audit_paused=not bool(record.get('job_id')))
        return save(record,expected_updated_at=expected_updated_at)
    if 'FPILOT_FILES_CHANGED' in receipt.get('stdout',''):
        record.update(tracking_error='结果在核查期间变化；保留原状态与证据',tracking_checked_at=now(),updated_at=now())
        return save(record,expected_updated_at=expected_updated_at)
    if automatic:
        remember_file_status(record,receipt)
    if not record.get('job_id'):record.update(batch_scheduler.job_identity(scheduler,receipt['stdout']))
    out=receipt['stdout'];exit_match=re.search(r'^FPILOT_EXIT=(\d+)\s*$',out,re.M)
    state,terminal,scheduler_evidence=batch_scheduler.observation(scheduler,out)
    file_evidence=vasp_file_evidence(out)
    program_ok=file_evidence['vasp_timing'] and file_evidence['output_sanity']
    if exit_match and (exit_match[1]!='0' or not program_ok):
        state='FAILED'
    elif state!='FAILED':
        if terminal and program_ok:state='COMPLETED'
        elif exit_match:state='EXITING'
    record.update(state=state,status_receipt=receipt,updated_at=now(),state_checked_at=now(),tracking_error='',
                  evidence={'wrapper_exit':int(exit_match.group(1)) if exit_match else None,**file_evidence,
                            **scheduler_evidence,
                            'scientific_validation':'NOT_PERFORMED'})
    from .fast_dispatch import tracking_note
    tracking_note(record)
    result=save(record,expected_updated_at=expected_updated_at)
    if result['state']=='FAILED' and not tracking_only:
        servers.invalidate_runtime(record['config'])
        from .execution_control import freeze_failure
        freeze_failure(key)
    return result


def retry(key,probe_id,node,cores=None,reason=''):
    from .task_recovery import prepare_legacy_retry
    return prepare_legacy_retry(key,probe_id,node,cores,reason)

from .fast_prepare import batched as _batched_prepare
prepare = _batched_prepare(prepare, 'vasp')
