from .calculation_nodes import kind as calculation_kind, owner as attempt_owner, case_info, validate_case
"""One role-based VASP source policy for drafts, frozen inputs and chains."""
import base64
import copy
import hashlib
import json
import math
import re

from . import source_files, external_vasp

MODES = ('new', 'self', 'upstream', 'manual')
FIXED = ('bands', 'dos', 'vasp-wannier')
MODEL_TAGS = ('GGA', 'METAGGA', 'LHFCALC', 'AEXX', 'HFSCREEN', 'ISPIN', 'LDAU',
              'LDAUTYPE', 'LDAUL', 'LDAUU', 'LDAUJ', 'LMAXMIX', 'ENCUT', 'PREC',
              'LSORBIT', 'LNONCOLLINEAR', 'SAXIS', 'GGA_COMPAT', 'MAGMOM')


def tag(raw, name):
    from .incar_text import parse, semantic, BOOLS
    text = raw.decode() if isinstance(raw, bytes) else raw
    value = parse(text)[0].get(name.upper())
    if value is not None and name.upper() in BOOLS and value.strip().upper() not in ('TRUE','.TRUE.','T','FALSE','.FALSE.','F'):
        resolved = semantic(name.upper(),value)
        if resolved in ('true','false'): value = '.TRUE.' if resolved == 'true' else '.FALSE.'
    return ' '.join(value.upper().split()) if value is not None else None


def enabled(value):
    return str(value).upper() in ('TRUE', '.TRUE.', 'T')


def validate_pead(incar, ranks=None, gpu=False):
    if not enabled(tag(incar, 'LCALCPOL')):
        return
    ncore, npar, kpar = tag(incar, 'NCORE'), tag(incar, 'NPAR'), tag(incar, 'KPAR') or '1'
    try:
        if ncore and int(ncore) != 1 and not gpu:
            raise ValueError('LCALCPOL 的 PEAD 例程要求有效 NCORE=1；请在物理参数中修改 NCORE 并重新冻结，原输入保留')
        if npar and ncore:
            raise ValueError('LCALCPOL 不能同时指定 NPAR 和 NCORE；请在物理参数中修改并重新冻结')
        if npar and ranks is not None:
            if not isinstance(ranks, int) or ranks < 1 or ranks % int(kpar) or int(npar) != ranks // int(kpar):
                raise ValueError('LCALCPOL 的 NPAR 必须等于本次 MPI/KPAR 组的核数以得到 NCORE=1；请修改 NPAR 或提交资源并重新预览')
    except (TypeError, ZeroDivisionError):
        raise ValueError('LCALCPOL 并行配置不可解析；请核对 NCORE、NPAR、KPAR 和 MPI 核数')


def wave_start(stage, values, continuing=False):
    value = values.get('ISIF', '2') if isinstance(values, dict) else tag(values, 'ISIF') or '2'
    return 2 if continuing and stage == 'relax' and str(value) in ('3', '4', '5', '6', '7', '8') else 1


def draft(project, node_id):
    nodes = {n['id']: n for n in project['nodes']}
    parent = next((e['source'] for e in project['edges'] if e['target'] == node_id), None)
    parent_stage = calculation_kind(nodes[parent], project) if parent else None
    value = {'mode': 'upstream' if parent_stage and parent_stage != 'structure' else 'new',
             'purpose': 'charge', 'files': 'charge', **(nodes[node_id]['data'].get('sourceDraft') or {})}
    if value['mode'] not in MODES or value['purpose'] not in ('charge', 'continue') or value['files'] not in ('structure', 'charge', 'wave', 'both'):
        raise ValueError('计算来源配置无效')
    if any(key in value and type(value[key]) is not bool for key in ('read_charge','inherit_structure')):
        raise ValueError('电子初值选择无效')
    value.setdefault('read_charge', parent_stage == 'scf')
    return value, parent


def plan(project, node_id, values=None):
    nodes = {n['id']: n for n in project['nodes']}
    stage = calculation_kind(nodes[node_id], project)
    value, parent = draft(project, node_id)
    parent_stage = calculation_kind(nodes[parent], project) if parent else None
    mode = value['mode']
    upstream = mode in ('new', 'upstream') and parent_stage not in (None, 'structure')
    if mode == 'upstream' and parent_stage in (None, 'structure'):
        raise ValueError('上游依赖需要连接 relax 或 SCF；结构节点使用新计算')
    if stage in FIXED and (mode != 'upstream' or parent_stage != 'scf'):
        raise ValueError('本阶段需要连接 SCF 节点并选择上游来源')
    if upstream and parent_stage not in ('relax', 'scf'):
        raise ValueError('VASP 来源须为结构、relax 或 SCF')
    if value['purpose'] == 'continue' and stage != 'relax':
        raise ValueError('继续未完成优化仅适用于 relax')
    structure = ('CONTCAR' if parent_stage == 'relax' else 'POSCAR') if upstream else (
        'CONTCAR' if value['purpose'] == 'continue' else 'POSCAR' if mode == 'self' else None)
    if not value.get('inherit_structure', structure is not None):
        structure = None
    elif not structure and mode == 'manual':
        structure = 'POSCAR'
    # Older drafts used read_charge in addition to files and always read
    # CHGCAR on fixed-density stages. Checkbox drafts state each role explicitly.
    charge = value['files'] in ('charge', 'both') and mode != 'new'
    if 'inherit_structure' not in value:
        charge = stage in FIXED or (charge and (not upstream or value['read_charge'] or value['files']=='both'))
    wave = mode != 'new' and value['files'] in ('wave','both')
    required = ([structure] if structure else []) + (['CHGCAR'] if charge else []) + (['WAVECAR'] if wave else [])
    initial = {'ISTART': wave_start(stage, values or {}, value['purpose'] == 'continue') if wave else 0,
               'ICHARG': 11 if stage in FIXED and charge else 1 if charge else 0 if wave else 2}
    upstream = upstream and bool(required)
    return {'schema': 'fpilot.source-plan.v2', 'mode': mode, 'purpose': value['purpose'],
            'files': value['files'], 'stage': stage, 'parent_id': parent if upstream else None,
            'parent_stage': parent_stage if upstream else None, 'structure_file': structure,
            'required_files': required, 'electronic_usage': 'fixed' if charge and stage in FIXED else 'initial' if charge else 'none',
            'initialization': initial, 'draft': value}


