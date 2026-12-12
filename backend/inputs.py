from .calculation_nodes import kind as calculation_kind, inheritance as case_inheritance
"""Local input recipes. Pending calculation artifacts never become runnable inputs."""
from datetime import datetime
import base64
import hashlib
import importlib.util
import io
import json
import math
import re
import zipfile
import os
import tempfile
from pathlib import Path
from .storage import ROOT, validate_workspace
from .structure_edit import edit_structure, geometry_hash, input_geometry
from . import parameter_catalog, incar_text

spec = importlib.util.spec_from_file_location("fpilot_vasp_contract", Path(__file__).resolve().parents[1] / "resources/sets/vasp.py")
contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)

def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def put_file(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("内容寻址文件已损坏；未覆盖原文件")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(raw); temp.flush(); os.fsync(temp.fileno())
        name = temp.name
    try:
        os.link(name, path)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ValueError("内容冲突；未覆盖原文件")
    finally:
        os.unlink(name)


def number(value):
    if not isinstance(value, str) or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value.strip()):
        raise ValueError("请输入有限的十进制数值")
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("数值不能是 NaN 或 Infinity")
    return n


def upload_potcar(encoded):
    raw = base64.b64decode(encoded, validate=True)
    if not 0 < len(raw) <= 32 * 1024 * 1024:
        raise ValueError("POTCAR 上限为 32 MiB")
    text = raw.decode("utf-8")
    if "TITEL" not in text or "End of Dataset" not in text:
        raise ValueError("未识别到完整 POTCAR 数据集标记")
    key = digest(raw)
    put_file(ROOT / "potcars" / key, raw)
    return {"id": key, "size_bytes": len(raw)}


