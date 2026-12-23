"""Read-only historical calculations. An observation is never a dispatch bundle."""
import base64
import hashlib
import json
import math
import re
import shlex
import uuid
from contextlib import closing
from pathlib import Path

from . import remote_paths, remote_transport, servers, site_registration

SCHEMA = 'fpilot.external-vasp.v1'


def external(record):
    return record.get('path_schema') == SCHEMA


def _identity(alias):
    if alias not in servers.load_registry()['hosts']:
        raise ValueError('请选择已登记的服务器')
    return site_registration.connection_identity(alias)


def _read(alias, path, *, metadata=False):
    from . import execution as ex
    if not path or '..' in path.split('/') or path.startswith('//'):
        raise ValueError('请填写单个计算目录的绝对路径')
    path = remote_paths.normalize_workspace_root(path)
    if path in ('/', '$HOME'):
        raise ValueError('请选择具体计算子目录')
    code = Path(__file__).with_name('external_vasp_reader.py').read_text()
    command = ('set -e\n' + shlex.quote(remote_transport._interpreter(alias)) +
               ' -I -B -S -c ' + shlex.quote(code) + ' ' + remote_paths.shell_path(path)
               + (' metadata' if metadata else ''))
    receipt = ex.ssh(alias, command, timeout=180, stdout_limit=6*1024*1024, mutating=False)
    if receipt.get('exit_code') != 0:
        raise ValueError('服务器读取失败，请检查连接、远程 Python 和目录读取权限')
    try:
        info = json.loads(receipt['stdout'])
    except (ValueError, KeyError):
        raise ValueError('未取得完整的目录核验结果，请检查远端 Python 环境') from None
    if info.get('error'):
        raise ValueError(info['error'])
    if path.startswith('/') and info['root'] != path:
        raise ValueError('核验目录不匹配')
    return info


def _file(key):
    from . import execution as ex
    if not re.fullmatch('[a-f0-9]{64}', key):
        raise ValueError('外部算例索引无效')
    return ex.ROOT/'external-inputs'/(key+'.json')


def observation(record):
    key = record['bundle_id']
    try:
        raw = _file(key).read_bytes()
    except OSError:
        raise ValueError('本机缺少外部算例核验记录，请重新登记') from None
    if hashlib.sha256(raw).hexdigest() != key:
        raise ValueError('外部算例核验记录已损坏')
    value = json.loads(raw)
    if (not external(record) or value['project_id'] != record['project_id'] or
            value['node_id'] != record['node_id'] or value['alias'] != record['config']['alias']
            or value['root'] != record['remote_path_absolute']):
        raise ValueError('外部算例身份不一致，请重新登记')
    return value


def verify(record):
    info = observation(record)
    if info['connection'] != _identity(info['alias']):
        raise ValueError('来源服务器连接目标已变更，请重新核验')
    current = _read(info['alias'], info['root'], metadata=True)
    if info['files'] != current['files']:
        raise ValueError('外部计算目录已变化，请在节点中重新核验并选择新记录')
    return info['root']


def _decode(info):
    return {k: base64.b64decode(v, validate=True) for k, v in info['data'].items()}


def _parsed_incar(raw):
    # VASPKIT-style prose can include semicolons. Keep the original bytes in
    # the observation and file preview. Only normalize the parsing copy.
    text = raw.decode()
    return re.sub(r'(?m)(?<=\S)[ \t]+\([A-Za-z\u4e00-\u9fff][^\r\n]*\)[ \t]*(?=$|[!#;])', '', text).encode()


def actual_inputs(record):
    info = observation(record)
    manifest = {k: info[k] for k in ('project_id', 'node_id', 'stage', 'geometry_sha256', 'species')}
    manifest['files'] = {k: {'sha256': v, 'size_bytes': info['files'][k]['size']}
                         for k, v in info['hashes'].items() if k in ('POSCAR','INCAR','POTCAR','KPOINTS')}
    files = _decode(info)
    files['INCAR'] = _parsed_incar(files['INCAR'])
    return manifest, files