def structure_file(mode, purpose, stage='relax'):
    # Kept for older callers; new callers use the complete source plan.
    return 'CONTCAR' if purpose == 'continue' or mode == 'upstream' and stage == 'relax' else 'POSCAR' if mode in ('self', 'upstream') else None


def input_poscar_hash(record, manifest):
    actual = record.get('effective_input', {}).get('files', {}).get('POSCAR', {}).get('sha256')
    if actual:
        return actual
    for name, info in record.get('source_file_plan', {}).items():
        if info.get('target', 'POSCAR' if name == 'CONTCAR' else name) == 'POSCAR':
            return info.get('sha256')
    return manifest.get('files', {}).get('POSCAR', {}).get('sha256')


def actual_inputs(record):
    from . import execution as ex
    if external_vasp.external(record):
        return external_vasp.actual_inputs(record)
    manifest, files = ex.bundle(record['bundle_id'], allow_dependencies=True)
    if record.get('final_incar'):
        files['INCAR'] = record['final_incar'].encode()
    return manifest, files


def electronic(evidence):
    numbers = [evidence.get(k) for k in ('last_delta_e', 'last_delta_eps', 'ediff_value')]
    if any(x is not None for x in numbers):
        return all(type(x) in (float, int) and math.isfinite(x) for x in numbers) and numbers[2] > 0 and all(abs(x) <= numbers[2] for x in numbers[:2])
    # Old receipts without the numerical fields remain readable. A generic OUTCAR
    # marker is explicitly insufficient: it may belong to an earlier ionic step.
    return evidence.get('ediff_reached') is True and evidence.get('ediff_source') != 'OUTCAR_MARKER'


def convergence(record, stage, incar=None):
    evidence = record.get('evidence') or {}
    if record.get('state') != 'COMPLETED' or not evidence.get('vasp_timing') or evidence.get('wrapper_exit') not in (None, 0) or not evidence.get('output_sanity', True):
        return {'status': 'UNVERIFIED', 'reason': '程序未确认正常结束'}
    if incar is None:
        incar = actual_inputs(record)[1]['INCAR']
    try:
        nelm, nsw = int(tag(incar, 'NELM') or 60), int(tag(incar, 'NSW') or 0)
    except ValueError:
        return {'status': 'UNVERIFIED', 'reason': '步数上限不可解析'}
    elec = electronic(evidence)
    ionic = evidence.get('ionic_converged', evidence.get('ionic_accuracy')) if stage == 'relax' else None
    step, ion_step = evidence.get('last_electronic_step'), evidence.get('last_ionic_step')
    if elec and (stage != 'relax' or ionic is True):
        return {'status': 'CONVERGED', 'electronic': True, 'ionic': ionic, 'electronic_step': step, 'ionic_step': ion_step}
    exhausted = isinstance(step, int) and step >= nelm or stage == 'relax' and isinstance(ion_step, int) and ion_step >= nsw > 0
    return {'status': 'EXHAUSTED' if exhausted else 'UNVERIFIED',
            'reason': '达到 NELM/NSW，仍未收敛' if exhausted else '缺少最终电子或离子收敛证据',
            'electronic': elec, 'ionic': ionic, 'electronic_step': step, 'ionic_step': ion_step}


def scientific_warnings(record, mode, source_plan=None):
    reasons=eligible(record,mode,'charge',source_plan)
    return [r for r in reasons if r in SCIENTIFIC_REASONS]


SCIENTIFIC_REASONS={'程序尚未正常完成','缺少最终电子收敛证据','缺少离子收敛证据','请先确认本轮已终止，UNKNOWN 不能用作续算来源'}


