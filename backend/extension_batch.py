"""Card-scoped batch review. Each confirmation still creates one ordinary v2 analysis."""
import hashlib
import json
from contextlib import closing
from functools import lru_cache

from . import extension_runs as runs, extension_preflight, calculation_nodes, project_sync
from .attempt_operations import locked
from .platform_runtime import exclusive_lock
from .storage import WorkspaceStore


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def receipt_path(project_id, card_id):
    return runs.ROOT / 'analysis-card-receipts' / (digest([project_id, card_id]) + '.json')


def receipts(payload):
    pid, ids = payload['project_id'], payload['card_ids']
    if not isinstance(ids, list) or len(ids) > 500 or not all(isinstance(i, str) for i in ids):
        raise ValueError('请选择项目内的分析卡片')
    result = {}
    for card_id in set(ids):
        path = receipt_path(pid, card_id)
        if not path.exists():
            continue
        try:
            entry = json.loads(path.read_text())
            record = runs.get(entry['analysis_id'])
            if (record['project_id'] != pid or record.get('batch_card_id') != card_id
                    or runs.inactive('analyses', record['id'], record)):
                raise ValueError('原记录不可用')
            result[card_id] = dict(analysis_id=record['id'], state=record['state'],
                                   extension_id=record['extension_id'], attempt_id=record['sources'][0]['attempt_id'])
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            result[card_id] = dict(state='UNKNOWN')
    return {'receipts': result}


@lru_cache(maxsize=1)
def snapshot(root, revision):
    # Only retain the graph. Avoid decoding every original POSCAR per card.
    doc = WorkspaceStore(root).read(revision)['workspace']
    return {p['id']: {'nodes': [{'id': n['id'], 'data': {k: v for k, v in n['data'].items()
                          if k in ('kind', 'extensionId', 'analysisBinding', 'batchMember', 'scanSpec')}}
                          for n in p['nodes']], 'edges': p['edges']} for p in doc['projects']}


def check_revision(pid, revision):
    if not project_sync.locally_executable(pid):
        raise ValueError('项目已交接或待核验，不能创建分析')
    with closing(WorkspaceStore(runs.ROOT).connect()) as db:
        current = db.execute('SELECT revision FROM current WHERE id=1').fetchone()
    if type(revision) is not int or not current or revision != current[0]:
        raise ValueError('工作区已变化，请重新读取并预检')


def resolve(payload):
    pid, cid, revision = payload['project_id'], payload['card_id'], payload['revision']
    check_revision(pid, revision)
    project = snapshot(runs.ROOT, revision).get(pid)
    if not project:
        raise ValueError('项目不可用')
    nodes = {n['id']: n for n in project['nodes']}
    card = nodes.get(cid, {}).get('data', {})
    if card.get('kind') != 'analysis' or not card.get('extensionId') or card['extensionId'] != payload['extension_id']:
        raise ValueError('分析卡或扩展已变化，请重新选择')
    if payload.get('extension_revision') and runs.p.installed(card['extensionId'])['revision'] != payload['extension_revision']:
        raise ValueError('扩展版本已变化，请刷新回执与来源')
    binding = card.get('analysisBinding') or {}
    if binding.get('resultId') or binding.get('runIds') or receipt_path(pid, cid).exists():
        raise ValueError('已有分析记录或创建回执，请核对原运行')
    incoming = {}
    for edge in project['edges']:
        incoming.setdefault(edge['target'], []).append(edge['source'])
    member = card.get('batchMember')
    def belongs(node_id):
        tag = nodes[node_id]['data'].get('batchMember') or {}
        return not member or all(tag.get(k) == member.get(k) for k in ('batch', 'member'))

    parents = incoming.get(cid, [])
    if (binding.get('report') or binding.get('reports') or 'upstream_artifact' in payload
            or 'upstream_artifacts' in payload or any(nodes[i]['data']['kind'] == 'analysis' for i in parents)):
        raise ValueError('旧版报告依赖不能批量运行，请将分析卡复制到原始计算节点并核对参数。')
    allowed = {i for i in parents if belongs(i)}
    raw = payload['sources']
    if not isinstance(raw, list) or not 1 <= len(raw) <= runs.p.MAX_SOURCES:
        raise ValueError('请选择有效的计算来源')
    for index, source in enumerate(raw):
        if not isinstance(source, dict) or source.get('kind') != 'attempt':
            raise ValueError('批量后处理需要已完成的计算运行')
        record = runs.ex.get(source['attempt_id'])
        owner = calculation_nodes.owner(record)
        if record.get('project_id') != pid or record['state'] != 'COMPLETED' or record.get('recycled'):
            raise ValueError('计算运行不可用或尚未完成')
        if not index:
            if binding.get('attemptId') and binding['attemptId'] != record['id']:
                raise ValueError('已指定的运行发生变化，请回到分析卡修改')
            if (member or allowed) and owner not in allowed:
                raise ValueError('主计算来源与卡片连线或结构成员不符')
            if owner in nodes and runs._stage(record)[0] != calculation_nodes.kind(nodes[owner], project):
                raise ValueError('运行阶段与当前上游不符')
    params = {k: payload[k] for k in ('extension_id', 'project_id', 'location', 'alias', 'sources', 'runtime_python')
              if k in payload}
    params['options'] = dict(payload['options'])
    params['run_note'] = runs.run_note(payload.get('run_note',card.get('note','')))
    return params


