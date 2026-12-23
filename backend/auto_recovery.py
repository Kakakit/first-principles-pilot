"""Opt-in, local, bounded recovery grants for one frozen chain or scan.

Only the full worker allocates retries. Each reservation binds one original
attempt to one reviewed operation and one new attempt. Never transfer grants
via a project snapshot and never refund a reservation on an uncertain receipt.
"""
import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from typing import Literal
from pydantic import Field

from . import execution as ex, execution_control as control, failure_rules as rules
from . import chain_runs, scans, task_recovery as recovery, recycle
from .platform_runtime import exclusive_lock

TABLES={'chains':'chain_runs','scans':'scan_batches'}
MODULES={'chains':chain_runs,'scans':scans}
TERMINAL={'C','F','COMPLETED','FAILED','TIMEOUT','NODE_FAIL','OUT_OF_MEMORY','PREEMPTED','BOOT_FAIL','DEADLINE'}
WINDOW_SECONDS=600


class Options(rules.StrictModel):
    confirm: Literal[True]
    rule_ids: list[str] = Field(min_length=1,max_length=100)
    budget: int = Field(ge=1,le=1000)
    threshold: int = Field(ge=2,le=1000)
    priority: Literal['original','recovery']
    allow_restart: bool = False


def safe_patch(rule):
    """Reject hidden statements, changes of electronic model and scan coordinates."""
    if rule['stage']=='wannier90':
        return rules.window_tags(rule['patch'])
    result={}
    for line in rule['patch'].splitlines():
        if not line.strip():continue
        match=re.fullmatch(r'\s*(NELM|NSW|ALGO)\s*=\s*([a-zA-Z0-9]+)\s*',line,re.I)
        if not match:raise ValueError('自动修改仅支持 NELM、NSW、ALGO，每行一个赋值')
        key,val=match[1].upper(),match[2].upper()
        if key=='ALGO':
            if val not in ('NORMAL','FAST','VERYFAST','ALL','DAMPED'):
                raise ValueError('ALGO 不在自动恢复支持范围内')
        elif not val.isdigit() or not 1<=int(val)<=100000:
            raise ValueError(key+' 应为 1–100000 的整数')
        if key=='NSW' and rule['stage']!='relax':
            raise ValueError('自动修改 NSW 仅适用于 RELAX 规则')
        if key in result:raise ValueError('重复修改 '+key)
        result[key]=val
    return result


def _binding(value):
    return scans.digest([value['project_id'],value['id'],value.get('plan_hash') or value.get('case_table_hash'),
                         value['authorization'],value['failure_policy']])


def _grant(value):
    return (value.get('failure_policy') or {}).get('auto_grant')


def issue(value,kind,request):
    if request is None:return
    if not isinstance(request,dict) or request.get('confirm') is not True:
        raise ValueError('请单独确认本次自动恢复授权')
    options=Options.model_validate(request)
    policy=value.get('failure_policy')
    if not policy or not value.get('authorization'):raise ValueError('自动恢复需要已选择的方案与本次计算授权')
    auth=value['authorization']
    if auth['config'].get('scheduler','pbs').lower() not in ('pbs','slurm'):
        raise ValueError('自动恢复仅支持 PBS 和 Slurm')
    if kind=='scans' and (not auth.get('candidates') or not auth.get('max_parallel')):
        raise ValueError('自动恢复需要明确的候选节点与批次在途上限')
    from .wannier_scans import is_window
    window=kind=='scans' and is_window(value)
    selected={r['id']:r for r in policy['plan']['rules'] if r['enabled'] and r['action']=='review'
              and (r['stage']=='wannier90')==window}
    if len(set(options.rule_ids))!=len(options.rule_ids) or set(options.rule_ids)-selected.keys():
        raise ValueError('请逐条选择适用于本次任务的已启用重算规则')
    for key in options.rule_ids:
        rule=selected[key]
        safe_patch(rule)
        if rule['restart'] not in ('keep','new') and not options.allow_restart:
            raise ValueError('请明确授权复用本次未收敛或异常运行的文件')
    grant=dict(id=uuid.uuid4().hex,kind=kind,target_id=value['id'],project_id=value['project_id'],
               issued_at=ex.now(),**options.model_dump())
    policy.update(execution='bounded',auto_grant=grant)
    scope={i['id']:i['bundle_id'] for i in recovery.entries(kind,value) if not i.get('reuse')}
    ledger=dict(binding=_binding(value),scope=scope,used={},observed={},blocked={},events=[],generation=0)
    with closing(ex.db()) as db:
        db.execute('CREATE TABLE IF NOT EXISTS auto_recovery (id TEXT PRIMARY KEY,state TEXT,grant_json TEXT,body TEXT)')
        db.execute('INSERT INTO auto_recovery VALUES(?,?,?,?)',
                   (grant['id'],'ACTIVE',json.dumps(grant),json.dumps(ledger)))
        db.commit()