def eligible(record, mode, purpose, source_plan=None):
    reasons = []
    from . import execution as ex, recycle
    from .execution_modes import has_execution_receipt
    imported = external_vasp.external(record)
    if recycle.inactive('attempts', record.get('id', ''), record) or not imported and (record.get('path_schema') != 'fpilot.remote-attempt-path' or not has_execution_receipt(record)):
        reasons.append('来源已回收或缺少实际运行记录')
    try:
        manifest, files = actual_inputs(record)
        project = manifest.get('project_id') if imported else ex.frozen_project(record['bundle_id']).get('id')
        if imported and record['state'] != 'COMPLETED':
            reasons.append('外部目录未确认正常结束，请重新核验')
        if manifest.get('node_id') != record.get('node_id') or project != record.get('project_id'):
            reasons.append('来源记录与实际冻结输入的项目或节点不同')
    except (ValueError, KeyError, OSError):
        return reasons + ['来源实际冻结输入不可读取']
    if mode == 'upstream':
        stage = manifest.get('stage')
        evidence = record.get('evidence') or {}
        if record.get('state') != 'COMPLETED' or not evidence.get('vasp_timing') or evidence.get('wrapper_exit') not in (None, 0) or not evidence.get('output_sanity', True):
            reasons.append('程序尚未正常完成')
        needs_electronic = stage == 'relax' or not source_plan or bool({'CHGCAR','WAVECAR'}.intersection(source_plan.get('required_files', ('CHGCAR',))))
        if needs_electronic and not electronic(evidence):
            reasons.append('缺少最终电子收敛证据')
        if stage == 'relax' and evidence.get('ionic_converged', evidence.get('ionic_accuracy')) is not True:
            reasons.append('缺少离子收敛证据')
    elif record.get('state') not in ('COMPLETED', 'FAILED'):
        reasons.append('请先确认本轮已终止，UNKNOWN 不能用作续算来源')
    choice = (source_plan or {}).get('draft') or {}
    if (choice.get('acknowledge_unverified') and record.get('state') in ('COMPLETED','FAILED')
            and choice.get('attempt_id', record.get('id')) == record.get('id')):
        reasons=[r for r in reasons if r not in SCIENTIFIC_REASONS]
    return reasons


def compatibility(source_plan, record, report):
    if source_plan['electronic_usage'] == 'none' and 'WAVECAR' not in source_plan['required_files']:
        return {'blockers': [], 'differences': [], 'warnings': []}
    manifest, old = actual_inputs(record)
    return review_inputs(source_plan, old, report, manifest)


def same_wave_sampling(old, new):
    from .restart_review import sampling
    previous = sampling(old)[0]
    return previous is not None and previous == sampling(new)[0]


def review_inputs(source_plan, old, report, manifest=None):
    from . import restart_review
    if not set(source_plan['required_files']).intersection(('CHGCAR','WAVECAR')):
        return {'blockers': [], 'differences': [], 'warnings': [], 'checks': []}
    try:
        review = restart_review.compare(source_plan, old, report)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return {'blockers': [], 'differences': [], 'warnings': ['输入尚不完整，续算兼容性待核对'], 'checks': []}
    expected = (report.get('potcar') or {}).get('sha256')
    previous = hashlib.sha256(old['POTCAR']).hexdigest() if old.get('POTCAR') else (manifest or {}).get('files',{}).get('POTCAR',{}).get('sha256')
    same = previous == expected if previous and expected else None
    review['checks'].append(dict(field='POTCAR', before='来源赝势', after='本次赝势',
                                 status='待核对' if same is None else '一致' if same else '有差异'))
    if same is False:
        review['differences'].append('POTCAR 与来源不同')
    structure = source_plan.get('structure_file')
    status = '冻结时核对' if structure else '使用当前结构'
    if not structure and old.get('POSCAR') and report['files'].get('POSCAR'):
        try:
            original = structure_geometry(old['POSCAR'])
            target = structure_geometry(report['files']['POSCAR'].encode())
            status = '几何一致' if compare_geometry(original, target) else '几何有差异'
            if status == '几何有差异':
                review['differences'].append('配置的 POSCAR 与来源几何不同，请核对电子初值')
        except (KeyError, TypeError, ValueError, IndexError):
            status = '原子顺序待核对'
    review['checks'].append(dict(field='结构', before=structure or '来源结构',
                                 after=structure or '当前 POSCAR', status=status))
    return review


