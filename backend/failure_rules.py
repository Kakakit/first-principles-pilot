"""Local VASP evidence -> versioned suggestions. No dispatch or remote reads here."""
import json
from contextlib import closing
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import execution as ex, execution_control as control, incar_text, recycle, scans
from . import source_contracts as sources
from .platform_runtime import exclusive_lock

SCHEMA = 'fpilot.failure-rules.v1'
CAUSES = {
    'disentangle': 'Wannier90 解纠缠达到迭代上限', 'localize': 'Wannier90 局域化达到迭代上限',
    'nelm': '电子未收敛，达到 NELM', 'nsw': '离子未收敛，达到 NSW',
    'timeout': '调度器确认超时', 'node': '计算节点故障', 'memory': '内存不足',
    'zbrent': 'ZBRENT 致命错误', 'failed': '其他执行失败', 'evidence': '收敛证据不足',
    'unknown': '回执待核查', 'cancelled': '任务已取消', 'blocked': '派发或来源受阻',
}
SCHEDULER = {'TIMEOUT':'timeout', 'NODE_FAIL':'node', 'OUT_OF_MEMORY':'memory'}
REVIEW_ONLY = {'unknown','cancelled','blocked','evidence'}


def window_tags(text):
    import re
    result={}
    for line in text.splitlines():
        if not line.strip():continue
        match=re.fullmatch(r'\s*(num_iter|dis_num_iter)\s*=\s*([1-9][0-9]{0,6})\s*',line,re.I)
        if not match or match[1].lower() in result:
            raise ValueError('能窗规则只接受不重复的 num_iter、dis_num_iter 正整数赋值')
        result[match[1].lower()]=match[2]
    return result


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)


