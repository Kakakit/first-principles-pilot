"""Versioned file protocol and recoverable package lifecycle for optional CLIs.

The host knows input roles, schemas and execution locations; it has no extension
IDs or scientific algorithms. The v1 SDK remains a historical compatibility API.
"""
import base64
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from jsonschema import Draft7Validator
from .storage import ROOT

MAX_SOURCES = 64
PROTOCOL = 'fpilot.extension.v2'
REQUEST = 'fpilot.extension-request.v2'
RESULT = 'fpilot.extension-result.v2'
ID = re.compile(r'[a-z][a-z0-9-]{1,79}')
MAX_PACKAGE = 20 * 1024 * 1024
MAX_OPTION_JSON = 64 * 1024
MAX_OPTION_FILE_DATA = 16 * 1024 * 1024
DOCTOR_TIMEOUT_SECONDS = 60
MODES = {'local', 'ssh', 'scheduler'}
_cache = {}
_doctor_cache = {}
_lock = threading.RLock()
_doctor_executor = ThreadPoolExecutor(max_workers=1,thread_name_prefix='extension-doctor')
_doctor_pending = set()
_doctor_locks = {}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno()); name = stream.name
    os.replace(name, path)


def registry():
    path = ROOT / 'extensions-v2/registry.json'
    return json.loads(path.read_text()) if path.exists() else {'schema':'fpilot.extension-registry.v2','installed':{}}


def _save_registry(value):
    atomic_json(ROOT / 'extensions-v2/registry.json', value)