def resolve(project, node_id, execution_scope=None, *, report=None):
    from . import execution as ex, branch_bindings, inputs, artifacts
    report = inputs.generate(project, node_id) if report is None else report
    policy = report.get('source_plan') or plan(project, node_id)
    value, parent = draft(project, node_id)
    binding = branch_bindings.inspect(project['id'], branch_bindings.scopes(project, execution_scope or node_id))
    candidates = []
    labels = {node['id']: node['data'].get('label') for node in project['nodes']}
    upstream = policy['parent_id'] is not None
    history_project = None if value['mode']=='manual' else project['id']
    for rec in (ex.history(history_project, limit=10000) if policy['required_files'] else ()):
        if upstream and (rec.get('project_id') != project['id'] or attempt_owner(rec) != parent):
            continue
        if value['mode'] == 'self' and (rec.get('project_id') != project['id'] or attempt_owner(rec) != node_id):
            continue
        reasons = eligible(rec, 'upstream' if upstream else value['mode'], value['purpose'], policy)
        if binding['alias'] and rec.get('config', {}).get('alias') != binding['alias']:
            reasons.append('来源服务器与本分支不同')
        checked = artifacts.cached_listing(rec)
        verification = 'VERIFIED' if checked else 'UNVERIFIED'
        if checked:
            known = {f['path'] for f in checked['files'] if f.get('size_bytes', 0) > 0}
            missing = set(policy['required_files']) - known
            if missing:
                reasons.append('缺少 ' + '、'.join(sorted(missing)))
                verification = 'MISSING'
        try:
            path = ex.attempt_path(rec)['shell']
        except (ValueError, KeyError):
            path = rec.get('remote_path_absolute', '')
        evidence = rec.get('evidence') or {}
        scientific = [r for r in reasons if r in SCIENTIFIC_REASONS]
        candidates.append({'id': rec['id'], 'external':external_vasp.external(rec), 'alias': rec.get('config', {}).get('alias'), 'node_id': rec.get('node_id'),
                           'state': rec['state'], 'job_id': rec.get('job_id'), 'created_at': rec.get('created_at', ''),
                           'eligible': not reasons, 'blockers': reasons, 'scientific_warnings':scientific,
                           'can_acknowledge': bool(reasons) and rec['state'] in ('COMPLETED','FAILED') and reasons==scientific,
                           'differences': [], 'warnings': [], 'structure_file': policy['structure_file'],
                           'node_label': labels.get(attempt_owner(rec)) if rec.get('project_id') == project['id'] else None,
                           'remote_path': path, 'electronic_converged': electronic(evidence),
                           'required_files': policy['required_files'], 'verification_status': verification,
                           'verified_at': checked.get('refreshed_at') if checked else None,
                           **case_info(rec), 'observed_files': [f for f in checked['files'] if f['path'] in ('CONTCAR','POSCAR','CHGCAR','WAVECAR')] if checked else []})
    candidates.sort(key=lambda c: (c['created_at'], c['id']), reverse=True)
    scan_parent = policy['parent_id'] and parent and next(n for n in project['nodes'] if n['id'] == parent)['data']['kind'] == 'scan'
    selected = value.get('attempt_id') or (None if scan_parent or value['mode']=='manual' else next((c['id'] for c in sorted(candidates, key=lambda c:c['external']) if c['eligible']), None))
    if not policy['required_files']:
        selected = None
    chosen = next((c for c in candidates if c['id'] == selected), None)
    if chosen:
        try:
            record = ex.get(selected)
            chosen.update({key: val for key, val in compatibility(policy, record, report).items() if key!='blockers'})
            if value.get('acknowledge_unverified'):
                chosen['scientific_warnings'] = scientific_warnings(record, 'upstream' if upstream else value['mode'], {**policy,'draft':{}})
        except (KeyError, OSError, ValueError):
            chosen['warnings'] = ['来源输入尚不能核对']
    blockers = ['没有可用来源：所选来源不属于当前节点或已经不可用，请重新选择'] if value.get('attempt_id') and not chosen else ['请选择具体迭代 case，不能自动选取最新结果'] if scan_parent and not selected else chosen['blockers'] if chosen else candidates[0]['blockers'] if candidates else ['没有可用来源，请完成相连上游或选择已终止的同节点运行'] if policy['required_files'] else []
    if not policy['required_files']:
        blockers = []
    elif value['mode']=='manual' and not selected:
        blockers = ['请指定一条历史计算记录']
    return {'draft': value, 'source_plan': policy, 'candidates': candidates, 'selected_attempt_id': selected,
            'blockers': blockers, 'binding': binding, 'parameter_source': report.get('parameter_source'), 'initialization': policy['initialization'], 'required_files': policy['required_files']}


def structure_geometry(raw):
    from .structures import parse_structure
    lines = raw.decode().splitlines()
    count = sum(map(int, lines[6].split()))
    start = 9 if lines[7].strip().lower().startswith('s') else 8
    if len(lines) < start + count:
        raise ValueError('来源结构文件头不完整')
    header = ('\n'.join(lines[:start+count])+'\n').encode()
    return parse_structure('POSCAR', 'poscar', base64.b64encode(header).decode())


def compare_geometry(a, b):
    import numpy as np
    if [x['element'] for x in a['atoms']] != [x['element'] for x in b['atoms']]:
        raise ValueError('来源结构的元素顺序或原子数量不同，不能复用电子文件')
    lattice = float(np.max(np.abs(np.array(a['lattice'])-b['lattice'])))
    delta = np.array([x['fractional'] for x in a['atoms']])-np.array([x['fractional'] for x in b['atoms']])
    delta -= np.rint(delta)
    return lattice <= 1e-6 and float(np.max(np.abs(delta))) <= 1e-6