def _load(db,grant):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='auto_recovery'").fetchone():
        raise ValueError('未找到本机授权')
    row=db.execute('SELECT state,grant_json,body FROM auto_recovery WHERE id=?',(grant['id'],)).fetchone()
    if not row or json.loads(row[1])!=grant:raise ValueError('本机授权与冻结版本不符')
    return row[0],json.loads(row[2])


def _store(db,grant,state,ledger):
    db.execute('UPDATE auto_recovery SET state=?,body=? WHERE id=?',
               (state,json.dumps(ledger,ensure_ascii=False),grant['id']))
    db.commit()


def _event(ledger,message):
    ledger['events']=(ledger['events']+[dict(at=ex.now(),message=control.redact(message)[:400])])[-50:]


def _active(db,grant):
    state,ledger=_load(db,grant)
    if state!='ACTIVE':raise ValueError('自动恢复已暂停或撤销')
    row=db.execute('SELECT body FROM '+TABLES[grant['kind']]+' WHERE id=?',(grant['target_id'],)).fetchone()
    value=json.loads(row[0]) if row else {}
    if (not value.get('authorization') or _grant(value)!=grant or ledger['binding']!=_binding(value)
            or value.get('state') not in ('ACTIVE','BLOCKED','COMPLETE') or value.get('local_cleanup_blocker')
            or value.get('snapshot_pause_reason') or value.get('initial_dispatch',{}).get('state')=='IN_PROGRESS'):
        raise ValueError('原计划已暂停、已变更或不在本机授权范围内')
    return value,ledger


def _receipt(parent,ticket):
    op=recovery.reference(ticket['operation'])
    info=next(iter(op['items']),{})
    state=info.get('dispatch_state')
    reason=info.get('error') or info.get('waiting_reason')
    if op['state'] in ('PREVIEW','MISSING'):
        reason='预留后操作未完成，请人工核查'
    return dict(parent=parent,attempt=ticket['attempt'],operation=ticket['operation'],rule=ticket['rule'],
        state={'SENT':'已派发','PENDING':'等待派发','SUPERSEDED':'已停止','UNCERTAIN':'回执待核查','FAILED':'未成功'}.get(state,'需核查'),
        reason=reason)


def status(value):
    grant=_grant(value)
    if not grant:return None
    try:
        with closing(ex.db()) as db:
            state,ledger=_load(db,grant)
        if ledger['binding']!=_binding(value) or value.get('snapshot_pause_reason'):
            raise ValueError('计划身份已变化')
        return dict(grant=grant,state=state,used=len(ledger['used']),events=ledger['events'][-12:],
                    blocked=ledger['blocked'],paused=value.get('state')=='PAUSED',
                    reservations=[_receipt(k,v) for k,v in ledger['used'].items()])
    except (KeyError,ValueError):
        return dict(grant=grant,state='UNAVAILABLE',used=0,events=[],blocked={},reservations=[])


def change(project_id,kind,target_id,grant_id,action):
    value=recovery.container(kind,target_id,project_id)
    grant=_grant(value)
    if not grant or grant['id']!=grant_id or grant['kind']!=kind:raise ValueError('请选择原授权')
    with closing(ex.db()) as db:
        db.execute('BEGIN IMMEDIATE')
        state,ledger=_load(db,grant)
        if state=='REVOKED':raise ValueError('本次授权已撤销，不可重新开启')
        if state=='FINISHED' and action!='revoke':raise ValueError('本次授权已结束')
        if action=='resume':
            if state not in ('PAUSED','TRIPPED') or value['state']=='PAUSED' or value.get('snapshot_pause_reason'):
                raise ValueError('请先检查并恢复原计划')
            if state=='TRIPPED':ledger['generation']+=1
            state='ACTIVE'
        elif action=='pause' and state=='ACTIVE':state='PAUSED'
        elif action=='revoke':state='REVOKED'
        else:raise ValueError('自动恢复状态已变化，请刷新')
        _event(ledger,{'pause':'用户暂停自动恢复','resume':'用户确认继续自动恢复','revoke':'用户撤销授权'}[action])
        _store(db,grant,state,ledger)
    if action=='revoke':
        # Revocation already won the durable gate. Release queued items for
        # manual review without cancelling jobs that crossed it earlier.
        for ticket in ledger['used'].values():
            _release(ticket)
    return status(value)