def inside(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise ValueError('文件路径必须位于独立目录内')
    target = root / relative
    if target.is_symlink() or not target.is_file() or not target.resolve().is_relative_to(root.resolve()):
        raise ValueError('文件缺失、符号链接或路径越界：' + relative)
    return target


def _local_refs(value):
    if isinstance(value, dict):
        if '$ref' in value and not str(value['$ref']).startswith('#'):
            raise ValueError('参数 schema 只接受包内定义，不下载外部引用')
        for item in value.values(): _local_refs(item)
    elif isinstance(value, list):
        for item in value: _local_refs(item)


def inspect_package(root):
    root = Path(root).resolve()
    files = sorted(path for path in root.rglob('*') if (path.is_file() or path.is_symlink()) and '__pycache__' not in path.parts and path.suffix != '.pyc')
    if not files or len(files) > 1000 or any(p.is_symlink() for p in files) or sum(p.stat().st_size for p in files) > MAX_PACKAGE:
        raise ValueError('扩展包须为普通文件，最多 1000 项、20 MiB')
    signature = tuple((str(p.relative_to(root)), p.stat().st_mtime_ns, p.stat().st_size) for p in files)
    key = str(root)
    if key in _cache and _cache[key][0] == signature: return _cache[key][1]
    manifest = json.loads(inside(root, 'extension.manifest.json').read_text())
    required = {'schema','id','name','version','description','entrypoint','contexts','stages','sources','inputs','evidence','execution','dependencies','options_schema','ui_schema','outputs','fixtures'}
    if not isinstance(manifest, dict) or not required <= set(manifest) or set(manifest)-required-{'presentation','analysis_modes'} or manifest['schema'] != PROTOCOL or not ID.fullmatch(manifest.get('id','')):
        raise ValueError('扩展 v2 清单字段或 ID 无效')
    if any(not isinstance(manifest[k],str) or not manifest[k].strip() for k in ('name','version','description')):
        raise ValueError('名称、版本和说明不能为空')
    inside(root, manifest['entrypoint'])
    if 'presentation' in manifest:
        view=manifest['presentation']
        if not isinstance(view,dict) or 'entrypoint' not in view or set(view)-{'entrypoint','location','inputs'}:raise ValueError('展示配置须声明独立 entrypoint')
        inside(root,view['entrypoint'])
        if view.get('location','source') not in ('source','local'):raise ValueError('展示位置须为 source 或 local')
        if 'inputs' in view:
            if not isinstance(view['inputs'],list) or not 1<=len(view['inputs'])<=64:raise ValueError('展示输入清单无效')
            names=set()
            for item in view['inputs']:
                if not isinstance(item,dict) or 'path' not in item or set(item)-{'path','required'} or type(item.get('required',True)) is not bool:raise ValueError('展示输入定义无效')
                name=item['path']
                if not isinstance(name,str) or not name or Path(name).is_absolute() or '..' in Path(name).parts or '\\' in name or name in names:raise ValueError('展示输入路径越界或重复')
                names.add(name)
        if view.get('location')=='local' and not view.get('inputs'):raise ValueError('本地展示须声明所需输入文件')
    if not isinstance(manifest['fixtures'],list) or not manifest['fixtures']: raise ValueError('扩展需提供 fixture')
    for name in manifest['fixtures']: inside(root,name)
    if not isinstance(manifest['contexts'],list) or not manifest['contexts'] or not set(manifest['contexts']) <= {'structure','attempt'}:
        raise ValueError('来源上下文须为结构或计算结果')
    if not isinstance(manifest['stages'],list) or any(not isinstance(s,str) for s in manifest['stages']): raise ValueError('阶段列表无效')
    bounds = manifest['sources']
    if not isinstance(bounds,dict) or set(bounds) != {'min','max'} or any(type(bounds[k]) is not int for k in bounds) or not 1 <= bounds['min'] <= bounds['max'] <= MAX_SOURCES:
        raise ValueError(f'输入来源数量须为 1–{MAX_SOURCES}')
    roles = manifest['inputs']
    if not isinstance(roles,list) or not roles or len(roles)>16: raise ValueError('输入角色须为非空有限列表')
    for role in roles:
        if not isinstance(role,dict) or not {'role','title','names','max_bytes'} <= set(role) or set(role) - {'role','title','names','max_bytes','required'} or not ID.fullmatch(role.get('role','')):
            raise ValueError('输入角色定义无效')
        if type(role.get('required',True)) is not bool: raise ValueError('输入 required 须为 boolean')
        if not isinstance(role['names'],list) or not role['names'] or any(not isinstance(n,str) or n in ('.','..') or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',n) for n in role['names']): raise ValueError('输入产物名称无效')
        if type(role['max_bytes']) is not int or not 0 < role['max_bytes'] <= 1024**4: raise ValueError('输入大小上限无效')
    if len({r['role'] for r in roles}) != len(roles): raise ValueError('输入角色重复')
    if not isinstance(manifest['evidence'],list) or any(not isinstance(s,str) for s in manifest['evidence']): raise ValueError('证据声明无效')
    modes=manifest.get('analysis_modes',[])
    if not isinstance(modes,list) or 'analysis_modes' in manifest and not modes:raise ValueError('分析模式须为非空列表')
    stages=set();ids=set();role_names={r['role'] for r in roles}
    for mode in modes:
        if not isinstance(mode,dict) or set(mode)!={'id','title','stages','input_roles','evidence'}:raise ValueError('分析模式字段无效')
        if not isinstance(mode['id'],str) or not ID.fullmatch(mode['id']) or mode['id'] in ids or not isinstance(mode['title'],str) or not mode['title'].strip():raise ValueError('分析模式名称或 ID 无效')
        for field in ('stages','input_roles','evidence'):
            if not isinstance(mode[field],list) or any(not isinstance(v,str) for v in mode[field]) or len(set(mode[field]))!=len(mode[field]):raise ValueError('分析模式列表无效')
        if not mode['stages'] or not mode['input_roles'] or set(mode['stages']) & stages or not set(mode['stages'])<=set(manifest['stages']) or not set(mode['input_roles'])<=role_names:raise ValueError('分析模式阶段重叠、越界或输入角色无效')
        stages.update(mode['stages']);ids.add(mode['id'])
    if modes and stages!=set(manifest['stages']):raise ValueError('分析模式须覆盖声明的计算阶段')
    execution = manifest['execution']
    if not isinstance(execution,dict) or not {'locations','timeout_seconds'} <= set(execution) or set(execution) - {'locations','timeout_seconds','preferred_location'} or not execution['locations'] or not set(execution['locations']) <= MODES or type(execution['timeout_seconds']) is not int or not 1 <= execution['timeout_seconds'] <= 86400:
        raise ValueError('运行位置或超时无效')
    if execution.get('preferred_location','local') not in MODES or ('preferred_location' in execution and execution['preferred_location'] not in execution['locations']):
        raise ValueError('优先运行位置须在支持列表中')
    deps = manifest['dependencies']
    if not isinstance(deps,list) or any(not isinstance(d,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.]*',d) for d in deps): raise ValueError('依赖模块名称无效')
    schema = manifest['options_schema']; _local_refs(schema)
    try:Draft7Validator.check_schema(schema)
    except Exception as exc:raise ValueError('参数 JSON Schema 无效：'+str(exc)[:1000]) from exc
    if schema.get('type') != 'object' or not isinstance(manifest['ui_schema'],dict): raise ValueError('选项需为 object JSON Schema')
    report_rules(manifest)
    rule=manifest['ui_schema'].get('ui:analysisChoices')
    if rule is not None:
        props=schema.get('properties',{})
        if not isinstance(rule,dict) or not isinstance(rule.get('items'),list) or not rule['items'] or rule.get('field') not in props:
            raise ValueError('分析入口声明无效')
        values=set()
        for item in rule['items']:
            if (not isinstance(item,dict) or not isinstance(item.get('value'),str) or item['value'] in values
                    or not isinstance(item.get('title'),str) or not isinstance(item.get('stages'),list)
                    or not item['stages'] or not set(item['stages'])<=set(manifest['stages'])):
                raise ValueError('分析入口名称、值或阶段无效')
            values.add(item['value'])
            for group in [item,*item.get('extras',[])]:
                if group is not item and props.get(group.get('field'),{}).get('type')!='boolean':
                    raise ValueError('附加文件需要布尔开关')
                for key in ('include','require','needs'):
                    if not isinstance(group.get(key,[]),list) or not set(group.get(key,[]))<=role_names:
                        raise ValueError('分析入口引用了无效的输入角色')
    if not isinstance(manifest['outputs'],list) or not set(manifest['outputs']) <= {'table','curve','image','file'}: raise ValueError('输出类型无效')
    revision = hashlib.sha256(b''.join(str(p.relative_to(root)).encode() + b'\0' + hashlib.sha256(p.read_bytes()).digest() for p in files)).hexdigest()
    result = {'manifest':manifest,'revision':revision,'root':root}
    _cache[key] = (signature,result)
    return result


def report_rules(manifest):
    ui=manifest.get('ui_schema') or {}
    if 'ui:projectArtifacts' not in ui:return []
    rules=ui['ui:projectArtifacts']
    if 'ui:projectArtifact' in ui or not isinstance(rules,list) or not 1<=len(rules)<=16:
        raise ValueError('多报告声明需要 1–16 个输入角色，不能与单报告声明混用')
    fields=set()
    for rule in rules:
        if not isinstance(rule,dict) or not all(isinstance(rule.get(k),str) and rule[k].strip() for k in ('field','producer','title','path')):
            raise ValueError('报告角色缺少字段、生产扩展、标题或路径')
        field=rule['field']
        if (field in fields or field not in manifest['options_schema'].get('properties',{})
                or rule.get('match') not in ('same_sources','project') or Path(rule['path']).is_absolute() or '..' in Path(rule['path']).parts):
            raise ValueError('报告角色重复、选项未声明或来源规则无效')
        spec=manifest['options_schema']['properties'][field]
        if spec.get('type')!='string' or spec.get('format')!='data-url':
            raise ValueError('报告角色必须对应 data-url 文件选项')
        if 'source_count' in rule and (type(rule['source_count']) is not int or rule['source_count']<1 or rule['match']!='same_sources'):
            raise ValueError('报告来源数量须与同源匹配规则一起声明')
        fields.add(field)
        keys=rule.get('identity_fields',{})
        if not isinstance(keys,dict) or not all(isinstance(k,str) and k and isinstance(v,str) and v for k,v in keys.items()):
            raise ValueError('报告科学身份字段须为名称到 JSON 字段路径的映射')
    return rules


def input_path(number, name):
    """One directory per ordered source, independent of sparse optional roles."""
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', name) or name in ('.', '..'):
        raise ValueError('输入产物名称无效')
    return f'inputs/source_{number:02d}/{name}'


def mode_manifest(manifest,sources):
    """Stage-selected input/evidence contract; no package-specific branches."""
    modes=manifest.get('analysis_modes')
    if not modes:return manifest
    chosen=[next((m for m in modes if s.get('stage') in m['stages']),None) for s in sources]
    if not chosen or any(m is None for m in chosen):raise ValueError('来源阶段没有适用的分析模式')
    mode=chosen[0]
    if any(m['id']!=mode['id'] for m in chosen):raise ValueError('一次分析请选择同一种模式的来源')
    result=copy.deepcopy(manifest)
    result['inputs']=[r for r in result['inputs'] if r['role'] in mode['input_roles']]
    result['evidence']=list(dict.fromkeys(manifest['evidence']+mode['evidence']))
    result['stages']=mode['stages']
    result['analysis_modes']=[copy.deepcopy(mode)]
    return result


def selected_manifest(manifest, sources, options):
    """A choice can add stage-optional inputs, never remove mandatory ones."""
    active=mode_manifest(manifest,sources)
    rule=active.get('ui_schema',{}).get('ui:analysisChoices')
    if not rule:return active
    allowed=set()
    required=set()
    prerequisites={}
    if options is not None:
        choice=next((c for c in rule['items'] if c['value']==options.get(rule['field'])),None)
        if not choice or any(s['stage'] not in choice['stages'] for s in sources):
            raise ValueError('分析内容与计算阶段不匹配，请重新选择分析入口')
        allowed.update(choice.get('include',[]))
        required.update(choice.get('require',[]))
        for group in choice.get('extras',[]):
            if options.get(group['field']) is True:
                if group.get('needs'):
                    roles={r['role']:r for r in active['inputs']}
                    if not set(group['needs'])<=roles.keys():raise ValueError('附加输入不属于当前计算阶段')
                    for name in group.get('include',[]):
                        prerequisites[name]=[roles[key] for key in group['needs']]
                allowed.update(group.get('include',[]))
                required.update(group.get('require',[]))
    inputs=[{**role,'required':True} if role['role'] in required else role
            for role in active['inputs'] if role.get('required',True) or role['role'] in allowed|required]
    inputs=[{**role,'_needs':prerequisites[role['role']]} if role['role'] in prerequisites and not role.get('required',True)
            else role for role in inputs]
    return {**active,'inputs':inputs}


def options_for(manifest, options):
    if not isinstance(options, dict):
        raise ValueError('参数须为有限 JSON 对象')
    schema = manifest['options_schema']
    fields = schema.get('properties', {})
    ordinary = {}
    file_data_size = 0
    for name, value in options.items():
        field = fields.get(name, {})
        if (isinstance(field, dict) and field.get('format') == 'data-url'
                and isinstance(value, str) and value.startswith('data:')):
            # File widgets encode bytes as a data URL inside the frozen options.
            field_limit = field.get('maxLength', MAX_OPTION_FILE_DATA)
            if len(value) > field_limit:
                raise ValueError(f'{field.get("title", name)}超过文件导入大小上限')
            file_data_size += len(value.encode('utf-8'))
        else:
            ordinary[name] = value
    if file_data_size > MAX_OPTION_FILE_DATA:
        raise ValueError('参数附件的编码内容合计超过 16 MiB')
    try:
        size = len(json.dumps(ordinary, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise ValueError('参数须为有限 JSON 对象') from exc
    if size > MAX_OPTION_JSON:
        raise ValueError('普通参数超过 64 KiB')
    errors = sorted(Draft7Validator(schema).iter_errors(options),key=lambda e:str(e.path))
    if errors:
        from .action_issues import ActionBlocked
        issues=[];seen=set()
        for error in errors[:8]:
            paths=[list(error.path)]
            if error.validator=='required' and isinstance(error.instance,dict):
                paths=[list(error.path)+[name] for name in error.validator_value if name not in error.instance]
            for path in paths:
                field='extension.options.'+'.'.join(map(str,path))
                if field in seen:continue
                seen.add(field)
                issues.append({'code':'extension.option','message':error.message,'level':'error','action':'edit',
                               'target':{'page':'results','subpage':'post','field':field}})
        raise ActionBlocked('参数不符合清单：' + '; '.join('.'.join(map(str,e.path)) + ': ' + e.message for e in errors[:8]),issues)
    for name,value in options.items():
        ui=(manifest.get('ui_schema') or {}).get(name)
        settings=ui.get('ui:options') if isinstance(ui,dict) else None
        if isinstance(settings,dict) and settings.get('control')=='interval' and value[0]>value[1]:
            from .action_issues import ActionBlocked
            message=fields[name].get('title',name)+'的下限不能大于上限'
            raise ActionBlocked(message,[dict(code='extension.interval',message=message,
                target=dict(page='results',subpage='post',field='extension.options.'+name+'.1'))])
    return options


def invoke(root, action, request=None, python=None, timeout=30):
    manifest = inspect_package(root)['manifest']
    argv = [python or sys.executable, str(inside(root,manifest['entrypoint'])),action]
    if request: argv += ['--request',str(request)]
    from .analysis_queue import subprocess_environment
    result = subprocess.run(argv,cwd=str(root),capture_output=True,text=True,timeout=timeout,env=subprocess_environment())
    if result.returncode: raise ValueError((result.stderr or result.stdout or '扩展非零退出')[-2000:])
    try: payload = json.loads(result.stdout)
    except ValueError: raise ValueError('扩展 CLI 须在 stdout 返回单个 JSON 回执')
    return payload


def doctor(receipt, refresh=False, python=None, background=False):
    from .extension_environments import resolve
    python=python or resolve(receipt['manifest']['id'])['python']
    try:modified=Path(python).stat().st_mtime_ns
    except OSError:modified=None
    key = (str(ROOT),receipt['revision'],python,modified)
    if not refresh and key in _doctor_cache: return _doctor_cache[key]
    if background:
        with _lock:
            if key not in _doctor_pending:
                _doctor_pending.add(key)
                def check():
                    try:doctor(receipt,python=python)
                    finally:
                        with _lock:_doctor_pending.discard(key)
                _doctor_executor.submit(check)
        return None
    with _lock:lock=_doctor_locks.setdefault(key,threading.Lock())
    with lock:
        if not refresh and key in _doctor_cache:return _doctor_cache[key]
        try:
            result = invoke(receipt['root'],'doctor',python=python,timeout=DOCTOR_TIMEOUT_SECONDS)
            if result.get('schema') != 'fpilot.extension-doctor.v2' or type(result.get('ready')) is not bool: raise ValueError('doctor 回执格式无效')
            result = doctor_result(result,python)
        except Exception as exc: result = {'schema':'fpilot.extension-doctor.v2','ready':False,'missing':[],'python':python,'reason':str(exc)[:1500]}
        _doctor_cache[key] = result
        return result


def warm_doctors():
    """Warm local environments once, off the UI request and without remote access."""
    from .extension_environments import resolve
    for row in catalog():
        if row.get('enabled') and 'local' in row.get('execution',{}).get('locations',[]):
            try:doctor(installed(row['id']),python=resolve(row['id'])['python'],background=True)
            except (ValueError,OSError):pass


def doctor_result(result,python):
    # Older portable helpers put the Python version in the python field.
    result=dict(result)
    old=result.get('python')
    if isinstance(old,str) and re.fullmatch(r'\d+\.\d+\.\d+',old):result.setdefault('python_version',old)
    result['python']=python
    return result


def bundle_ids():
    """Compatibility for older callers; optional packages are imported explicitly."""
    return []


def installed(key):
    if not isinstance(key,str) or not ID.fullmatch(key): raise ValueError('扩展 ID 无效')
    entry = registry()['installed'].get(key)
    if not entry: raise ValueError('扩展尚未安装或已卸载')
    root = ROOT / 'extensions-v2/packages' / entry['package']
    receipt = inspect_package(root)
    if receipt['manifest']['id'] != key or receipt['revision'] != entry['revision']: raise ValueError('安装包已变化，请重新导入')
    return {**receipt,'enabled':entry['enabled'],'doctor':entry['doctor']}


def public(receipt, item=None):
    return {**receipt['manifest'],'revision':receipt['revision'],'installed':bool(item),'enabled':bool(item and item['enabled']),
            'doctor':item['doctor'] if item else None}


def catalog():
    rows = {}
    for key, item in registry()['installed'].items():
        try: rows[key] = public(installed(key),item)
        except Exception as exc: rows[key] = {'id':key,'name':key,'installed':True,'enabled':False,'error':str(exc)}
    return list(rows.values())


def _recycle(item):
    old = ROOT/'extensions-v2/packages'/item['package']
    if old.exists():
        dest = ROOT/'extensions-v2/recycle'/uuid.uuid4().hex; dest.parent.mkdir(parents=True,exist_ok=True); shutil.move(str(old),str(dest))


def validate_controls(manifest):
    fields = manifest['options_schema'].get('properties', {})
    for key, ui in manifest['ui_schema'].items():
        settings = ui.get('ui:options') if isinstance(ui, dict) else None
        if not isinstance(settings, dict):
            continue
        if 'reuse' in settings and settings['reuse'] not in ('reset', 'copy'):
            raise ValueError(f'{key} 的 reuse 只能为 reset 或 copy')
        if 'unit' in settings and not isinstance(settings['unit'], str):
            raise ValueError(f'{key} 的单位须为字符串')
        if 'control' not in settings:
            continue
        kind = settings['control']
        if kind not in ('interval', 'vector', 'mesh'):
            raise ValueError(f'{key} 的 control 须为 interval、vector 或 mesh')
        field = fields.get(key, {})
        count = 2 if kind == 'interval' else 3
        item = field.get('items')
        labels = settings.get('labels', [])
        if ('labels' in settings and (not isinstance(labels, list) or len(labels) != count
                or not all(isinstance(v, str) and v.strip() for v in labels))):
            raise ValueError(f'{key} 须提供 {count} 个分量名称')
        if (field.get('type') != 'array' or field.get('minItems') != count or field.get('maxItems') != count
                or not isinstance(item, dict) or item.get('type') not in ('number','integer')
                or (kind == 'mesh' and (item['type'] != 'integer' or item.get('minimum',0) < 1))
                or not Draft7Validator(field).is_valid(field.get('default'))):
            raise ValueError(f'{key} 需要 {count} 个固定数值与有效默认值，网格须声明正整数')
        if kind == 'interval' and field['default'][0] > field['default'][1]:
            raise ValueError(f'{key} 的默认下限不能大于上限')


def require_independent_package(manifest):
    validate_controls(manifest)
    # Installed and frozen legacy packages still need to pass inspect_package.
    if {'ui:projectArtifact', 'ui:projectArtifacts'}.intersection(manifest['ui_schema']):
        raise ValueError('新扩展不能依赖分析报告。请移除 ui:projectArtifact(s)，改用 inputs 声明原始计算文件。')


def install_directory(path):
    receipt = inspect_package(Path(path))
    require_independent_package(receipt['manifest'])
    with _lock:
        key = receipt['manifest']['id']; name = key+'-'+uuid.uuid4().hex
        dest = ROOT/'extensions-v2/packages'/name; dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copytree(receipt['root'],dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        copied = inspect_package(dest)
        require_independent_package(copied['manifest'])
        environment = doctor(copied)
        value = registry(); old = value['installed'].get(key)
        value['installed'][key] = {'package':name,'revision':copied['revision'],'enabled':True,'doctor':environment}
        _save_registry(value)
        if old: _recycle(old)
    return public(copied,value['installed'][key])


def install_builtin(key):
    # Keep the old endpoint actionable for stale clients without implicitly
    # installing an archived source snapshot or changing an existing package.
    raise ValueError('请从 extensions 分支下载扩展 ZIP，或选择独立扩展目录导入')


def import_zip(encoded):
    try: raw = base64.b64decode(encoded,validate=True)
    except Exception: raise ValueError('ZIP 编码无效')
    if len(raw)>MAX_PACKAGE: raise ValueError('ZIP 超过 20 MiB')
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries)>1000 or sum(item.file_size for item in entries)>MAX_PACKAGE: raise ValueError('解压包超过限制')
            for item in entries:
                name = Path(item.filename)
                if name.is_absolute() or '..' in name.parts or (item.external_attr >> 16) & 0o170000 == 0o120000: raise ValueError('ZIP 含越界路径或符号链接')
            archive.extractall(root)
        manifests = list(root.rglob('extension.manifest.json'))
        if len(manifests)!=1: raise ValueError('ZIP 需包含唯一扩展清单')
        return install_directory(manifests[0].parent)


def enable(key, enabled):
    if type(enabled) is not bool: raise ValueError('启用状态须为布尔值')
    receipt = installed(key)
    with _lock:
        value=registry(); value['installed'][key]['enabled']=enabled; _save_registry(value)
    return public(receipt,value['installed'][key])


def recheck(key):
    receipt=installed(key); environment=doctor(receipt,refresh=True)
    with _lock:
        value=registry();value['installed'][key]['doctor']=environment
        _save_registry(value)
    return public(receipt,value['installed'][key])


def uninstall(key):
    if not isinstance(key,str) or not ID.fullmatch(key) or key not in registry()['installed']:
        raise ValueError('扩展尚未安装')
    with _lock:
        value=registry();item=value['installed'].pop(key);_save_registry(value);_recycle(item)
    return {'id':key,'uninstalled':True,'history_preserved':True}