def bind(policy, record, report, verification_mode):
    from . import execution as ex, artifacts
    mode = 'upstream' if policy['parent_id'] else policy['mode']
    reasons = eligible(record, mode, policy['purpose'], policy)
    if policy['parent_id'] and attempt_owner(record) != policy['parent_id']:
        raise ValueError('来源 attempt 与直接上游不符')
    if reasons:
        raise ValueError('来源不可用：'+'；'.join(reasons))
    old_manifest, old_files = actual_inputs(record)
    if policy['parent_id'] and (attempt_owner(record) != policy['parent_id'] or old_manifest.get('stage') != policy['parent_stage']):
        raise ValueError('来源 attempt 与直接上游不符')
    review = review_inputs(policy, old_files, report, old_manifest)
    review['warnings']+=scientific_warnings(record,mode,{**policy,'draft':{}})
    if review['blockers']:
        raise ValueError('来源不兼容：'+'；'.join(review['blockers']))
    review['warnings'].extend(review['differences'])
    path, alias = source_path(record), record['config']['alias']
    observed_files = source_files.snapshot(alias, path, policy['required_files'], ex.ssh, verification_mode)
    structure_name = policy['structure_file']
    if structure_name:
        observed = artifacts.preview(record['id'], structure_name, 'head', 262144, True)
        if observed.get('partial') or not observed.get('structure'):
            raise ValueError('来源 '+structure_name+' 不完整或不可解析')
        geometry = observed['structure']
        source_volume = geometry['volume']
        if geometry['source']['sha256'] != observed_files[structure_name]['sha256']:
            raise ValueError(structure_name+' 在审查期间发生变化')
        if structure_name == 'POSCAR' and input_poscar_hash(record, old_manifest) != observed_files['POSCAR']['sha256']:
            raise ValueError('来源实际 POSCAR 与该次运行保存的输入身份不符，请核对原任务；不会退回项目原始结构')
        configured = report['files'].get('POSCAR', report['files'].get('POSCAR.reference', ''))
        compare_geometry(geometry, structure_geometry(configured.encode()))  # checks ordered species
        raw = base64.b64decode(geometry['source']['base64'], validate=True)
        if hashlib.sha256(raw).hexdigest() != observed_files[structure_name]['sha256']:
            raise ValueError('来源结构原文与解析身份不符')
        geometry_scan = report.get('poscar_scan')
        if geometry_scan:
            from .scan_geometry import transform, validate_source
            validate_source(policy)
            if geometry_scan['baseline_sha256'] != hashlib.sha256(raw).hexdigest():
                raise ValueError('POSCAR 扫描的基准结构已变化，请重新预览')
            text, actual = transform(raw.decode(), geometry_scan['mode'], geometry_scan['value'])
            if actual['poscar_sha256'] != geometry_scan['poscar_sha256'] or text != configured:
                raise ValueError('POSCAR 扫描与实际缩放输入不同，请重新预览')
            raw = text.encode()
            geometry = structure_geometry(raw)
        if report.get('node_poscar'):
            raw = configured.encode()
            geometry = structure_geometry(raw)
        if report.get('selective_flags'):
            from . import node_constraints
            # Resolve against the source run's original input before following
            # its relaxed sites by row. Reject any unverified site mapping.
            original = old_files.get('POSCAR') or old_files.get('POSCAR.reference')
            if (not original or hashlib.sha256(original).hexdigest() != input_poscar_hash(record, old_manifest)
                    or not compare_geometry(structure_geometry(original), structure_geometry(configured.encode()))):
                raise ValueError('来源运行的原子坐标或顺序与节点约束基准不匹配，请重新核对结构。')
            raw = node_constraints.apply(raw.decode(), report['selective_flags']).encode()
            geometry = structure_geometry(raw)
        from .structure_edit import geometry_hash
        report['files'].pop('POSCAR.reference', None)
        report['files']['POSCAR'] = raw.decode()
        report['geometry_sha256'], report['source_sha256'] = geometry_hash(geometry), geometry['source']['sha256']
        if report.get('selective_flags') or report.get('node_poscar'):
            report['source_sha256'] = observed_files[structure_name]['sha256']
        report['structure_source'] = {'attempt_id': record['id'], 'job_id': record.get('job_id'), 'file': structure_name,
                                    'sha256': observed_files[structure_name]['sha256'],
                                    'volume_A3': source_volume,
                                    **({'scaled_poscar_sha256': geometry_scan['poscar_sha256']} if geometry_scan else {})}
    else:
        geometry = structure_geometry(report['files']['POSCAR'].encode())
        if 'WAVECAR' in observed_files or report['stage'] == 'bands':
            raw = old_files.get('POSCAR')
            # Planned upstream bundles can have a reference geometry only.
            if not raw or hashlib.sha256(raw).hexdigest() != input_poscar_hash(record, old_manifest):
                preview = artifacts.preview(record['id'], 'POSCAR', 'head', 262144, True)
                original = preview.get('structure')
                if preview.get('partial') or not original or original['source']['sha256'] != input_poscar_hash(record, old_manifest):
                    raise ValueError('无法核实来源实际 POSCAR 的原子顺序')
            else:
                original = structure_geometry(raw)
            if not compare_geometry(geometry, original):
                assert_no_permutation(geometry, original)
                if report['stage'] == 'bands' and report.get('band_path_source_attempt_id'):
                    raise ValueError('当前结构与能带路径所依据的 SCF 结构不同，请重新核对路径')
                review['warnings'].append('当前结构与来源 POSCAR 不同，请核对电子初值')
    if 'CHGCAR' in observed_files:
        header = source_files.structure_header(alias, path, 'CHGCAR', ex.ssh)
        charge_geometry = structure_geometry(header)
        same = compare_geometry(geometry, charge_geometry)
        if not same:
            assert_no_permutation(geometry, charge_geometry)
        if not same and policy['electronic_usage'] == 'fixed':
            review['warnings'].append('固定电荷 CHGCAR 与本次实际几何不同，建议按目标结构重新自洽')
        elif not same:
            review['warnings'].append('CHGCAR 与目标几何不同，将作为自洽初值外推')
    if report['stage'] == 'bands' and (structure_name or report.get('band_path_source_attempt_id')) and (
            report.get('band_path_source_attempt_id') != record['id'] or
            report.get('band_path_source_sha256') != input_poscar_hash(record, old_manifest)):
        raise ValueError('能带路径必须依据所选 SCF 实际结构生成')
    wave = None
    if 'WAVECAR' in observed_files:
        wave = source_files.wave_header(alias, path, ex.ssh)
        requested_bands = tag(report['files']['INCAR'], 'NBANDS')
        if requested_bands is not None:
            try: mismatch=int(requested_bands)!=wave['nbands']
            except ValueError: mismatch=True
            if mismatch:
                message='WAVECAR 实际 NBANDS 与本次不同；请核对完整输入'
                review['warnings'].append(message)
        if int(tag(old_files['INCAR'], 'ISPIN') or 1) != wave['spin_channels'] and not any(enabled(tag(old_files['INCAR'], k)) for k in ('LSORBIT', 'LNONCOLLINEAR')):
            raise ValueError('WAVECAR 自旋通道与来源实际输入不同')
        review['warnings'].append('WAVECAR 实际 k 点 '+str(wave['nkpoints'])+'、NBANDS '+str(wave['nbands'])+'；准备阶段继续核对 MPI 带并行')
    roles = {}
    for name, info in observed_files.items():
        role = {'POSCAR': 'structure', 'CONTCAR': 'structure', 'CHGCAR': 'charge', 'WAVECAR': 'wavefunction'}[name]
        roles[role] = {'attempt_id': record['id'], 'alias': alias, 'node_id': record['node_id'], 'file': name,
                       'source_path': path, 'metadata': info, 'source_bundle_id': record['bundle_id'],
                       **({'external': True} if external_vasp.external(record) else {}),
                       'differences': review['differences']}
        if role == 'structure' and (report.get('poscar_scan') or report.get('selective_flags') or report.get('node_poscar')):
            # The scaled POSCAR is already immutable in the bundle. Recheck its
            # original source at prepare/dispatch, but never copy it over POSCAR.
            roles[role]['usage'] = 'geometry-reference'
    return {'schema': 'fpilot.source-contract.v2', 'mode': policy['mode'], 'purpose': policy['purpose'],
            'files': policy['files'], 'structure': 'source' if structure_name else 'configured',
            'verification_mode': verification_mode, 'roles': roles, 'source_plan': policy,
            'initialization': policy['initialization'], 'warnings': list(dict.fromkeys(review['warnings'])),
            'checks': review['checks'], 'wavefunction_header': wave,
            **({'node_poscar': True} if report.get('node_poscar') else {}),
            **({'selective_flags': report['selective_flags']} if report.get('selective_flags') else {}),
            **({'poscar_scan': report['poscar_scan']} if report.get('poscar_scan') else {})}