def finish_if_revoked(op):
    # A revoke may have arrived while the operation lock was held.
    with closing(ex.db()) as db:
        state,ledger=_load(db,op['auto_grant'])
    if state=='REVOKED':
        _release(ledger['used'][op['items'][0]['attempt_id']])


def _release(ticket):
    key=ticket['operation']
    with exclusive_lock(recovery.path(key).with_suffix('.lock')) as owned:
        if not owned:return
        op=recovery.reference(key)
        if op['state']!='CONFIRMED':return
        info=op['items'][0]
        try:record=ex.get(ticket['attempt'])
        except ValueError:record=None
        if record and record['state']!='PREPARED':return
        if info['dispatch_state']=='PENDING':
            info.update(dispatch_state='SUPERSEDED',waiting_reason='自动授权已撤销，未派发')
            op.update(state='FINISHED',finished_at=ex.now())
            recovery.save(op)


def _evidence(record):
    return scans.digest([record['id'],record['bundle_id'],record['state'],record.get('job_id'),
                         record.get('evidence'),record.get('cancellation'),record.get('config'),
                         record.get('final_incar'),record.get('rule_history'),record.get('node'),record.get('script_sha256')])


def _eligible(value,ledger,item,record,rule):
    grant=_grant(value)
    if rule['id'] not in grant['rule_ids'] or item['id'] not in ledger['scope']:
        raise ValueError('超出选定的规则或任务范围')
    if (not record.get('job_id') or record['state'] not in ('FAILED','COMPLETED') or
            str((record.get('evidence') or {}).get('scheduler_state')).rstrip('+') not in TERMINAL
            or (record.get('cancellation') or {}).get('state') not in (None,'REJECTED')):
        raise ValueError('缺少明确的调度终态或有取消记录，仅供人工处理')
    original=value['authorization']['config']
    if (record['config']['alias']!=original['alias'] or
            record['config'].get('scheduler','pbs')!=original.get('scheduler','pbs') or
            record.get('remote_workspace_root') and record['config'].get('remote_workspace_root')!=record['remote_workspace_root']):
        raise ValueError('服务器偏离原授权')
    if record.get('recovery_operation_id'):
        if not any(t['attempt']==record['id'] and t['bundle']==record['bundle_id'] and t['item']==item['id']
                   for t in ledger['used'].values()):
            raise ValueError('此项已转为手动恢复')
    elif ledger['scope'][item['id']]!=record['bundle_id']:
        raise ValueError('输入版本超出授权')
    if record.get('retry_of') or item.get('derived_from_case_id'):raise ValueError('派生运行需人工审阅')
    if grant['kind']=='scans' and record.get('scan_case_table_hash')!=value['case_table_hash']:
        raise ValueError('迭代来源不匹配')
    if grant['kind']=='chains' and item['state']!='BLOCKED':
        raise ValueError('计算链尚未完成审核')
    tags=safe_patch(rule)
    if rule['restart'] not in ('keep','new','checkpoint'):
        from .source_contracts import FIXED,actual_inputs
        manifest,_=actual_inputs(record)
        if manifest['stage'] in FIXED or manifest.get('poscar_scan'):
            raise ValueError('固定电荷阶段或结构扫描不可自动改用异常来源')
    if any(p.get('key','').upper() in tags for p in item.get('parameters',[])):
        raise ValueError('禁止自动修改扫描坐标')
    from .workbench_settings import assert_current
    auth=value['authorization']
    settings=auth.get('settings_snapshots',{}).get(item['id']) if grant['kind']=='chains' else auth.get('settings_snapshot')
    if not settings:raise ValueError('缺少原服务器身份快照')
    assert_current(settings)
    resource=auth['resources'][item['id']] if grant['kind']=='chains' else auth
    node=rule['node'] or record.get('node')
    candidate=next((c for c in resource.get('candidates',[]) if c['node']==node),None)
    if not candidate:raise ValueError('节点不在原候选池')
    if rule['cores'] and rule['cores']!=(candidate.get('cores') or candidate['profile'].get('ppn') or candidate['profile'].get('ntasks')):
        raise ValueError('核数与所选节点的原授权不符')
    return candidate