def check_busy(params):
    for row in runs.history(params['project_id'], params['sources'][0]['attempt_id']):
        if row['extension_id'] == params['extension_id'] and row['state'] not in ('COMPLETED', 'FAILED', 'NOT_APPLICABLE'):
            raise ValueError('该来源已有进行中、暂停或回执未知的同类分析，请先核对原运行')


def inspect(payload):
    params = resolve(payload)
    check_busy(params)
    for source in params['sources']:
        listing = runs.artifacts.listing(source['attempt_id'])
        if listing.get('needs_refresh') and listing.get('host_state') == 'READY' and not listing.get('refreshing'):
            runs.artifacts.refresh(source['attempt_id'])
    result = extension_preflight.preflight(params)
    if result.get('status') not in ('APPLICABLE', 'BASIC') or not result.get('preview_id'):
        return {'status': result['status'], 'reason': result.get('reason', '预检没有返回有效预览')}
    token = digest([payload, result['preview_id']])
    runs.p.atomic_json(runs.ROOT / 'analysis-batch-reviews' / (token + '.json'),
                       {'preview_id': result['preview_id']})
    return {**result, 'review_id': token}


def confirm(body):
    payload = body['request']
    pid, cid = payload['project_id'], payload['card_id']
    path = receipt_path(pid, cid)
    path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(path.with_suffix('.lock')) as acquired:
        if not acquired:
            raise ValueError('该卡片正在创建分析，请稍后核对回执')
        if path.exists():
            raise ValueError('该卡片已有创建回执，请核对原运行，勿重复启动')
        token = digest([payload, body['preview_id']])
        if token != body.get('review_id') or not (runs.ROOT / 'analysis-batch-reviews' / (token + '.json')).is_file():
            raise ValueError('批量预检与本次选择不符，请重新预检')
        with locked({s['attempt_id'] for s in payload['sources']}):
            params = resolve(payload)
            check_busy(params)
            def reserve(record):
                check_revision(pid, payload['revision'])
                record['batch_card_id'] = cid
                # Reserve before publishing the queued record. A lost API reply or
                # interrupted write must never authorize a second launch.
                runs.p.atomic_json(path, {'analysis_id': record['id']})
            try:
                return runs._start({**params, 'preview_id': body['preview_id']}, before_save=reserve)
            except (ValueError, KeyError, TypeError, OSError):
                if path.exists():
                    return {'state': 'UNKNOWN'}
                raise