def _validate(info, stage):
    from . import execution as ex, source_contracts as sources, incar_text
    from .structure_edit import geometry_hash
    files = _decode(info)
    try:
        geometry = sources.structure_geometry(files['POSCAR'])
        incar = _parsed_incar(files['INCAR']).decode()
        tags = incar_text.parse(incar)[0]
        nsw = int(sources.tag(incar, 'NSW') or 0)
        icharg = int(sources.tag(incar, 'ICHARG') or 2)
    except (ValueError, IndexError, KeyError, TypeError, ArithmeticError):
        raise ValueError('无法解析 POSCAR 或 INCAR，请检查原始输入') from None
    if not tags:
        raise ValueError('INCAR 没有可识别的参数')
    if (stage == 'relax') != (nsw > 0) or (stage == 'scf' and icharg >= 10):
        raise ValueError('INCAR 的 NSW 或 ICHARG 与目标节点类型不符，请选择匹配的节点')
    actual = info['output_tags']
    if 'NIONS' in actual and int(actual['NIONS']) != len(geometry['atoms']):
        raise ValueError('OUTCAR 原子数与 POSCAR 不一致，请检查是否混放了不同计算')
    for name in ('ISPIN','NSW','ICHARG','ENCUT','EDIFF'):
        if name in actual and name in tags:
            a, b = (float(v.upper().replace('D','E')) for v in (actual[name], tags[name]))
            if not math.isclose(a, b, rel_tol=1e-4):
                if name == 'EDIFF':
                    info['ediff_difference'] = f'当前 INCAR 的 EDIFF 为 {b:g} eV，按 OUTCAR 实际值 {a:g} eV 判断电子收敛'
                else:
                    raise ValueError('OUTCAR 与 INCAR 的 '+name+' 不一致，请核对历史输入')
    if not info['timing'] and 'TOTEN' not in info['summary']:
        raise ValueError('OUTCAR 缺少可识别的 VASP 能量或结束标记')
    info.update(geometry_sha256=geometry_hash(geometry), species=files['POSCAR'].decode().splitlines()[5].split())
    out = ('FPILOT_TIMING=%d\nFPILOT_MPI_SINGLETON=%d\nFPILOT_IONIC=%d\nFPILOT_IONIC_STEP=%d\n'
           % (info['timing'], info['singleton'], info['ionic'], info['ion_step']))
    threshold = actual.get('EDIFF') or tags.get('EDIFF')
    if info['numeric'] and threshold:
        fields = [threshold, *info['numeric']]
        if all(re.fullmatch(r'[-+.0-9EDed]+', x) for x in fields):
            out += 'FPILOT_EDIFF_NUMERIC=' + '|'.join(x.upper().replace('D','E') for x in fields)
    evidence = ex.vasp_file_evidence(out)
    if not evidence['ediff_source']:
        evidence['ediff_reached'] = None
    return dict(evidence, scheduler_state=None, scientific_validation='NOT_PERFORMED')


def register(project, node_id, alias, path):
    from . import execution as ex, inputs, project_sync, recycle, scan_results, storage
    storage.validate_workspace({'activeId':project.get('id'), 'projects':[project]})
    pid = project['id']
    node = next((n['data'] for n in project['nodes'] if n['id'] == node_id), {})
    stage = node.get('kind')
    if stage not in ('scf','relax','bands','dos','vasp-wannier') or node.get('executionMode') != 'vasp':
        raise ValueError('请选择单个 VASP 计算节点')
    if not project_sync.locally_executable(pid):
        raise ValueError('只读项目不能登记历史计算')
    connection = _identity(alias)
    info = _read(alias, path.strip())
    info.update(alias=alias, connection=connection, project_id=pid, node_id=node_id, stage=stage)
    evidence = _validate(info, stage)
    raw = json.dumps(info, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    digest = hashlib.sha256(raw).hexdigest()
    now = ex.now()
    record = dict(id=uuid.uuid4().hex, kind='vasp', project_id=pid, node_id=node_id,
                  stage_slug=node['stageSlug'], config={'alias':alias}, bundle_id=digest,
                  state='COMPLETED' if evidence['output_sanity'] else 'IMPORTED', evidence=evidence,
                  path_schema=SCHEMA, remote_path_absolute=info['root'], created_at=now, updated_at=now)
    warnings = [info['ediff_difference']] if info.get('ediff_difference') else []
    if not info['files'].get('POTCAR',{}).get('size'):
        warnings.append('缺少 POTCAR，无法比较赝势')
    if stage == 'scf' and not info['files'].get('CHGCAR',{}).get('size'):
        warnings.append('缺少 CHGCAR，不能提供固定电荷密度')
    if stage == 'relax' and not info['files'].get('CONTCAR',{}).get('size'):
        warnings.append('缺少 CONTCAR，不能继承优化后的结构')
    if not info['numeric']:
        warnings.append('没有可核对的 OSZICAR 末步电子迭代')
    record['external_warnings'] = warnings
    with closing(ex.db()) as db:
        db.execute('BEGIN IMMEDIATE')
        matches = db.execute('SELECT body FROM attempts WHERE instr(body, ?) > 0', (digest,))
        existing = next((row for row in (ex.read_record(body) for body, in matches)
                         if external(row) and row.get('bundle_id') == digest), None)
        if existing:
            record = existing
        if recycle.inactive('attempts',record['id'],record) or not project_sync.locally_executable(pid):
            raise ValueError('记录或所属节点已回收或只读，请先恢复')
        inputs.put_file(_file(digest), raw)
        if not existing:
            db.execute('INSERT INTO attempts VALUES(?,?,?)', (record['id'], record['state'], json.dumps(record,ensure_ascii=False)))
        db.commit()
    scan_results.compare(pid, [record['id']])
    return {'id':record['id'], 'duplicate':bool(existing), 'state':record['state'], 'evidence':record['evidence']}