def _verify_script(info,candidate,rule):
    script=info['script']
    # Verify against the originally reviewed candidate, allowing only an
    # explicitly requested replacement of its scheduler time directive.
    if rule['walltime']:
        old=candidate['profile'].get('walltime')
        if not old:raise ValueError('原时限无法核对')
        pattern=r'(?m)^(#(?:PBS|SBATCH)\s+[^\n]*?(?:walltime=|--time[= ]|-t ))'+re.escape(rule['walltime'])+r'(?=\s|,|$)'
        script,n=re.subn(pattern,lambda m:m[1]+old,script)
        if not n:raise ValueError('脚本未体现授权的时限')
    if not info['window']:
        marker=ex.with_exit_trap('',info['config']['scheduler'])
        script=script.replace(marker,'',1)
    if hashlib.sha256(script.encode()).hexdigest()!=candidate['script_sha256']:
        raise ValueError('脚本偏离本次批准的候选节点预览')


def _operation_digest(op):
    info=op['items'][0]
    return scans.digest([op['id'],op['kind'],op['target_id'],op['project_id'],op['rule_review'],
                         {k:info.get(k) for k in ('id','attempt_id','attempt_key','new_bundle_id','config','node','cores','template_id','script')}])


def reserve(op,value):
    """Called under the same parent lock as manual confirmation, before CONFIRMED."""
    grant=op['auto_grant']
    info=op['items'][0]
    key=info['attempt_id']
    record=ex.get(key)
    rule=op['rule_review']['decision']['rule']
    with closing(ex.db()) as db:
        db.execute('BEGIN IMMEDIATE')
        latest,ledger=_active(db,grant)
        if key in ledger['used'] or key in ledger['blocked'] or len(ledger['used'])>=grant['budget']:
            raise ValueError('本项已处理或追加预算已用尽')
        item=next(i for i in recovery.entries(op['kind'],latest) if i['id']==info['id'])
        if item.get('attempt_id')!=key or value['revision']!=latest['revision']:raise ValueError('计划已更新')
        candidate=_eligible(latest,ledger,item,record,rule)
        _verify_script(info,candidate,rule)
        ledger['used'][key]=dict(item=item['id'],attempt=info['attempt_key'],operation=op['id'],
            bundle=info['new_bundle_id'],rule=rule['name'],evidence=_evidence(record),digest=_operation_digest(op))
        _event(ledger,'预留第 '+str(len(ledger['used']))+' 次 · '+info['label']+' · '+rule['name'])
        _store(db,grant,'ACTIVE',ledger)


def check(db,op,record=None):
    """Repeat inside PREPARED -> DISPATCHING, serialized with pause and revoke."""
    grant=op['auto_grant']
    value,ledger=_active(db,grant)
    info=op['items'][0]
    ticket=ledger['used'].get(info['attempt_id'])
    if not ticket or ticket['digest']!=_operation_digest(op):raise ValueError('自动恢复预览或授权已变化')
    source=db.execute('SELECT body FROM attempts WHERE id=?',(info['attempt_id'],)).fetchone()
    if not source or ticket['evidence']!=_evidence(ex.read_record(source[0])):
        raise ValueError('原任务证据已变化，需重新核查')
    item=next((i for i in recovery.entries(op['kind'],value) if i['id']==info['id']),None)
    if (not item or item.get('recovery_operation_id')!=op['id'] or
            item.get('attempt_id') not in (info['attempt_id'],ticket['attempt']) or item.get('state')=='CANCELLED'):
        raise ValueError('原计划已接管、取消或变更')
    auth=value['authorization']
    from .workbench_settings import assert_current
    assert_current(auth['settings_snapshots'][item['id']] if op['kind']=='chains' else auth['settings_snapshot'])
    if record is not None:
        if op['kind']=='chains':
            identity=(record.get('chain_run_id'),record.get('chain_step_id'),record.get('chain_plan_hash'))
            expected=(value['id'],item['id'],value['plan_hash'])
        else:
            identity=(record.get('scan_batch_id'),record.get('scan_case_id'),record.get('scan_case_table_hash'))
            expected=(value['id'],item['id'],value['case_table_hash'])
        if identity!=expected:raise ValueError('原计划与恢复步骤不匹配')
        if (record.get('auto_grant_id')!=grant['id'] or record.get('recovery_operation_id')!=op['id'] or
                record.get('project_id')!=grant['project_id'] or record.get('cores')!=info['cores'] or
                record.get('config',{}).get('scheduler')!=info['config'].get('scheduler')):
            raise ValueError('派发记录不属于本次恢复范围')
        if (record['id']!=ticket['attempt'] or record['bundle_id']!=ticket['bundle'] or record['script']!=info['script']
                or record.get('recovery_of')!=info['attempt_id'] or item.get('attempt_id')!=record['id']
                or record.get('node')!=info['node'] or record.get('config',{}).get('alias')!=info['config']['alias']):
            raise ValueError('自动恢复任务身份或输入已变化')
        if op['kind']=='scans':
            count=db.execute("""SELECT COUNT(*) FROM attempts WHERE json_extract(body,'$.scan_batch_id')=?
                AND COALESCE(json_extract(body,'$.quota_released'),0)=0 AND state IN ("""+
                ','.join('?' for _ in control.ACTIVE)+')',(value['id'],*control.ACTIVE)).fetchone()[0]
            if count>=value['authorization']['max_parallel']:raise ValueError('在途任务数已达上限，等待原批次额度')


