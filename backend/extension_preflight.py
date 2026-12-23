"""Read bounded input samples for an explicitly selected installed extension."""
import base64
import json
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import extension_runs as runs, remote_cache, remote_paths
from .analysis_queue import subprocess_environment

SAMPLE_LIMIT = 512 * 1024
TOTAL_LIMIT = 2 * 1024 * 1024


def sample(source, fact, length):
    if source['kind'] == 'structure':
        return source['poscar'].encode()[-length:]
    path = remote_paths.shell_path(source['remote_root'].rstrip('/') + '/' + fact['name'])
    modified = int(datetime.fromisoformat(fact['modified_at']).timestamp())
    identity = shlex.quote(f"{fact['size_bytes']}:{modified}")
    verify = f'test -f {path} && test ! -L {path} && test "$(stat -c %s:%Y -- {path})" = {identity}'
    command = f'set -e\nset -o pipefail\n{verify} || exit 7\ntail -c {length} -- {path} | base64 -w0\n{verify} || exit 7'
    response = runs.ex.ssh(source['alias'], command, timeout=20, stdout_limit=2 * length + 1024, mutating=False)
    if response.get('exit_code') != 0:
        raise ValueError('无法读取来源样本，请核对连接并刷新文件清单。' + response.get('stderr', '')[-200:])
    raw = base64.b64decode(response['stdout'].strip(), validate=True)
    if len(raw) != length:
        raise ValueError('来源样本长度已变化，请刷新文件清单。')
    return raw


def probe(receipt, sources, options, python, runtime_python=None):
    root = Path(receipt['root'])
    config = root / 'preflight.json'
    if not config.is_file():
        return {'status':'BASIC','reason':'已核对环境和输入清单。此版本将在运行时检查文件内容。'}
    role_name = json.loads(config.read_text())['sample_role']
    manifest = runs.p.selected_manifest(receipt['manifest'], sources, options)
    role = next((r for r in manifest['inputs'] if r['role'] == role_name), None)
    samples = []
    remaining = TOTAL_LIMIT
    if role:
        for source in sources[:8]:
            fact = runs.selected_input(role, source)
            if fact is None:
                continue
            length = min(fact['size_bytes'], SAMPLE_LIMIT, remaining)
            if length <= 0:
                break
            data = sample(source, fact, length)
            remaining -= length
            samples.append({'id':source['id'],'stage':source['stage'],'complete':length == fact['size_bytes'],
                            'roles':[r['role'] for r in manifest['inputs'] if runs.selected_input(r,source)],
                            'text':data.decode('utf-8', errors='replace')})
    request = {'samples':samples,'source_count':len(sources),'options':options}
    if role_name is None:
        # Parameter-only previews use frozen metadata, without extra source reads.
        request['input_summaries'] = [source.get('input_summary') or {} for source in sources]
        request['python'] = runtime_python or python
    completed = subprocess.run([python, str(root / 'scripts/preflight.py')], input=json.dumps(request),
                               capture_output=True, text=True, timeout=15, check=True, env=subprocess_environment(1))
    result = json.loads(completed.stdout)
    if result.get('status') not in ('BASIC','APPLICABLE','NOT_APPLICABLE') or not isinstance(result.get('reason'), str):
        raise ValueError('扩展预检回执格式无效')
    return result