def freeze(project, node_id, report, verification_mode, execution_scope=None, *, selection=None):
    from . import execution as ex, branch_bindings
    policy = report['source_plan']
    if not policy['required_files']:
        contract = {'schema': 'fpilot.source-contract.v2', 'mode': policy['mode'], 'purpose': policy['purpose'],
                    'files': policy['files'], 'structure': 'configured', 'verification_mode': verification_mode,
                    'roles': {}, 'source_plan': policy, 'initialization': policy['initialization']}
    else:
        if selection is None:
            selection = resolve(project, node_id, execution_scope, report=report)
        if selection['blockers']:
            raise ValueError('来源不可用：'+'；'.join(selection['blockers']))
        record = ex.get(selection['selected_attempt_id'])
        if policy['mode'] == 'self' and (record.get('project_id') != project['id'] or attempt_owner(record) != node_id):
            raise ValueError('同节点续算只能读取当前节点的历史运行')
        contract = bind(policy, record, report, verification_mode)
    branch_bindings.check(project, node_id, source_contract=contract, scope=execution_scope)
    return contract


def source_path(record):
    from . import execution as ex
    if external_vasp.external(record):
        return external_vasp.verify(record)
    return ex.attempt_path(record)['shell']


def verify_external_sources(contract):
    from . import execution as ex, recycle
    checked = {}
    for role in contract['roles'].values():
        if not role.get('external'):
            continue
        key = role['attempt_id']
        if key not in checked:
            record = ex.get(key)
            if recycle.inactive('attempts', key, record):
                raise ValueError('外部来源已回收，请重新选择')
            checked[key] = (external_vasp.verify(record), record['bundle_id'], record['config']['alias'])
        if checked[key] != (role['source_path'], role['source_bundle_id'], role['alias']):
            raise ValueError('外部来源身份不匹配，请重新核验')