class Rule(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = True
    stage: Literal['*','relax','scf','dos','bands','vasp-wannier','wannier90'] = '*'
    server: str = Field('', max_length=120)
    node_id: str = Field('', max_length=160)
    project_id: str = Field('', max_length=160)
    cause: Literal['nelm','nsw','timeout','node','memory','zbrent','failed','keyword','disentangle','localize']
    keyword: str = Field('', max_length=200)
    condition: str = Field('', max_length=1000)
    action: Literal['review','notify'] = 'review'
    patch: str = Field('', max_length=16384)
    restart: Literal['keep','new','structure','charge','both','checkpoint'] = 'keep'
    walltime: str = Field('', max_length=32, pattern=r'^(?:\d{1,5}:[0-5]\d:[0-5]\d)?$')
    node: str = Field('', max_length=120, pattern=r'^[a-zA-Z0-9_.-]*$')
    cores: int = Field(0, ge=0, le=100000)
    limit: int = Field(1, ge=1, le=20)
    exhausted: Literal['stop','next'] = 'stop'

    @model_validator(mode='after')
    def validate_inputs(self):
        if self.cause == 'keyword' and not self.keyword:
            raise ValueError('请填写日志关键词')
        if self.stage=='wannier90':
            if self.restart not in ('keep','checkpoint') or self.cause in ('nelm','nsw','zbrent'):
                raise ValueError('能窗规则仅支持原矩阵或检查点续算')
            for text in (self.condition,self.patch):
                if text:window_tags(text)
            return self
        if self.restart=='checkpoint' or self.cause in ('disentangle','localize'):
            raise ValueError('请选择 Wannier90 能窗迭代')
        for text in (self.condition, self.patch):
            tags, dup, errors = incar_text.parse(text)
            if text and (not tags or dup or errors or not all(tags.values())):
                raise ValueError('INCAR 条件或修改中存在重复、空值或不完整的赋值')
        if {'ISTART','ICHARG'} & incar_text.parse(self.patch)[0].keys():
            raise ValueError('请使用续算方式设置 ISTART 和 ICHARG')
        return self


class Plan(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=100)
    limit: int = Field(2, ge=1, le=20)
    rules: list[Rule] = Field(max_length=100)

    @model_validator(mode='after')
    def unique(self):
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError('规则编号重复')
        return self


def library():
    path = ex.ROOT/'failure-rules.json'
    plans = []
    if path.exists():
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('schema') != SCHEMA:
            raise ValueError('规则库版本不兼容')
        plans = [Plan.model_validate(p).model_dump() for p in data['plans']]
    return {'schema':SCHEMA, 'plans':plans, 'revision':scans.digest(plans)}


def save_library(plans, revision):
    ex.ROOT.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(ex.ROOT/'failure-rules.lock') as owned:
        if not owned or library()['revision'] != revision:
            raise ValueError('规则库已变化，请重新加载后编辑')
        if len(plans)>50 or len({p.id for p in plans}) != len(plans):
            raise ValueError('方案编号重复或方案超过 50 套')
        data = {'schema':SCHEMA, 'plans':[p.model_dump() for p in plans]}
        if len(json.dumps(data,ensure_ascii=False).encode())>2**20:
            raise ValueError('规则库超过 1 MiB')
        control.write_json(ex.ROOT/'failure-rules.json', data)
        return library()


def freeze(selection):
    """A rule plan never conveys authority without a separate, local grant."""
    plan = Plan.model_validate(selection).model_dump()
    if plan not in library()['plans']:
        raise ValueError('方案已更新或删除，请重新选择')
    return {'schema':SCHEMA, 'plan':plan, 'version':scans.digest(plan),
            'execution':'review', 'auto_grant':None}


def logs(record):
    fields = [record.get('note'), (record.get('evidence') or {}).get('fatal_markers')]
    if record.get('state')=='FAILED':
        from .artifacts import cached_failure_logs
        fields.extend(cached_failure_logs(record))
    for key in ('dispatch_receipt','status_receipt'):
        receipt = record.get(key) or {}
        fields.extend(receipt.get(k) for k in ('stderr','stdout'))
    return '\n'.join(str(x)[-32768:] for x in fields if x)


def diagnose(record, stage, text, output):
    state = record['state']
    e = record.get('evidence') or {}
    terminal = str(e.get('scheduler_state') or '').rstrip('+')
    if state == 'UNKNOWN':
        return 'unknown'
    if state == 'CANCELLED' or terminal == 'CANCELLED' or (record.get('cancellation') or {}).get('state') in ('ACCEPTED','IN_FLIGHT','UNKNOWN','RETRYABLE'):
        return 'cancelled'
    if state == 'FAILED':
        return SCHEDULER.get(terminal) or ('zbrent' if 'zbrent: fatal error' in output.lower() else 'failed')
    if stage=='wannier90' and state=='COMPLETED':
        if not e.get('wannier_all_done') or e.get('wrapper_exit')!=0:return 'evidence'
        if e.get('disentanglement_exhausted') is True:return 'disentangle'
        if e.get('localization_exhausted') is True:return 'localize'
        return None
    if state != 'COMPLETED' or stage not in ('relax','scf'):
        return None
    verdict = sources.convergence(record, stage, text)
    if verdict['status'] == 'CONVERGED':
        return None
    if verdict['status'] != 'EXHAUSTED' or e.get('numeric_error'):
        return 'evidence'
    if (not verdict['electronic'] and e.get('ediff_reached') is False and
            e.get('ediff_source') == 'OSZICAR_NUMERIC' and
            (verdict.get('electronic_step') or 0) >= int(sources.tag(text,'NELM') or 60)):
        return 'nelm'
    if (stage == 'relax' and verdict['electronic'] and verdict['ionic'] is False and
            (verdict.get('ionic_step') or 0) >= int(sources.tag(text,'NSW') or 0) > 0):
        return 'nsw'
    return 'evidence'


def matching(rule, record, stage, cause, text, output):
    if not rule['enabled'] or rule['stage'] not in ('*',stage):
        return False
    if any(rule[k] and rule[k] != value for k,value in (
        ('project_id',record.get('project_id')),('node_id',record.get('node_id')),
        ('server',record.get('config',{}).get('alias')))):
        return False
    if rule['cause'] not in (cause,'keyword') or rule['keyword'].casefold() not in output.casefold():
        return False
    if stage=='wannier90':
        if rule['stage']!='wannier90':return False
        from .wannier_execution import parameter_values
        settings=parameter_values(text)
        return all(settings.get(k)==v for k,v in window_tags(rule['condition']).items())
    expected = incar_text.parse(rule['condition'])[0]
    return all(sources.tag(text,k) == sources.tag(rule['condition'],k) for k in expected)


def evaluate(record, plan=None):
    """Match only immutable local evidence. Never infer success or failures from missing logs."""
    if record.get('kind') not in (None,'vasp','wannier90') or record['state'] not in ('FAILED','UNKNOWN','CANCELLED','COMPLETED'):
        return None
    if record.get('kind')=='wannier90':
        if not record.get('scan_batch_id'):return None
        from .wannier_execution import configuration
        text=configuration(record['bundle_id'])['win']
        stage='wannier90'
    else:
        manifest, files = sources.actual_inputs(record)
        text = files['INCAR'].decode()
        stage = manifest['stage']
    output = logs(record)
    cause = diagnose(record,stage,text,output)
    if not cause:
        return None
    evidence = record.get('evidence') or {}
    history = record.get('rule_history',[])
    row = dict(attempt_id=record['id'],job_id=record.get('job_id'),stage=stage,
               cause=cause,reason=CAUSES[cause],state=record['state'],history=history,
               decision='manual',matches=[],facts={key:evidence.get(key) for key in
               ('scheduler_state','vasp_timing','last_electronic_step','last_ionic_step','ediff_reached','ionic_converged','disentanglement_exhausted','localization_exhausted')})
    if cause in REVIEW_ONLY or not plan:
        return row
    candidates = [rule for rule in plan['rules'] if matching(rule, record, stage, cause, text, output)]
    row['matches'] = [r['name'] for r in candidates]
    if len(history) >= plan['limit']:
        return dict(row,stop='达到单项规则重算上限')
    for rule in candidates:
        used = sum(h['rule_id']==rule['id'] and h['plan_id']==plan['id'] for h in history)
        if used >= rule['limit']:
            if rule['exhausted']=='next':
                continue
            return dict(row,stop=rule['name']+' 已达到次数上限')
        return dict(row,rule=rule,used=used,decision=rule['action'])
    return dict(row,stop='匹配的规则已用尽' if candidates else '没有匹配规则')


def find_history(query, offset=0):
    # Fetch a small page; no input bundles or scheduler probes on search.
    result = []
    with closing(ex.db()) as db:
        rows = db.execute("""SELECT body FROM attempts WHERE state IN ('FAILED','COMPLETED','UNKNOWN','CANCELLED')
            AND (COALESCE(json_extract(body,'$.kind'),'vasp')='vasp' OR
                (json_extract(body,'$.kind')='wannier90' AND json_extract(body,'$.scan_batch_id') IS NOT NULL))
            AND (instr(lower(id),lower(?)) OR instr(lower(COALESCE(json_extract(body,'$.job_id'),'')),lower(?)))
            ORDER BY rowid DESC""", (query,query))
        for raw, in rows:
            record = json.loads(raw)
            if recycle.inactive('attempts',record['id'],record):
                continue
            if offset:
                offset-=1
                continue
            result.append({k:record.get(k) for k in ('id','job_id','state','stage_slug','project_id','node_id')})
            if len(result)==21:
                break
    return {'items':result[:20], 'more':len(result)>20}


def inspect_item(kind, value, item, plan):
    key = item.get('attempt_id')
    if not key or item.get('reuse'):
        return None
    record = ex.get(key)
    recycle.assert_available('attempts',key,record)
    if record['project_id'] != value['project_id'] or record['bundle_id'] != item['bundle_id']:
        raise ValueError('原任务与计划输入不符')
    if kind == 'chains' and (record.get('chain_run_id') != value['id'] or record.get('chain_step_id') != item['id']
                             or record.get('chain_plan_hash') != value['plan_hash']):
        raise ValueError('计算链步骤身份不符')
    if kind == 'scans' and (record.get('scan_batch_id') != value['id'] or record.get('scan_case_id') != item['id']
                            or record.get('scan_case_table_hash',value['case_table_hash']) != value['case_table_hash']):
        raise ValueError('迭代结果不属于该采样点')
    row = evaluate(record,plan)
    if row and row['decision']=='review':
        if kind=='attempts' and (record.get('chain_run_id') or record.get('scan_batch_id')):
            row.update(decision='manual',stop='请在所属计算链或迭代中处理')
        elif kind!='attempts' and (value['state']=='PAUSED' or not value.get('authorization') or value.get('local_cleanup_blocker')):
            row.update(decision='manual',stop='计划暂停或尚未授权')
        elif kind=='chains' and item['state']!='BLOCKED':
            row.update(decision='manual',stop='等待计算链审核')
        elif kind=='scans' and item.get('reuse'):
            row.update(decision='manual',stop='复用结果请在原任务处理')
        elif value.get('initial_dispatch',{}).get('state')=='IN_PROGRESS':
            row.update(decision='manual',stop='等待首批派发结束')
        elif item.get('recovery_operation_id'):
            from .task_recovery import reference
            if reference(item['recovery_operation_id'])['state'] in ('CONFIRMED','PAUSED','MISSING'):
                row.update(decision='manual',stop='已有恢复操作，请核查原回执')
    return row


def report(project_id,kind,target_id,selection=None):
    from . import task_recovery as recovery
    value = recovery.container(kind,target_id,project_id)
    frozen = value.get('failure_policy')
    plan = frozen['plan'] if frozen else freeze(selection)['plan'] if selection else None
    rows = []
    recent = []
    for item in recovery.entries(kind,value):
        label = item.get('label') or ('Case '+str(item.get('index',0)+1) if kind=='scans' else '本次运行')
        material = (value.get('structure_batch') or {}).get('members',{}).get(item.get('member_id'))
        if material:
            label = str(material)+' · '+label
        if item.get('rule_history'):
            recent.append(dict(label=label,state=item['state'],attempt_id=item.get('attempt_id'),history=item['rule_history']))
        try:
            row = inspect_item(kind,value,item,plan)
        except (KeyError,ValueError,OSError,TypeError) as exc:
            row = dict(reason=control.redact(str(exc))[:200],cause='blocked',decision='manual')
        if not row and (item.get('dispatch_error') or (item.get('state')=='BLOCKED' and
                not item.get('attempt_id') and item.get('blocker')!='上游分支已停止')):
            row = dict(reason=item.get('dispatch_error') or item.get('blocker') or CAUSES['blocked'],
                       cause='blocked',decision='manual')
        if row:
            rows.append(dict(row,item_id=item['id'],label=label))
    from .auto_recovery import status
    return {'rows':rows, 'recent':recent,'frozen':frozen, 'plan':plan,'automatic':status(value)}


def resolve(value,kind,item,selection,attempt_id):
    policy = value.get('failure_policy') or freeze(selection)
    if (policy.get('schema')!=SCHEMA or policy.get('execution') not in ('review','bounded')
            or scans.digest(policy['plan'])!=policy.get('version')):
        raise ValueError('冻结规则版本无法核对，请人工处理')
    row = inspect_item(kind,value,item,policy['plan'])
    if not row or row['decision']!='review' or row['attempt_id'] != attempt_id:
        raise ValueError('任务、证据或恢复范围已变化，请重新匹配')
    if kind=='chains' and value['state']=='BLOCKED':
        from . import chain_runs
        for other in chain_runs.history(value['project_id']):
            if (other['id']!=value['id'] and other.get('authorization') and
                    (other['state'] in ('ACTIVE','PAUSED') or other.get('awaiting_original')) and
                    set(other['node_ids']).intersection(value['node_ids'])):
                raise ValueError('已有其他计算链接管这些节点，请核查后再恢复')
    return {'policy':policy,'item_id':item['id'],'decision':row,
            'pause_at':value.get('dispatch_pause_at'),'execution':'review'}


def proposal(project_id,kind,target_id,item_id,attempt_id,selection,rule_id,acknowledge_unverified=False):
    from . import task_recovery as recovery
    value = recovery.container(kind,target_id,project_id)
    item = next((i for i in recovery.entries(kind,value) if i['id']==item_id),None)
    if not item:
        raise ValueError('任务已变化')
    decision = resolve(value,kind,item,selection,attempt_id)
    rule = decision['decision']['rule']
    if rule['id'] != rule_id or decision['policy']['plan'] != selection:
        raise ValueError('匹配规则已变化，请刷新')
    return recovery.preview(project_id,kind,target_id,[item_id],parameter_patch=rule['patch'],
        restart_mode=rule['restart'],acknowledge_unverified=acknowledge_unverified,
        node=rule['node'] or None,cores=rule['cores'] or None,
        config_overrides={'walltime':rule['walltime']} if rule['walltime'] else {},
        rule_review=decision)


def validate_review(op,value,current):
    review = op['rule_review']
    item = current.get(review['item_id'])
    if not item or review != resolve(value,op['kind'],item,review['policy']['plan'],review['decision']['attempt_id']):
        raise ValueError('规则或失败证据已变化，请重新预览')


def rule_history(review,operation_id):
    row = review['decision']
    return row['history'] + [dict(rule_id=row['rule']['id'],name=row['rule']['name'],
        plan_id=review['policy']['plan']['id'],version=review['policy']['version'],cause=row['cause'],
        attempt_id=row['attempt_id'],operation_id=operation_id)]


def seed(key):
    """Suggest additions/changes from an explicitly related successful retry only."""
    record = ex.get(key)
    recycle.assert_available('attempts',key,record)
    row = evaluate(record)
    if not row or row['cause'] in REVIEW_ONLY or row['stage']=='wannier90':
        raise ValueError('当前记录缺少可用于规则的 VASP 失败证据')
    result = dict(cause=row['cause'],stage=row['stage'],name=row['reason'],patch='',restart='keep')
    with closing(ex.db()) as db:
        retries=db.execute("""SELECT id FROM attempts WHERE state='COMPLETED'
            AND json_extract(body,'$.recovery_of')=? ORDER BY rowid DESC""",(key,))
        for child, in retries:
            later=ex.get(child)
            if later.get('project_id')!=record['project_id'] or recycle.inactive('attempts',child,later):
                continue
            try:
                manifest,files=sources.actual_inputs(later)
                if manifest['stage']!=row['stage'] or sources.convergence(later,row['stage'],files['INCAR'])['status']!='CONVERGED':
                    continue
                old=incar_text.parse(sources.actual_inputs(record)[1]['INCAR'].decode())[0]
                new=incar_text.parse(files['INCAR'].decode())[0]
            except (ValueError,KeyError,OSError):
                continue
            policy=manifest.get('source_plan') or {}
            if policy.get('mode')=='manual' and policy.get('files') in ('structure','charge','both'):
                result['restart']=policy['files']
            result.update(example=child,patch='\n'.join(f'{k} = {v}' for k,v in new.items()
                          if old.get(k)!=v and k not in ('ISTART','ICHARG')),removed=sorted(old.keys()-new.keys()))
            break
    return result