def dispatch_gate(db,record):
    if not record.get('auto_grant_id'):return
    op=recovery.read(record['recovery_operation_id'])
    if op['state']!='CONFIRMED' or op['auto_grant']['id']!=record['auto_grant_id']:
        raise ValueError('自动恢复未获本次派发授权')
    check(db,op,record)


def _observe(grant,rows,unchanged):
    """Count distinct items per cause in a rolling interval, before any new submission."""
    now=time.time()
    with closing(ex.db()) as db:
        db.execute('BEGIN IMMEDIATE')
        _,ledger=_active(db,grant)
        changed=bool(unchanged)
        ledger.setdefault('inspected',{}).update(unchanged)
        for row in rows:
            key=row['attempt_id']
            if key not in ledger['observed']:
                ledger['observed'][key]=[row['item_id'],row['cause'],now,ledger['generation']]
                changed=True
        groups={}
        for item,cause,when,generation in ledger['observed'].values():
            if generation==ledger['generation'] and now-when<=WINDOW_SECONDS:
                groups.setdefault(cause,set()).add(item)
        for cause,items in groups.items():
            if len(items)>=grant['threshold']:
                _event(ledger,'自动暂停 · 10 分钟内 '+str(len(items))+' 项出现'+rules.CAUSES[cause])
                _store(db,grant,'TRIPPED',ledger)
                return None
        if changed:_store(db,grant,'ACTIVE',ledger)
        return ledger


def _block(grant,key,error):
    with closing(ex.db()) as db:
        db.execute('BEGIN IMMEDIATE')
        state,ledger=_load(db,grant)
        if state!='ACTIVE' or key in ledger['blocked']:return
        ledger['blocked'][key]=control.redact(str(error))[:350]
        _event(ledger,'转人工 · '+key[:10]+' · '+ledger['blocked'][key])
        _store(db,grant,state,ledger)


def _automatic_preview(grant,item,row):
    module=MODULES[grant['kind']]
    value=module.get(grant['target_id'])
    plan=value['failure_policy']['plan']
    rule=row['rule']
    with closing(ex.db()) as db:
        _,ledger=_active(db,grant)
    source=ex.get(row['attempt_id'])
    candidate=_eligible(value,ledger,item,source,rule)
    decision=rules.resolve(value,grant['kind'],item,plan,row['attempt_id'])
    if decision['decision']['rule']!=rule:raise ValueError('命中规则已更改')
    op=recovery.preview(value['project_id'],grant['kind'],value['id'],[item['id']],
         parameter_patch=rule['patch'],restart_mode=rule['restart'],acknowledge_unverified=grant['allow_restart'],
         node=candidate['node'],cores=candidate.get('cores') or source.get('cores'),
         config_overrides={'walltime':rule['walltime']} if rule['walltime'] else {},
         rule_review=decision,auto_grant=grant)
    info=op['items'][0]
    if info.get('preview_error'):raise ValueError(info['error'])
    if grant['kind']=='scans' and recovery.coordinates_changed(item,info):
        raise ValueError('恢复将改变采样坐标，转人工核查')
    _verify_script(info,candidate,rule)
    return op