def materialize(contract, alias):
    from . import execution as ex, recycle
    verify_external_sources(contract)
    files = {}
    for role in contract['roles'].values():
        record = ex.get(role['attempt_id'])
        if recycle.inactive('attempts', record['id'], record) or role['alias'] != alias or record.get('config', {}).get('alias') != alias:
            raise ValueError('冻结来源已回收或服务器不同，请返回计算配置重新审查')
        names = [r['file'] for r in contract['roles'].values()]
        policy = contract.get('source_plan') or {'electronic_usage': 'initial' if 'CHGCAR' in names else 'none'}
        reasons = eligible(record, 'upstream' if contract['mode'] in ('new', 'upstream') else contract['mode'], contract['purpose'], policy)
        if reasons:
            raise ValueError('冻结来源不可用：'+'；'.join(reasons))
        fresh = source_files.snapshot(alias, role['source_path'], [role['file']], ex.ssh, contract['verification_mode']).get(role['file'])
        if fresh != role['metadata']:
            raise ValueError('冻结来源文件已变化，请重新审查')
        files[role['file']] = {**fresh, 'source_path': role['source_path'],
                              **({'external': True} if external_vasp.external(record) else {}),
                              **({'usage': 'geometry-reference'} if role.get('usage') == 'geometry-reference' and (contract.get('poscar_scan') or contract.get('selective_flags') or contract.get('node_poscar')) and role['file'] in ('POSCAR', 'CONTCAR') else {})}
    if contract.get('wavefunction_header'):
        role = contract['roles']['wavefunction']
        if source_files.wave_header(alias, role['source_path'], ex.ssh) != contract['wavefunction_header']:
            raise ValueError('冻结 WAVECAR 实际头部已变化，请重新审查')
    if not files:
        return None
    first = next(iter(contract['roles'].values()))
    return {'schema': 'fpilot.role-source.v1', 'files': files, 'source_path': first['source_path'],
            'source_attempt_id': first['attempt_id'], 'mode': contract['mode']}