def potcar_bytes(key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("请导入 POTCAR")
    from .file_cache import read_bytes
    raw = read_bytes(ROOT / "potcars" / key)
    if digest(raw) != key:
        raise ValueError("POTCAR 校验失败，请重新导入")
    return raw


def assemble_potcar(encoded_files, species):
    if not encoded_files or len(encoded_files) > 118 or not species or len(species) > 1500:
        raise ValueError("赝势文件或物种数量无效")
    by_element = {}
    for encoded in encoded_files:
        key = upload_potcar(encoded)["id"]
        raw = potcar_bytes(key)
        titles = re.findall(r"^\s*TITEL\s*=\s*(.*?)\s*$", raw.decode(), re.MULTILINE)
        if len(titles) != 1 or raw.count(b"End of Dataset") != 1:
            raise ValueError("逐元素装配时，每个文件必须只含一种赝势数据集")
        element = contract._potcar_element(titles[0])
        if not element or element in by_element:
            raise ValueError("元素无法识别或同一元素选择了多个赝势版本")
        by_element[element] = raw
    if set(by_element) != set(species):
        raise ValueError("所选赝势元素与结构物种不完全一致")
    raw = b"".join(by_element[element].rstrip(b"\r\n") + b"\n" for element in species)
    return upload_potcar(base64.b64encode(raw).decode())


class GenerationContext:
    """One validated, immutable project for an entire preview/freeze request."""
    def __init__(self, project):
        validate_workspace({"activeId": project["id"], "projects": [project]})
        self.project = project
        self.nodes = {n['id']: n for n in project['nodes']}
        self.parents = {key: [] for key in self.nodes}
        for edge in project['edges']:
            self.parents[edge['target']].append(edge['source'])
        self.geometry = {}


def path_file(options):
    count = number(options.get("line_points", ""))
    if not count.is_integer() or not 2 <= count <= 10000:
        raise ValueError("每段点数需为 2–10000 整数")
    lines = [line.split() for line in options.get("path", "").splitlines() if line.strip()]
    if not 2 <= len(lines) <= 200 or len(lines) % 2:
        raise ValueError("路径需成对端点，每行三个倒空间分数坐标和可选标签")
    rendered = []
    for i, line in enumerate(lines):
        if len(line) not in (3, 4):
            raise ValueError("路径端点格式无效")
        rendered.append(" ".join(str(number(x)) for x in line[:3]) + (" ! " + line[3] if len(line) == 4 else ""))
        if i % 2:
            rendered.append("")
    return f"Explicit path\n{int(count)}\nLine-mode\nReciprocal\n" + "\n".join(rendered) + "\n"


def mesh_file(options):
    grid = [number(x) for x in options.get("grid", "").split()]
    if len(grid) != 3 or any(not x.is_integer() or not 1 <= x <= 1000 for x in grid):
        raise ValueError("网格需三个 1–1000 的整数")
    center = options.get("center")
    if center not in ("Gamma", "Monkhorst-Pack"):
        raise ValueError("请明确网格中心")
    shift = options.get('mesh_shift', '0 0 0').split()
    if len(shift) != 3 or any(not math.isfinite(number(x)) for x in shift):
        raise ValueError("附加位移需要三个有限数值")
    text = "Regular mesh\n0\n" + center + "\n" + " ".join(str(int(x)) for x in grid) + "\n" + " ".join(shift) + "\n"
    return text, grid, center


def weighted_file(options):
    text = options['weighted_kpoints']
    if not isinstance(text, str) or len(text.encode()) > 262144:
        raise ValueError('带权点表须为 256 KiB 以内的文本')
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 4 or not lines[1].isdigit() or int(lines[1]) != len(lines) - 3 or not lines[2].lower().startswith(('r','c','k')):
        raise ValueError('显式 KPOINTS 的点数、坐标模式与点表不一致')
    for line in lines[3:]:
        fields = line.split('!')[0].split()
        if len(fields) != 4:
            raise ValueError('每行需要三个坐标和一个权重')
        for field in fields:
            number(field)
    return text


def scalar_tags(values):
    tags = {k: str(v).strip() for k, v in values.items() if v is not None and k != "XC_FUNCTIONAL"}
    for tag in ('LWAVE', 'LCHARG', 'LASPH', 'LSORBIT', 'LNONCOLLINEAR', 'GGA_COMPAT', 'LORBMOM'):
        if tags.get(tag) in ('true', 'false'): tags[tag] = '.TRUE.' if tags[tag] == 'true' else '.FALSE.'
    if values.get("LDAU") in ("true", "false"): tags["LDAU"] = ".TRUE." if values["LDAU"] == "true" else ".FALSE."
    if values.get("XC_FUNCTIONAL") in ("PBE", "PBEsol"):
        tags["GGA"] = "PE" if values.get("XC_FUNCTIONAL") == "PBE" else "PS"
    return tags


def generate(project,node_id,context=None,*,live=False):
    report=_generate(project,node_id,context,live=live)
    report['issues']=getattr(report.get('errors'),'issues',report.get('issues',[]))
    return report


def _generate(project, node_id, context=None, *, live=False):
    context = context or GenerationContext(project)
    if context.project is not project:
        raise ValueError('输入生成上下文与项目不一致')
    nodes = context.nodes
    node = nodes[node_id]
    kind = calculation_kind(node, project)
    if kind not in ("relax", "scf", "bands", "dos", "vasp-wannier"):
        raise ValueError("请选择计算节点")
    from .action_issues import IssueMessages
    errors, warnings, dependencies = IssueMessages(project['id'],node_id), [], []
    shared = project.get("parameters", {}).get("shared", {})
    local = node["data"].get("parameters", {})
    values, origins = {}, {}
    from . import input_policy
    complete = incar_text.complete(local)
    inherited = case_inheritance(project, node)
    layers = [("共享设置", shared.get("values", {}), shared.get('manualIncarText',''))]
    if inherited: layers.append(("继承 case · " + inherited["snapshot"]["parameter_summary"], inherited["values"], ''))
    if inherited and kind != "relax": layers.append(("下游静态类型默认", {"NSW":"0", "IBRION":"-1"}, ''))
    if local.get("preset") == "basic":
        layers.append(("阶段预设", {"IBRION": "2", "ISIF": "2"} if kind == "relax" else {"NSW": "0", "IBRION": "-1"}, ''))
    # Atom/element tables are node settings too; they outrank shared raw tags.
    if local.get('moments'): layers.append(('节点磁矩表', {'MAGMOM':None}, ''))
    if local.get('hubbard'): layers.append(('节点 Hubbard 表', {k:None for k in ('LDAUL','LDAUU','LDAUJ')}, ''))
    layers.append(("节点覆盖", local.get("values", {}), local.get('manualIncarText','')))
    try:
        if complete:
            complete_text, values, malformed = incar_text.complete_values(local)
            origins = {tag: '完整手动 INCAR' for tag in values}
            manual_tags, manual_fragments = dict(values), []
            if malformed: warnings.append('完整 INCAR 有未解析行：'+','.join(map(str,malformed))+'；原文保持，请自行核对')
        else:
            values, origins, manual_tags, manual_fragments = incar_text.resolve(layers)
    except ValueError as exc:
        errors.add('input.incar',str(exc),'parameter.incar',subpage='physics')
        return {'errors':errors,'warnings':[],'dependencies':[],'files':{},'ready':False}
    confirmations = set(shared.get('confirmed_custom_tags', [])) | set(local.get('confirmed_custom_tags', []))
    validation_levels = {}
    for tag, value in values.items():
        if value is None:
            continue
        if tag in manual_tags or '手动文本' in origins.get(tag,''):
            validation_levels[tag] = 'manual-text'
            continue
        try:
            validation_levels[tag] = parameter_catalog.validate_value(tag, value, tag in confirmations)
            definition = parameter_catalog.DEFINITIONS.get(tag)
            if definition and definition.get('applies_to') and kind not in definition['applies_to']:
                raise ValueError('该参数不适用于当前节点类型')
        except ValueError as exc:
            warnings.append(f"{tag}: {exc}")
    required = ["XC_FUNCTIONAL", "ENCUT", "EDIFF", "ISPIN", "ISMEAR", "NSW", "IBRION", "LDAU"]
    if kind == "relax":
        required += ["ISIF", "EDIFFG"]
    tetrahedron = values.get("ISMEAR") in ("-4", "-5", "-14", "-15")
    if values.get("ISMEAR") not in ("-2", "-3", "-4", "-5"):
        required.append("SIGMA")
    for tag in required:
        if not complete and values.get(tag) is None:
            warnings.append(f"请明确 {tag}")
    noncollinear = values.get('LSORBIT') == 'true' or values.get('LNONCOLLINEAR') == 'true'
    if values.get('LSORBIT') == 'true' and values.get('LNONCOLLINEAR') == 'false':
        warnings.append('LSORBIT=true 会启用非共线框架，不能设置 LNONCOLLINEAR=false')
    if noncollinear and values.get('ISPIN') != '1':
        warnings.append('非共线/SOC 请使用 ISPIN=1；VASP 6.5 起 ISPIN=2 与非共线 MAGMOM 组合会报错')
    if values.get('SAXIS') is not None and not noncollinear:
        warnings.append('SAXIS 仅用于非共线/SOC 节点')
    if values.get('NPAR') is not None and values.get('NCORE') is not None:
        warnings.append('NPAR 与 NCORE 不能同时设置')
    for tag, level in validation_levels.items():
        if level == 'official-passthrough':
            warnings.append(f'{tag} 按 VASP Wiki 已知 tag 原样传递；目标 VASP 版本与物理适用性未自动验证')
        elif level == 'unverified-custom':
            warnings.append(f'{tag} 为自定义参数，未自动验证目标 VASP 是否识别')
    try:
        if kind == "relax":
            if number(values.get("NSW")) <= 0 or values.get("IBRION") not in ("1", "2", "3"):
                warnings.append("优化需 NSW > 0 和离子优化算法")
        elif number(values.get("NSW")) != 0 or values.get("IBRION") != "-1":
            warnings.append("静态、能带和 DOS 需 NSW=0、IBRION=-1")
    except ValueError: warnings.append('节点类型合同无法读取 NSW；请核对最终 INCAR')
    def incomplete_report():
        result = {"errors": errors, "warnings": warnings, "dependencies": [], "files": {}, "ready": False}
        if not live:
            return result
        result['partial'] = True
        result['parameters'] = {k: {'value': v, 'source': origins[k]} for k, v in values.items()}
        options = node['data'].get('inputDraft', {})
        result['files']['INCAR'] = complete_text if complete else incar_text.render(scalar_tags(values), manual_fragments)
        if kind in ('relax', 'scf') and options.get('sampling') == 'spacing':
            result['sampling_mode'] = 'spacing'
        else:
            try:
                result['files']['KPOINTS'] = weighted_file(options) if options.get('weighted_kpoints') else path_file(options) if kind == 'bands' else mesh_file(options)[0]
            except ValueError as exc:
                errors.add('input.kpoints', 'KPOINTS: ' + str(exc), 'input.path' if kind == 'bands' else 'input.grid')
        return result

    parents = context.parents[node_id]
    if len(parents) != 1:
        errors.add('input.upstream-count','计算节点必须具有唯一直接上游','project.flow',page='flow',subpage=None)
    visited, roots = set(), []
    def visit(key, stack):
        if key in stack:
            raise ValueError("存在循环依赖")
        if key in visited:
            return
        visited.add(key)
        n = nodes[key]
        if n["data"]["kind"] == "structure":
            roots.append(n)
        else:
            for parent_id in context.parents[key]:
                visit(parent_id, stack | {key})
    visit(node_id, set())
    if len(roots) != 1 or not roots[0]["data"].get("structure"):
        errors.add('input.structure','需要唯一、已导入的上游结构','project.flow',page='flow',subpage=None)
        return incomplete_report()
    source = roots[0]["data"]["structure"]
    # Revalidate explicit edits; legacy cached POSCARs remain untrusted.
    root_id = roots[0]['id']
    if root_id not in context.geometry:
        context.geometry[root_id] = input_geometry(source)
    geometry = context.geometry[root_id]
    geometry_scan = node['data'].get('poscarScan')
    if geometry_scan and (not isinstance(geometry_scan, dict) or kind not in ('relax', 'scf') or geometry_scan.get('schema') != 'fpilot.poscar-scan.v1' or
                          geometry_scan.get('poscar_sha256') != digest(geometry['poscar'].encode())):
        errors.add('input.scan-structure','POSCAR 扫描记录与实际结构不一致，请重新预览批次','input.source',subpage='source')
    species = []
    for atom in geometry["atoms"]:
        if not species or species[-1] != atom["element"]:
            species.append(atom["element"])
    parent = nodes[parents[0]] if len(parents) == 1 else None
    from . import source_contracts
    source_draft = node['data'].get('sourceDraft') or {}
    try:
        source_plan = source_contracts.plan(project, node_id, values)
    except ValueError as exc:
        errors.add('input.source',str(exc),'input.source',subpage='source')
        return incomplete_report()
    if source_plan['parent_id']:
        for name in source_plan['required_files']:
            dependencies.append({'node_id': source_plan['parent_id'], 'file': name, 'status': 'pending',
                                 'check': '核对实际文件、结构顺序及对应收敛证据；冻结具体 attempt'})
    if kind in source_contracts.FIXED and 'CHGCAR' not in source_plan['required_files']:
        warnings.append('未继承 SCF 电荷，常规固定电荷计算需选择 CHGCAR 并设置 ICHARG=11')
    expected_icharg = str(source_plan['initialization']['ICHARG'])
    # Legacy drafts with ICHARG=1 but no source selection remain reviewable;
    # preparation still requires an explicit source. New SourceDraft owns init.
    restart_required = not source_draft and not source_plan['parent_id'] and values.get('ICHARG') == '1'
    if not source_draft and not restart_required:
        if values.get('ISTART') not in (None, str(source_plan['initialization']['ISTART'])):
            warnings.append('ISTART 非零需要已核对的 WAVECAR 重启合同')
        if kind not in source_contracts.FIXED and values.get('ICHARG') not in (None, expected_icharg):
            warnings.append('ICHARG 当前来源建议为 '+expected_icharg+'，请核对实际电荷初值')
    for name, value in source_plan['initialization'].items():
        if complete or name in values or restart_required and name == 'ICHARG':
            if values.get(name) is not None and str(values[name]) != str(value):
                warnings.append(name+' 与来源建议 '+str(value)+' 不同，保留当前输入')
        else:
            values[name], origins[name] = str(value), '来源推荐默认'
    if restart_required:
        warnings.append('ICHARG=1 需要 CHGCAR；此草稿可先冻结，再在准备运行时选择兼容来源')
    if kind in ('scf', 'relax') and values.get('LCHARG') == 'false':
        for edge in project['edges']:
            if edge['source'] != node_id or calculation_kind(nodes[edge['target']], project) not in ('relax', 'scf', *source_contracts.FIXED):
                continue
            try:
                needs_charge = 'CHGCAR' in source_contracts.plan(project, edge['target'])['required_files']
            except ValueError:
                needs_charge = False  # child generation reports its own invalid policy
            if needs_charge:
                warnings.append('该节点有读取 CHGCAR 的下游，LCHARG 必须开启')
                break
    if (values.get('EMIN') is None) != (values.get('EMAX') is None):
        warnings.append('EMIN 与 EMAX 必须同时设置')
    elif values.get('EMIN') is not None and values.get('EMAX') is not None:
        try:
            if number(values['EMIN']) >= number(values['EMAX']): warnings.append('EMIN 必须小于 EMAX')
        except ValueError: pass
    options = node["data"].get("inputDraft", {})
    if options.get('kpoints_edit') is not None:
        errors.add('input.kpoints-edit', 'KPOINTS 文件编辑尚未应用，请应用到采样设置或取消编辑。',
                   'input.kpoints-edit')
    native = kind in ('relax','scf') and options.get('sampling') == 'spacing'
    sampling_note = ''
    kmesh_generation = None
    effective_potcar_id = options.get('potcar_id') or project.get('sharedPotcar', {}).get('id')
    effective_potcar_provenance = options.get('potcar_provenance_id') if options.get('potcar_id') else project.get('sharedPotcar', {}).get('provenance_id')
    if not inherited and source_plan["electronic_usage"] == "fixed" and parent and calculation_kind(parent, project) == "scf":
        parent_layer = parent["data"].get("parameters", {})
        parent_values = dict(shared.get("values", {}))
        parent_values.update(parent_layer.get("values", {}))
        for tag in ("XC_FUNCTIONAL", "ENCUT", "ISPIN", "LDAU", "LSORBIT", "LNONCOLLINEAR", "SAXIS", "GGA_COMPAT"):
            if parent_values.get(tag) != values.get(tag):
                warnings.append(f"{tag} 与上游 SCF 不一致；建议核对固定电荷来源的模型差异")
        parent_potcar_id = parent["data"].get("inputDraft", {}).get("potcar_id") or project.get('sharedPotcar', {}).get('id')
        if effective_potcar_id != parent_potcar_id:
            warnings.append("POTCAR 与上游 SCF 不同；建议核对固定电荷来源")
        if values.get("LDAU") == "true":
            for tag in ("LDAUTYPE", "LMAXMIX"):
                if parent_values.get(tag) != values.get(tag):
                    warnings.append(f"{tag} 与上游 SCF 不一致；建议核对固定电荷来源")
            parent_u = dict(shared.get("hubbard", {}), **parent_layer.get("hubbard", {}))
            current_u = dict(shared.get("hubbard", {}), **local.get("hubbard", {}))
            if any(parent_u.get(s) != current_u.get(s) for s in species):
                warnings.append("U / J / L 与上游 SCF 不一致；建议核对固定电荷来源")
        if values.get("ISPIN") == "2" or noncollinear:
            parent_m = dict(shared.get("moments", {}), **parent_layer.get("moments", {}))
            current_m = dict(shared.get("moments", {}), **local.get("moments", {}))
            if any(parent_m.get(a["id"]) != current_m.get(a["id"]) for a in geometry["atoms"]):
                warnings.append("磁矩对称性设置与上游 SCF 不一致；建议核对固定电荷来源")
    reference_geometry = bool(source_plan['structure_file'])
    files = {"POSCAR.reference" if reference_geometry else "POSCAR": geometry["poscar"]}
    constraints = options.get('selective_flags')
    base_geometry = geometry_hash(geometry)
    candidate = options.get('poscar_edit') if live and 'poscar_edit' in options else options.get('poscar_text')
    poscar_summary = None
    if 'poscar_edit' in options:
        errors.add('input.poscar-edit', 'POSCAR 草稿尚未采用，请核对结构或撤销编辑。', 'input.poscar')
    if candidate is not None:
        from .structure_edit import edit_poscar
        try:
            source_key = options.get('poscar_edit_base') if live and 'poscar_edit' in options else options.get('poscar_base')
            if source_key != base_geometry:
                raise ValueError('参考结构已变化，请恢复来源后重新编辑')
            if geometry_scan:
                raise ValueError('请在结构扫描的基准节点修改 POSCAR')
            if reference_geometry and not source_draft:
                raise ValueError('请明确上游运行的来源后采用节点 POSCAR')
            edited = edit_poscar(geometry, candidate)
            if not edited['summary']['atom_ids_preserved']:
                raise ValueError('元素、数量或排列已变化，请在结构管理中重新建立原子映射')
            if not source_contracts.compare_geometry(geometry, edited['structure']):
                source_contracts.assert_no_permutation(geometry, edited['structure'])
            geometry = edited['structure']
            files[next(iter(files))] = candidate
            poscar_summary = {'before': edited['summary']['volume_before'], 'after': geometry['volume']}
        except (ValueError, IndexError, TypeError, OverflowError) as exc:
            errors.add('input.poscar', 'POSCAR: ' + str(exc), 'input.poscar')
    if constraints and 'poscar_edit' not in options and (candidate is None or poscar_summary):
        from . import node_constraints
        try:
            if options.get('selective_base') != base_geometry:
                raise ValueError('来源结构已变化，请重新选择本节点的原子约束。')
            if geometry_scan:
                raise ValueError('结构扫描与节点约束需要分别配置。')
            if reference_geometry and not source_draft:
                raise ValueError('请先明确上游结构来源，再应用节点约束。')
            name = next(iter(files))
            files[name] = node_constraints.apply(files[name], constraints)
            geometry = dict(geometry, atoms=[dict(atom, selective=[v == 'T' for v in constraints[3*i:3*i+3]])
                                             for i, atom in enumerate(geometry['atoms'])])
        except ValueError as exc:
            errors.add('input.constraints', str(exc), 'input.constraints')
    tags = scalar_tags(values)
    if validation_levels.get('LOCPROJ') == 'typed':
        sites = parameter_catalog.projection_sites(tags['LOCPROJ'])
        if any(site > len(geometry['atoms']) for site in sites):
            errors.add('input.locproj-sites','LOCPROJ 位点编号超出本次 POSCAR，请重新选择投影原子。','parameter.LOCPROJ',subpage='physics')
    if kind == 'vasp-wannier' and not complete:
        from .projections import body, simple_count
        projection_text = options.get('projections', '')
        recommended_wann = simple_count(projection_text, geometry['atoms'], noncollinear)
        raw_wann = values.get('NUM_WANN') if 'NUM_WANN' in manual_tags else options.get('num_wann', '')
        if not isinstance(raw_wann, str) or not re.fullmatch(r'[1-9]\d*', raw_wann.strip()):
            warnings.append('请明确填写 NUM_WANN 正整数；简单轨道计数仅供参考，复杂投影请手动填写')
            num_wann = None
        else:
            num_wann = int(raw_wann)
            try:
                too_many_bands = bool(values.get('NBANDS')) and num_wann > int(values['NBANDS'])
            except (TypeError, ValueError):
                too_many_bands = False  # NBANDS 的类型错误由参数审查单独报告
            if num_wann > 100000 or too_many_bands:
                warnings.append('NUM_WANN 不得超过 NBANDS，且须为合理的正整数')
        # Interface values are supplied at node creation, not forced here.
        if num_wann is not None:
            tags['NUM_WANN'] = str(num_wann)
        if projection_text.strip():
            content = body(projection_text)
            tags['WANNIER90_WIN'] = '"\nBegin Projections\n' + content + ('' if content.endswith('\n') else '\n') + 'End Projections\n"'
        for tag in ('ISYM','NCORE','KPAR','LWANNIER90','LWANNIER90_RUN','LWRITE_MMN_AMN','NUM_WANN','WANNIER90_WIN'):
            if tag not in manual_tags: origins[tag] = 'VASP-Wannier 节点默认'
    moments = dict(shared.get("moments", {}))
    if inherited and inherited["moments"]:
        if [a["element"] for a in geometry["atoms"]] != inherited["elements"]: errors.add('input.case-atoms','case 磁矩与当前结构元素或原子顺序不符','parameter.MAGMOM',subpage='physics')
        else: moments.update(dict(zip([a["id"] for a in geometry["atoms"]], inherited["moments"])))
    moments.update(local.get("moments", {}))
    if not complete and noncollinear and 'MAGMOM' not in manual_tags:
        try:
            vectors = []
            for atom in geometry['atoms']:
                parts = (moments.get(atom['id']) or '').split()
                if len(parts) != 3:
                    raise ValueError()
                vectors.extend(str(number(part)) for part in parts)
            tags['MAGMOM'] = ' '.join(vectors)
        except ValueError:
            warnings.append('非共线/SOC 请按原子 ID 填写三个初始 MAGMOM 分量，例如 0 0 4')
    elif not complete and values.get("ISPIN") == "2" and 'MAGMOM' not in manual_tags:
        try:
            tags["MAGMOM"] = " ".join(str(number(moments.get(a["id"]))) for a in geometry["atoms"])
        except ValueError:
            warnings.append("请按原子 ID 填写全部初始 MAGMOM")
    hubbard = dict(shared.get("hubbard", {}), **(inherited["hubbard"] if inherited else {}), **local.get("hubbard", {}))
    if not complete and values.get("LDAU") == "true" and not all(k in manual_tags for k in ('LDAUL','LDAUU','LDAUJ')):
        if not values.get("LDAUTYPE"):
            warnings.append("请明确 LDAUTYPE")
        ls, us, js = [], [], []
        for element in species:
            row = hubbard.get(element, {})
            try:
                l = row.get("l")
                if l not in ("-1", "0", "1", "2", "3"):
                    raise ValueError()
                u, j = (0, 0) if l == "-1" else (number(row.get("u")), number(row.get("j")))
                if values.get("LDAUTYPE") != "3" and min(u, j) < 0:
                    raise ValueError()
                ls.append(l); us.append(str(u)); js.append(str(j))
            except ValueError:
                warnings.append(f"{element} 的 L / U / J 未明确")
        tags.update({k:v for k,v in dict(LDAUL=" ".join(ls), LDAUU=" ".join(us), LDAUJ=" ".join(js)).items() if k not in manual_tags})
        needed = max([2 * int(l) for l in ls] + [0])
        if input_policy.advise(warnings, number, values.get("LMAXMIX") or "0") is not None and number(values.get("LMAXMIX") or "0") < needed:
            warnings.append(f'建议 +U 电荷交接显式设置 LMAXMIX ≥ {needed}，并核对来源 CHGCAR')
    try:
        if options.get('weighted_kpoints'):
            if native:
                raise ValueError('显式点表与 KSPACING 模式冲突')
            files['KPOINTS'] = weighted_file(options)
            sampling_note = '使用显式带权 k 点列表。'
        elif kind == "bands":
            files["KPOINTS"] = path_file(options)
            if tetrahedron:
                warnings.append("能带路径不支持四面体积分")
        elif native:
            if not complete:
                if 'KSPACING' not in tags:
                    tags['KSPACING'] = options.get('kspacing','')
                if 'KGAMMA' not in tags:
                    tags['KGAMMA'] = options.get('kgamma','.TRUE.')
            spacing, gamma = incar_text.native_spacing(tags)
            sampling_note = f'采用 INCAR 间距 {spacing:g} Å⁻¹，KGAMMA={".TRUE." if gamma else ".FALSE."}；VASP 按运行晶格生成网格。'
        else:
            files['KPOINTS'], grid, center = mesh_file(options)
            if values.get('KPAR') is not None and (input_policy.advise(warnings, number, values['KPAR']) or 0) > math.prod(grid):
                warnings.append('KPAR 大于规则网格总 k 点数，不可并行分组')
            if options.get('kmesh_info'):
                from . import kpoints
                kmesh_generation=kpoints.generation_info(options['kmesh_info'],[int(x) for x in grid],center)
            if tetrahedron:
                warnings.append("四面体积分仍需实际 VASP 网格和适用性验证；网格尺寸检查不证明四面体可用")
                if min(grid) < 2:
                    warnings.append("当前四面体模式要求三个方向至少各 2 个网格点")
    except ValueError as exc:
        errors.add('input.kpoints',str(exc) if native else f'KPOINTS: {exc}','input.path' if kind=='bands' else 'input.grid')
    potcar = None
    try:
        raw = potcar_bytes(effective_potcar_id)
        from .file_cache import potcar as cached_potcar
        potcar, issues = cached_potcar(ROOT / "potcars" / effective_potcar_id, species, contract._parse_potcar)
        errors.extend(str(e) for e in issues)
        receipt_id = effective_potcar_provenance
        if receipt_id:
            if not re.fullmatch('[a-f0-9]{64}', receipt_id):
                raise ValueError('赝势来源记录 ID 无效')
            receipt_raw = (ROOT / "potcars" / (receipt_id + ".library.json")).read_bytes()
            if digest(receipt_raw) != receipt_id:
                raise ValueError('赝势来源记录校验失败')
            receipt = json.loads(receipt_raw)
            if receipt['sha256'] != effective_potcar_id:
                raise ValueError('赝势选择来源与当前配置不同，请重新从库生成')
            potcar["library_provenance"] = receipt
        records = potcar["records"]
        if raw.count(b"End of Dataset") != len(species) or any("lexch" not in r or "enmax" not in r for r in records):
            errors.add('input.potcar-content','POTCAR 数据集数或 LEXCH / ENMAX 不完整','input.potcar')
        expected = "CA" if values.get("XC_FUNCTIONAL") == "LDA" else "PE"
        if any(r.get("lexch", "").upper() != expected for r in records):
            warnings.append("POTCAR 泛函元数据与所选泛函不匹配（PBEsol 使用 PBE 势）")
        cutoff = input_policy.advise(warnings, number, values.get("ENCUT")) if values.get("ENCUT") is not None else None
        if records and cutoff is not None and cutoff < max(r.get("enmax", 0) for r in records):
            warnings.append("ENCUT 低于 POTCAR 最大 ENMAX，请给出收敛依据")
    except (ValueError, OSError) as exc:
        errors.add('input.potcar',f'POTCAR: {exc}','input.potcar')
    files["INCAR"] = complete_text if complete else incar_text.render(tags, manual_fragments)
    # Source checks and displayed metadata must describe the exact saved text.
    tags = incar_text.parse(files['INCAR'])[0]
    external_issue = incar_text.external_update_issue(tags)
    if external_issue:
        errors.add('input.external-update', external_issue, 'parameter.incar', subpage='physics')
    file_requirements = []
    for name, trigger in incar_text.conditional_files(tags).items():
        if name in source_plan['required_files']:
            parent_id = source_plan['parent_id']
            if parent_id:
                origin = nodes[parent_id]['data'].get('label') or source_plan['parent_stage']
            else:
                origin = '本节点历史任务' if source_plan['mode'] == 'self' else '手动来源'
            status = '待核对来源'
        elif restart_required and name in ('CHGCAR', 'WAVECAR'):
            origin, status = '运行准备时选择续算来源', '待选择'
        else:
            origin, status = '当前来源未提供', '缺少'
            supported = name in ('CHGCAR', 'WAVECAR')
            remedy = '请在计算来源中选择相应电子文件' if supported else '当前流程无法接入此文件，请核对 INCAR'
            errors.add('input.required-file', f'{trigger} 需要 {name}；{remedy}',
                       'input.source' if supported else 'parameter.incar', subpage='source' if supported else 'physics')
        file_requirements.append(dict(file=name, trigger=trigger, source=origin, status=status))
    if 'KPOINTS' in files and ('KSPACING' in tags or 'KGAMMA' in tags):
        sampling_note = ('采用显式带权点表' if options.get('weighted_kpoints') else '采用能带路径' if kind=='bands' else '采用显式网格 '+options.get('grid',''))+'；KPOINTS 优先，INCAR 的 KSPACING / KGAMMA 不决定本次采样。'
    for name in manual_tags:
        if name in tags:
            values[name] = incar_text.semantic(name,tags[name])
            validation_levels[name] = 'manual-text'
    if kind == 'vasp-wannier':
        for name,expected in {'ISYM':'-1','NCORE':'1','KPAR':'1','LWANNIER90':'true','LWANNIER90_RUN':'false','LWRITE_MMN_AMN':'true'}.items():
            if incar_text.semantic(name,tags.get(name,'')) != expected:
                warnings.append(name+' 与 VASP-Wannier 节点建议不同，保留当前输入')
    input_policy.advise(warnings, source_contracts.validate_pead, files['INCAR'])
    warnings.append("输入格式与兼容性审查不代替能量、力、k 点和磁态收敛验证")
    incar_tags = {tag: {'value': value,
                        'source': origins[tag] if tag in origins else
                                  'XC_FUNCTIONAL' if tag == 'GGA' else
                                  '磁矩表' if tag == 'MAGMOM' else
                                  'Hubbard 元素表' if tag in ('LDAUL','LDAUU','LDAUJ') else '工作台执行合同',
                        'validation': validation_levels.get(tag, 'generated-contract')}
                  for tag, value in tags.items()}
    return {"file_requirements":file_requirements,"sampling_mode":"spacing" if native else "explicit","sampling_note":sampling_note,"parameter_review": input_policy.REVIEW, "incar_mode": "complete" if complete else "overlay", "manual_duplicates": [] if complete else incar_text.duplicates(layers), "errors": errors, "warnings": warnings, "dependencies": dependencies, "files": files,
            "ready": not errors and not dependencies and not restart_required, "potcar": potcar, "species": species,
            "potcar_source": "节点覆盖" if options.get('potcar_id') else "项目共享",
            "reference_geometry_sha256": base_geometry,
            **({"selective_flags": constraints} if constraints and candidate is None else {}),
            **({"node_poscar": True} if candidate is not None else {}),
            **({"poscar_review": dict(poscar_summary, text=candidate)} if live and poscar_summary else {}),
            "geometry_sha256": geometry_hash(geometry), "source_sha256": source["source"]["sha256"],
            "parameters": {k: {"value": v, "source": origins[k], "validation": validation_levels.get(k, 'unset')} for k, v in values.items()},
            "incar_tags": incar_tags,
            "parameter_catalog": {"revision": parameter_catalog.REVISION, "source": parameter_catalog.CATALOG['source'],
                                  "retrieved": parameter_catalog.CATALOG['retrieved'], "confirmed_custom_tags": sorted(confirmations)},
            "generated_tags": {k: v for k, v in tags.items() if k not in values}, "stage": kind,
            **({"parameter_source": inherited["snapshot"]} if inherited else {}),
            "restart_required": restart_required, "source_draft": source_draft, "source_plan": source_plan,
            "band_path_source_sha256": options.get('path_structure_hash') if kind == 'bands' else None,
            "band_path_source_attempt_id": options.get('path_source_attempt_id') if kind == 'bands' else None,
            **({'poscar_scan': geometry_scan} if geometry_scan else {}),
            **({'kmesh_generation':kmesh_generation} if kmesh_generation else {})}


def reviewed_definition(project, node_id, report):
    from . import source_contracts
    node = next(n for n in project['nodes'] if n['id'] == node_id)
    selection = None
    policy = report.get('source_plan') or {}
    if (not report['errors'] and policy.get('required_files') and not report.get('restart_required')
            and (node['data'].get('sourceDraft') or not policy.get('parent_id'))):
        selection = source_contracts.resolve(project, node_id, report=report)
    selected = selection and selection['selected_attempt_id']
    payload = [project['id'], node_id, report, selected]
    return digest(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()), selection


def freeze(project, node_id, reason, *, context=None, report=None, verification_mode='lightweight', defer_sources=False, execution_scope=None, prepared_source=None, reviewed_selection=None):
    from . import recycle
    recycle.assert_available('projects',project['id'])
    if not isinstance(reason,str) or len(reason)>2000:raise ValueError('备注最多 2000 字')
    if verification_mode not in ('lightweight', 'full'):
        raise ValueError('文件核验策略无效')
    report = report if report is not None else generate(project, node_id, context)
    # Freeze may replace the reference geometry with an exact historical POSCAR.
    # Keep shared generation reports and project drafts unchanged.
    from copy import deepcopy
    report = deepcopy(report)
    if report['errors']:
        from .action_issues import ActionBlocked
        raise ActionBlocked('请先修正输入错误：'+'; '.join(report['errors']),report.get('issues',[]))
    from . import source_contracts
    from . import input_policy
    input_policy.advise(report['warnings'], source_contracts.validate_pead, report['files']['INCAR'])
    policy = report['source_plan']
    node = next(n for n in project['nodes'] if n['id'] == node_id)
    if prepared_source is not None:
        # Internal batch preparation already used source_contracts.bind for this report.
        source_contract = deepcopy(prepared_source)
    elif (defer_sources or not node['data'].get('sourceDraft')) and policy['parent_id']:
        source_contract = {'schema': 'fpilot.source-contract.v2', 'mode': 'planned',
                           'purpose': policy['purpose'], 'files': policy['files'], 'structure': 'planned',
                           'roles': {}, 'plan_nodes': report.get('dependencies', []),
                           'source_plan': policy, 'initialization': policy['initialization'],
                           'verification_mode': verification_mode}
    elif report['restart_required']:
        source_contract = None  # read-only legacy submission-page adapter
    else:
        source_contract = source_contracts.freeze(project, node_id, report, verification_mode, execution_scope, selection=reviewed_selection)
    from . import branch_bindings
    if source_contract:
        report['warnings'] = list(dict.fromkeys(report['warnings'] + source_contract.get('warnings', [])))
    if source_contract and report.get("parameter_source"): source_contract["parameter_source"] = report["parameter_source"]
    branch_bindings.check(project,node_id,source_contract=source_contract,scope=execution_scope)
    if report["errors"]:
        raise ValueError("请先修正输入错误：" + "; ".join(report["errors"]))
    contents = {name: text.encode() for name, text in report["files"].items()}
    contents["POTCAR"] = potcar_bytes(report["potcar"]["sha256"])
    contents["project.json"] = json.dumps(project, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    manifest = dict(report, files={k: {"sha256": digest(v), "size_bytes": len(v)} for k, v in contents.items()},
                    execution_scope=execution_scope or node_id,
                    schema="fpilot.web-input-bundle.v1", node_id=node_id, reason=reason.strip(), verification_mode=verification_mode,
                    status="pending-restart" if report['restart_required'] else "ready-for-execution-review" if report["ready"] else "pending-dependencies")
    if source_contract is not None:
        manifest["source_contract"] = source_contract
        manifest["status"] = "pending-dependencies" if source_contract["mode"] == "planned" else "ready-for-execution-review"
        manifest['ready'] = source_contract['mode'] != 'planned'
        if manifest['ready']:
            manifest['dependencies'] = [{**d, 'status': 'bound'} for d in manifest['dependencies']]
        if source_contract["structure"] == "configured" and "POSCAR.reference" in contents:
            contents["POSCAR"] = contents.pop("POSCAR.reference")
            manifest["files"]["POSCAR"] = manifest["files"].pop("POSCAR.reference")
    contents["manifest.json"] = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(contents.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    raw = stream.getvalue(); key = digest(raw)
    put_file(ROOT / "inputs" / (key + ".zip"), raw)
    recycle.reactivate('inputs',key)
    return {"id": key, "manifest": manifest, "download": f"/api/inputs/{key}/download"}


def frozen_preview(key, project_id, node_id):
    """Read the saved files without running current input or submission checks."""
    from . import recycle
    if not re.fullmatch('[a-f0-9]{64}', key) or recycle.inactive('inputs', key, {'project_id': project_id}):
        raise ValueError('冻结记录不可用')
    path = ROOT / 'inputs' / (key + '.zip')
    raw = path.read_bytes()
    if digest(raw) != key:
        raise ValueError('冻结包校验失败')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        owner = (json.loads(archive.read('project.json')).get('id')
                 if 'project.json' in archive.namelist() else manifest.get('project_id'))
        if owner != project_id or manifest['node_id'] != node_id:
            raise ValueError('冻结记录与当前节点不符')
        files = {}
        for name in ('INCAR', 'POSCAR', 'POSCAR.reference', 'KPOINTS', 'POTCAR'):
            if name not in archive.namelist():
                continue
            data = archive.read(name)
            expected = manifest.get('files', {}).get(name, {}).get('sha256')
            if expected and digest(data) != expected:
                raise ValueError('冻结文件校验失败')
            files[name] = data.decode('utf-8', errors='replace')
        if not files:
            raise ValueError('该冻结记录没有可查看的输入文件')
    plan = manifest.get('source_plan') or {}
    sources = plan.get('required_files') or [d['file'] for d in manifest.get('dependencies', [])]
    return {'files': files, 'reason': manifest.get('reason'), 'stage': manifest.get('stage'),
            'created_at': datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(),
            'sources': sources, 'sampling_note': manifest.get('sampling_note'),
            'potcar_titles': [r.get('titel') for r in (manifest.get('potcar') or {}).get('records', [])],
            'warnings': manifest.get('warnings') or []}


def history(project_id=None, node_id=None):
    result = []
    from .scans import case_scopes
    scan_scopes=case_scopes()
    paths = sorted((ROOT / "inputs").glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths:
        raw = path.read_bytes()
        if digest(raw) != path.stem:
            continue
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            try:
                bundle_project_id = json.loads(archive.read('project.json'))['id']
            except (KeyError, ValueError):
                bundle_project_id = manifest.get('project_id')
            if node_id is not None and manifest.get('node_id') != node_id:
                continue
            if project_id is not None and bundle_project_id != project_id:
                continue
            if (ROOT / 'recycle' / 'inputs' / path.stem).exists():
                continue
            result.append({"id": path.stem, "project_id": bundle_project_id, "node_id": manifest["node_id"], "stage": manifest.get("stage"),
                           "execution_scope":manifest.get('execution_scope') or (scan_scopes[path.stem][0] if len(scan_scopes.get(path.stem,[]))==1 else 'scan-case' if path.stem in scan_scopes else None),
                           "status": manifest["status"], "dependencies": manifest.get("dependencies", []),
                           "source_contract":manifest.get('source_contract'), "created_at":datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(),
                           "band_path_source_attempt_id": manifest.get('band_path_source_attempt_id'),
                           "requires_ncl": any(incar_text.semantic(tag,str(manifest.get('incar_tags', {}).get(tag, {}).get('value', ''))) == 'true' for tag in ('LSORBIT', 'LNONCOLLINEAR')),
                           "reason": manifest["reason"], "download": f"/api/inputs/{path.stem}/download"})
            if node_id is None and len(result) >= 100:
                break
    return result


def shared_parameter_impact(project, previous_shared):
    """Compare generated drafts with only the shared parameter layer replaced."""
    previous = {**project, 'parameters': {**project.get('parameters', {}), 'shared': previous_shared}}
    contexts = [GenerationContext(p) for p in (previous, project)]
    rows = []
    for node in project['nodes']:
        if calculation_kind(node, project) not in ('relax', 'scf', 'bands', 'dos', 'vasp-wannier'):
            continue
        row = {'node_id': node['id'], 'label': node['data'].get('label') or node['id']}
        try:
            old, new = [generate(ctx.project, node['id'], ctx) for ctx in contexts]
            files = [r.get('files', {}) for r in (old, new)]
            tags = [incar_text.parse(f.get('INCAR', ''))[0] for f in files]
            row['tags'] = sorted(t for t in tags[0].keys() | tags[1].keys() if tags[0].get(t) != tags[1].get(t))
            row['files'] = sorted(k for k in files[0].keys() | files[1].keys() if files[0].get(k) != files[1].get(k))
            row['changed'] = bool(row['files'] or old.get('dependencies') != new.get('dependencies') or old.get('source_plan') != new.get('source_plan'))
            layer = node['data'].get('parameters') or {}
            shared = project.get('parameters', {}).get('shared', {})
            names = previous_shared.get('values', {}).keys() | shared.get('values', {}).keys()
            row['overrides'] = sorted(t for t in names if t in layer.get('values', {})
                                      and previous_shared.get('values', {}).get(t) != shared.get('values', {}).get(t))
            for table, label in [('hubbard', 'DFT+U'), ('moments', 'MAGMOM')]:
                before, after = previous_shared.get(table) or {}, shared.get(table) or {}
                for key in sorted(before.keys() | after.keys()):
                    if before.get(key) != after.get(key) and key in (layer.get(table) or {}):
                        row['overrides'].append(f'{label} · {key}')
            row['issues'] = list(dict.fromkeys([*old['errors'], *new['errors']]))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            row.update(changed=False, tags=[], files=[], issues=[str(exc)])
        rows.append(row)
    return {'nodes': rows}
