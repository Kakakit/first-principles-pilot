"""Scope a multi-structure review to the selected members and their input roots."""
def review_scope(project, node_ids, batch_id, max_parallel):
    if not isinstance(batch_id, str) or not batch_id or type(max_parallel) is not int or not 1 <= max_parallel <= 500:
        raise ValueError('请选择结构批次，并填写 1–500 的在途作业上限')
    nodes = {n['id']: n for n in project['nodes']}
    selected = set(node_ids)
    members = {}
    parents = {}
    for edge in project['edges']:
        parents.setdefault(edge['target'], []).append(edge['source'])
    for key in node_ids:
        node = nodes.get(key)
        tag = (node or {}).get('data', {}).get('batchMember')
        if not isinstance(tag, dict) or tag.get('batch') != batch_id or not isinstance(tag.get('member'), str) or not tag['member']:
            raise ValueError('所选计算节点不属于同一个结构批次')
        upstream = parents.get(key, [])
        if len(upstream) != 1:
            raise ValueError(node['data']['label']+' 须连接唯一的成员内上游')
        parent = nodes[upstream[0]]
        origin = parent['data'].get('batchMember') or {}
        if origin.get('batch') != batch_id or origin.get('member') != tag['member']:
            raise ValueError(node['data']['label']+' 的来源跨越结构成员，请修正连线')
        if parent['data']['kind'] != 'structure' and parent['id'] not in selected:
            raise ValueError(node['data']['label']+' 缺少所选上游步骤，请从成员首步开始选择')
        if parent['data']['kind']=='structure' and parents.get(parent['id']):
            raise ValueError('成员输入结构不能接收计算连线')
        members[tag['member']] = str(tag.get('name') or node['data']['label'])
    branches = components(project)
    included = {n['id'] for key in selected for n in branches[key]['nodes']}
    scoped = dict(project, nodes=[n for n in project['nodes'] if n['id'] in included],
                  edges=[e for e in project['edges'] if e['target'] in included and e['source'] in included])
    return scoped, dict(batch_id=batch_id, max_parallel=max_parallel, members=members)


def inflight(db, run_id, states):
    placeholders = ','.join('?' for _ in states)
    return db.execute("SELECT COUNT(*) FROM attempts WHERE state IN ("+placeholders+") "
                      "AND json_extract(body,'$.chain_run_id')=? AND COALESCE(json_extract(body,'$.quota_released'),0)=0",
                      (*states, run_id)).fetchone()[0]


def check_dispatch(db, record, active_states):
    """Run inside the same BEGIN IMMEDIATE as PREPARED -> DISPATCHING."""
    run_id = record.get('chain_run_id')
    if not run_id:
        return
    row = db.execute("SELECT state,json_extract(body,'$.structure_batch.max_parallel'),"
                     "json_extract(body,'$.plan_hash') FROM chain_runs WHERE id=?", (run_id,)).fetchone()
    if not row or row[1] is None:
        return
    state, limit, plan_hash = row
    if record.get('chain_plan_hash') != plan_hash:
        raise ValueError('批量步骤冻结计划已变化，请核查原运行')
    if not record.get('recovery_operation_id') and state != 'ACTIVE':
        raise ValueError('批量派发已暂停，请核查原运行')
    if inflight(db, run_id, active_states) >= limit:
        raise ValueError('本次批量授权的在途任务数已达上限；等待额度释放')


def components(project):
    """Keep the original connected branch for host ownership and file lineage."""
    neighbors = {n['id']:set() for n in project['nodes']}
    for edge in project['edges']:
        neighbors[edge['source']].add(edge['target'])
        neighbors[edge['target']].add(edge['source'])
    result = {}
    for key in neighbors:
        if key in result:
            continue
        group, pending = set(), [key]
        while pending:
            item = pending.pop()
            if item not in group:
                group.add(item)
                pending.extend(neighbors[item]-group)
        branch = dict(project, nodes=[n for n in project['nodes'] if n['id'] in group],
                      edges=[e for e in project['edges'] if e['target'] in group])
        for item in group:
            result[item] = branch
    return result