def draft_differences(project, node_id, bundle_id):
    from . import execution as ex, inputs
    manifest, files = ex.bundle(bundle_id, allow_dependencies=True)
    baseline = ex.frozen_project(bundle_id)
    if manifest['node_id'] != node_id or baseline['id'] != project['id']:
        raise ValueError('冻结输入不属于当前项目节点')
    report = inputs.generate(project, node_id)
    current = report.get('incar_tags', {})
    # Even invalid drafts must explain changes such as a PEAD conflict.
    if not current:
        node = next(n for n in project['nodes'] if n['id'] == node_id)
        current = {k: {'value': str(v)} for k, v in {**node['data'].get('parameters', {}).get('stageDefaults', {}),
                                                   **project.get('parameters', {}).get('shared', {}).get('values', {}),
                                                   **node['data'].get('parameters', {}).get('values', {})}.items() if v is not None}
    differences = []
    for name in sorted(set(current) | set(manifest.get('incar_tags', {}))):
        before = tag(files['INCAR'], name)
        generated = report.get('files', {}).get('INCAR')
        after = tag(generated, name) if generated else str(current[name]['value']).upper() if name in current else None
        booleans = {'TRUE': '.TRUE.', 'T': '.TRUE.', 'FALSE': '.FALSE.', 'F': '.FALSE.'}
        if booleans.get(before, before) != booleans.get(after, after):
            differences.append({'field': name, 'frozen': before, 'draft': after})
    frozen_policy = manifest.get('source_plan') or manifest.get('source_contract') or manifest.get('source_draft')
    def signature(policy):
        return {k: policy.get(k) for k in ('mode', 'purpose', 'parent_id', 'structure_file', 'required_files', 'electronic_usage', 'initialization', 'draft')} if policy else {}
    if signature(frozen_policy) != signature(report.get('source_plan')):
        def describe(policy):
            if not policy:
                return '未设置'
            draft = policy.get('draft') or {}
            files = '、'.join(policy.get('required_files') or []) or '配置的输入文件'
            source = draft.get('attempt_id') or policy.get('parent_id') or policy.get('mode', '')
            init = ' '.join(f'{k}={v}' for k,v in (policy.get('initialization') or {}).items())
            return ' · '.join(filter(None, [source, policy.get('purpose'), files, init]))
        before, after = describe(frozen_policy), describe(report.get('source_plan'))
        if before == after:
            before = json.dumps(signature(frozen_policy), ensure_ascii=False, sort_keys=True)
            after = json.dumps(signature(report.get('source_plan')), ensure_ascii=False, sort_keys=True)
        differences.append({'field':'来源与初始化', 'frozen':before, 'draft':after})
    generated = report.get('files') or {}
    def changed(field, old, new):
        differences.append({'field': field, 'frozen': old, 'draft': new})
    def mesh(raw, incar):
        if not raw:
            spacing = tag(incar, 'KSPACING') if incar else None
            return 'KSPACING = '+spacing+' Å⁻¹' if spacing else '尚未生成'
        lines = raw.splitlines()
        if len(lines) >= 4 and lines[1].strip() == '0':
            return ' · '.join(lines[2:5])
        return ' · '.join(lines[1:4])+f' · {len([line for line in lines[4:] if line.strip()])} 个端点'
    old_source = manifest.get('structure_source') or {}
    policy = report.get('source_plan') or {}
    if old_source.get('attempt_id') and policy.get('structure_file') and not report['errors']:
        selected = (policy.get('draft') or {}).get('attempt_id')
        if not selected:
            selected = resolve(project, node_id, report=report)['selected_attempt_id']
        if selected != old_source['attempt_id']:
            changed('上游结构来源', old_source.get('job_id') or old_source['attempt_id'], selected or '待选择')
    old_mesh = files.get('KPOINTS', b'').decode()
    new_mesh = generated.get('KPOINTS', '')
    if old_mesh != new_mesh:
        old, new = mesh(old_mesh, files['INCAR']), mesh(new_mesh, generated.get('INCAR'))
        if old == new:
            import itertools
            for i, (left, right) in enumerate(itertools.zip_longest(old_mesh.splitlines(), new_mesh.splitlines()), 1):
                if left != right:
                    old, new = f'{old} · 第 {i} 行 {left or "（空）"}', f'{new} · 第 {i} 行 {right or "（空）"}'
                    break
        changed('KPOINTS', old, new)
    old_pot = manifest.get('potcar') or {}
    new_pot = report.get('potcar') or {}
    old_hash = manifest['files']['POTCAR']['sha256']
    if old_hash != new_pot.get('sha256'):
        def datasets(pot, sha):
            titles = ' / '.join(r.get('titel') or r.get('element', '?') for r in pot.get('records', []))
            return f'{titles or "数据集"} · {sha[:12]}' if sha else '尚未生成'
        changed('POTCAR', datasets(old_pot, old_hash), datasets(new_pot, new_pot.get('sha256')))
    old_name = 'POSCAR' if 'POSCAR' in files else 'POSCAR.reference'
    new_name = 'POSCAR' if 'POSCAR' in generated else 'POSCAR.reference'
    old_raw = files[old_name]
    new_text = generated.get(new_name)
    if manifest.get('structure_source') and new_name == 'POSCAR.reference' and not manifest.get('node_poscar'):
        # Compare the two configured references. The frozen actual geometry belongs to its upstream attempt.
        nodes = {n['id']: n for n in baseline['nodes']}
        pending, visited = [node_id], set()
        while pending:
            parent = pending.pop()
            if parent in visited:
                continue
            visited.add(parent)
            data = nodes[parent]['data']
            if data['kind'] == 'structure':
                reference = inputs.input_geometry(data['structure'])['poscar']
                if manifest.get('selective_flags'):
                    from . import node_constraints
                    reference = node_constraints.apply(reference, manifest['selective_flags'])
                old_raw = reference.encode()
                old_name = 'POSCAR.reference'
                break
            pending.extend(e['source'] for e in baseline['edges'] if e['target'] == parent)
    if new_text is None:
        changed('POSCAR', old_name, '尚未生成')
    elif old_raw != new_text.encode():
        old = structure_geometry(old_raw)
        new = structure_geometry(new_text.encode())
        def composition(geometry):
            from itertools import groupby
            return ' '.join(f'{el}×{sum(1 for _ in group)}' for el,group in groupby(a['element'] for a in geometry['atoms']))
        start = len(differences)
        if composition(old) != composition(new):
            changed('POSCAR 元素与原子数', composition(old), composition(new))
        for axis,left,right in zip('abc',old['lattice'],new['lattice']):
            if left != right:
                changed('POSCAR 晶格 '+axis+'（Å）', str(left), str(right))
        moved = [(i,x,y) for i,(x,y) in enumerate(zip(old['atoms'],new['atoms']),1) if x['fractional'] != y['fractional']]
        if moved:
            i,x,y = moved[0]
            changed(f'POSCAR 分数坐标（{len(moved)} 个位置变化）', f"#{i} {x['element']} {x['fractional']}", f"#{i} {y['element']} {y['fractional']}")
        constraints = [(i,x['selective'],y['selective']) for i,(x,y) in enumerate(zip(old['atoms'],new['atoms']),1) if x['selective'] != y['selective']]
        if constraints:
            i,x,y = constraints[0]
            changed(f'POSCAR 选择性弛豫（{len(constraints)} 个位置变化）', f'#{i} {x}', f'#{i} {y}')
        if start == len(differences):
            changed('POSCAR 文件内容',old_name+' · '+hashlib.sha256(old_raw).hexdigest()[:12], new_name+' · '+hashlib.sha256(new_text.encode()).hexdigest()[:12])
    return {'bundle_id': bundle_id, 'differences': differences, 'errors': report['errors']}


def validate_wave_parallel(contract, incar, ranks, gpu=False):
    header = (contract or {}).get('wavefunction_header')
    if not header:
        return
    kpar = int(tag(incar, 'KPAR') or 1)
    ncore = 1 if gpu else int(tag(incar, 'NCORE') or 1)
    if not isinstance(ranks, int) or ranks < 1 or ranks % (kpar*ncore):
        raise ValueError('WAVECAR 续算的实际 MPI 带并行不可核对')
    band_groups = int(tag(incar, 'NPAR') or ranks // kpar // ncore)
    if band_groups < 1 or header['nbands'] % band_groups:
        raise ValueError('本次 MPI 带并行会改变 WAVECAR 的实际 NBANDS；请修改并行资源或选择仅 CHGCAR')


def assert_no_permutation(a, b):
    import numpy as np
    if np.max(np.abs(np.array(a['lattice'])-b['lattice'])) > 1e-6:
        return
    def positions(geometry):
        return sorted((atom['element'], *np.round(np.mod(atom['fractional'], 1), 6)) for atom in geometry['atoms'])
    if positions(a) == positions(b):
        raise ValueError('CHGCAR 与实际 POSCAR 的原子顺序不同，不能通过确认差异绕过')