def preflight(payload):
    p = runs.p
    receipt = p.installed(payload['extension_id'])
    if not receipt['enabled']:
        raise ValueError('扩展已停用')
    manifest = receipt['manifest']
    options = runs.independent_options(payload, manifest)
    sources = runs.describe_sources(payload['sources'], payload.get('project_id'))
    location = payload.get('location','local')
    for source in sources:
        if source.get('host_state') in ('COOLDOWN','PAUSED'):
            return {'status':'CHECK_ERROR','reason':'来源服务器连接已暂停或正在冷却。请在服务器设置中恢复连接后重新检查。'}
    reasons = runs.blockers(manifest, sources, location, options)
    if reasons:
        return {'status':'BLOCKED','reason':'；'.join(reasons)}
    runtime = runs.environments.resolve(manifest['id'], location, payload.get('alias',''))
    runs.environments.expected(runtime, payload)
    if location=='ssh' and any(s.get('alias') and s['alias'] != runtime['alias'] for s in sources):
        return {'status':'BLOCKED','reason':'请选择来源所在服务器的运行环境。'}
    plan = runs.analysis_plan(payload, receipt, sources, options, runtime)
    binding = runs.preview_binding(plan, manifest)
    binding['project'] = payload.get('project_id')
    from .site_registration import connection_identity
    aliases = sorted({s['alias'] for s in sources if s.get('alias')} | ({runtime['alias']} if location=='ssh' else set()))
    identity = remote_cache.key('preflight-inputs-v3',[binding, [connection_identity(a) for a in aliases],
                                [[s.get('stage'),s.get('state'),s.get('evidence')] for s in sources]])
    with remote_cache.singleflight('extension-preflight', identity):
        cached = remote_cache.read('extension-preflight', identity, max_age=120)
        if cached and not payload.get('refresh') and (not cached.get('preview_id') or (runs.ROOT/'analysis-previews'/(cached['preview_id']+'.json')).is_file()):
            return cached
        env = (p.doctor(receipt, python=runtime['python'], refresh=bool(payload.get('refresh'))) if location=='local' else
               runs.remote.doctor(receipt,runtime,refresh=bool(payload.get('refresh'))))
        if not env.get('ready'):
            return {'status':'CHECK_ERROR','reason':'请核对所选运行环境。' + '、'.join(env.get('missing') or [env.get('reason') or '未取得检查回执'])}
        try:
            result = probe(receipt, sources, options, runtime['python'] if location=='local' else sys.executable, runtime['python'])
        except subprocess.CalledProcessError as exc:
            if location == 'ssh' and 'ModuleNotFoundError:' in (exc.stderr or ''):
                result = {'status':'BASIC','reason':'远端运行环境已核对。本机缺少读取样本所需的模块，将在远端运行时核对完整内容。'}
            else:
                return {'status':'CHECK_ERROR','reason':'扩展预检未完成。' + (exc.stderr or '')[-350:]}
        if result['status'] != 'NOT_APPLICABLE':
            preview = runs.preview_plan(plan, manifest, compact=True)
            result.update(preview_id=preview['preview_id'],script=preview.get('script'))
            result['files'], fallback_bytes = delivery_summary(binding, manifest)
            if fallback_bytes:
                result['reason'] += (f" 若无法链接或写时复制，服务器将在分析目录创建哈密顿量独立副本"
                                     f"（约 {fallback_bytes / 1024**2:.1f} MiB）。")
        return remote_cache.write('extension-preflight', identity, result)


def delivery_summary(binding, manifest):
    """Describe exactly the selected files without opening them or probing the server."""
    titles = {r['role']: r['title'] for r in manifest['inputs']}
    lines, fallback = [], {}
    for number, source in enumerate(binding['sources'], 1):
        for role, item in source['inputs'].items():
            label = f"来源 {number} · {titles[role]}"
            if not item:
                lines.append(label + ' · 可选，未提供')
                continue
            path = runs.p.input_path(number, item['name'])
            if source['kind'] == 'structure':
                method = '结构快照'
            elif binding['location'] == 'local':
                method = '回传本机'
            elif source.get('external'):
                method = '服务器独立副本（保留外部原件）'
            elif runs.remote.hamiltonian_copy_fallback(item):
                method = '优先只读复用，可在服务器独立复制'
                fallback[path] = item['size_bytes']
            elif runs.remote.linked_input(item):
                method = '需只读链接或写时复制，准备时核验'
            else:
                method = '服务器独立副本'
            size = item['size_bytes']
            display = f'{size/1024**2:.1f} MiB' if size >= 1024**2 else f'{size:,} B'
            lines.append(f'{label} · {path} · {display} · {method}')
    return lines, sum(fallback.values())
