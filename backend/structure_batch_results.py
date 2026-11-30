"""Read frozen batch membership and the existing local result cache."""
from contextlib import closing
from . import chain_runs, execution, recycle, result_overview, source_contracts


def plans(project_id, batch_id):
    with closing(chain_runs.database()) as db:
        rows = db.execute("SELECT id,state,json_extract(body,'$.created_at'),json_extract(body,'$.reason') "
                          "FROM chain_runs WHERE project_id=? AND json_extract(body,'$.structure_batch.batch_id')=? "
                          "ORDER BY rowid DESC", (project_id,batch_id)).fetchall()
    return [dict(id=key,state=state,created_at=at,reason=reason) for key,state,at,reason in rows
            if not recycle.inactive('chains',key,{'project_id':project_id})]


def read(project_id, batch_id, run_id):
    run=chain_runs.get(run_id)
    batch=run.get('structure_batch') or {}
    if run['project_id']!=project_id or batch.get('batch_id')!=batch_id or recycle.inactive('chains',run_id,run):
        raise ValueError('该计划不属于当前结构批次或已移入回收站')
    members={key:dict(member_id=key,name=name,formula=None,steps=[]) for key,name in batch['members'].items()}
    for node in run['project']['nodes']:
        data=node['data']
        tag=data.get('batchMember') or {}
        if data['kind']=='structure' and tag.get('batch')==batch_id and tag.get('member') in members:
            members[tag['member']]['formula']=(data.get('structure') or {}).get('formula')
    ids=[s.get('final_attempt_id') or s.get('attempt_id') for s in run['steps']]
    keys=list({key for key in ids if key})
    records={}
    if keys:
        with closing(execution.db()) as db:
            sql='SELECT id,body FROM attempts WHERE id IN ('+','.join('?' for _ in keys)+')'
            records={key:execution.read_record(body) for key,body in db.execute(sql,keys)}
    for step in run['steps']:
        row=dict(node_id=step['node_id'],stage=step['stage'],label=step['label'],plan_state=step['state'],
                 reason=step.get('blocker') or step.get('waiting_reason'),attempt_id=None,
                 attempt_state=None,scheduler_state=None,program_done=None,electronic=None,ionic=None,
                 energy=None,energy_per_atom=None,job_id=None,host=None)
        members[step['member_id']]['steps'].append(row)
        key=step.get('final_attempt_id') or step.get('attempt_id')
        if not key:
            continue
        record=records.get(key)
        if not record or recycle.inactive('attempts',key,record):
            row['reason']='原运行记录不可读'
            row['lineage_error']=True
            continue
        if (record.get('project_id')!=project_id or record.get('chain_run_id')!=run_id
                or record.get('chain_step_id')!=step['node_id'] or record.get('chain_plan_hash')!=run['plan_hash']):
            row['reason']='原运行与冻结计划的来源不匹配'
            row['lineage_error']=True
            continue
        evidence=record.get('evidence') or {}
        cache=result_overview.read_cache(record) or {}
        metrics=cache.get('row',{}).get('metrics') or {}
        numbers=[evidence.get(k) for k in ('last_delta_e','last_delta_eps','ediff_value')]
        electronic=None
        if all(n is not None for n in numbers) or (all(n is None for n in numbers) and
                isinstance(evidence.get('ediff_reached'),bool) and evidence.get('ediff_source')!='OUTCAR_MARKER'):
            electronic=source_contracts.electronic(evidence)
        row.update(attempt_id=key,attempt_state=record['state'],scheduler_state=evidence.get('scheduler_state'),
                   job_id=record.get('job_id'),host=(record.get('config') or {}).get('alias'),
                   program_done=evidence.get('vasp_timing'),electronic=electronic,
                   ionic=evidence.get('ionic_converged',evidence.get('ionic_accuracy')) if step['stage']=='relax' else None,
                   checked_at=cache.get('checked_at'),metrics_error=cache.get('row',{}).get('error'))
        for name,unit in [('energy','eV/cell'),('energy_per_atom','eV/atom')]:
            value=metrics.get(name)
            if isinstance(value,dict) and value.get('unit')==unit:
                row[name]=value
    return dict(project_id=project_id,batch_id=batch_id,run_id=run_id,created_at=run['created_at'],
                state=run['state'],members=list(members.values()))