def _run(grant,capacity):
    from .project_sync import locally_executable
    kind,key=grant['kind'],grant['target_id']
    value=MODULES[kind].get(key)
    if (_grant(value)!=grant or value['state'] not in ('ACTIVE','BLOCKED','COMPLETE')
            or value.get('snapshot_pause_reason') or value.get('local_cleanup_blocker')
            or recycle.inactive(kind,key,value) or not locally_executable(value['project_id'])
            or value.get('initial_dispatch',{}).get('state')=='IN_PROGRESS'):
        return
    plan=value['failure_policy']['plan']
    with closing(ex.db()) as db:
        _,current=_active(db,grant)
    # Active scans can contain thousands of successful cases. Only re-open
    # terminal inputs whose evidence or ownership has changed since inspection.
    items={i['id']:i for i in recovery.entries(kind,value)}
    ids=[i['attempt_id'] for i in items.values() if i.get('attempt_id') and not i.get('reuse') and i.get('state')!='DONE']
    with closing(ex.db()) as db:
        versions={attempt:(state,updated) for attempt,state,updated in db.execute(
            "SELECT id,state,json_extract(body,'$.updated_at') FROM attempts WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),))}
    inspected=current.get('inspected',{})
    unchanged={}
    # A branch can have its final receipt before the chain worker has applied
    # the convergence verdict. Observe the failure, but wait for BLOCKED.
    eligible=[]
    for item in items.values():
        if not item.get('attempt_id') or item.get('reuse') or item.get('state')=='DONE':continue
        parent=item['attempt_id']
        actual=versions.get(parent)
        if not actual or actual[0] not in ('FAILED','COMPLETED') or parent in current['used'] or parent in current['blocked']:continue
        version=[*actual,item.get('state'),item.get('recovery_operation_id')]
        if inspected.get(parent)==version:continue
        try:
            row=rules.inspect_item(kind,value,item,plan)
            if row and row.get('rule',{}).get('id') in grant['rule_ids']:
                eligible.append(dict(row,item_id=item['id']))
            elif actual[0]=='COMPLETED' and not row:
                unchanged[parent]=version
        except (ValueError,OSError,KeyError,TypeError) as exc:
            _block(grant,item['attempt_id'],exc)
    ledger=_observe(grant,eligible,unchanged)
    if ledger is None:return
    pending=False
    for ticket in ledger['used'].values():
        op=recovery.reference(ticket['operation'])
        if op['state']=='CONFIRMED':
            pending=True
            recovery.process(op['id'],capacity)
    left=grant['budget']-len(ledger['used'])
    terminal=(value['state']=='COMPLETE' or kind=='chains' and value['state']=='BLOCKED' and not value.get('awaiting_original'))
    if not pending and (left<=0 or terminal and not eligible):
        with closing(ex.db()) as db:
            db.execute('BEGIN IMMEDIATE')
            latest,ledger=_active(db,grant)
            if latest['revision']==value['revision']:
                _event(ledger,'预算已用尽' if left<=0 else '计划已结束，无待恢复项')
                _store(db,grant,'FINISHED',ledger)
        return
    if left<=0:return
    # Bounded work per worker pass. Do not process a new retry recursively.
    processed=0
    for row in eligible:
        parent=row['attempt_id']
        if parent in ledger['used'] or parent in ledger['blocked'] or row['decision']!='review':continue
        processed+=1
        try:
            op=_automatic_preview(grant,items[row['item_id']],row)
            recovery.confirm(op['id'],value['project_id'],dispatch=False,automatic=True)
            recovery.process(op['id'],capacity)
            left-=1
        except (OSError,KeyError,ValueError,TypeError) as exc:
            _block(grant,parent,exc)
        if left<=0 or processed>=16:break


def tick(priority,capacity_context):
    errors=[]
    with closing(ex.db()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='auto_recovery'").fetchone():
            return errors
        grants=[json.loads(row[0]) for row in db.execute("SELECT grant_json FROM auto_recovery WHERE state='ACTIVE'")]
    for grant in grants:
        if grant['priority']!=priority:continue
        try:
            with exclusive_lock(ex.ROOT/('automatic-'+scans.digest(grant['id'])+'.lock')) as owned:
                if owned:_run(grant,capacity_context)
        except (ValueError,OSError,KeyError,TypeError,sqlite3.Error) as exc:
            errors.append({'batch':grant['target_id'],'message':control.redact(str(exc))[:500]})
    return errors
