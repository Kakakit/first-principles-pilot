"""Local activity outbox, committed together with the state that caused it."""
import json
import os
import subprocess
import sys
from contextlib import closing


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS task_activity (
        event_key TEXT PRIMARY KEY, at TEXT NOT NULL, body TEXT NOT NULL,
        delivery TEXT NOT NULL DEFAULT 'pending')''')


def add(db, key, record, title, detail, *, node=None, attempt=None, chain=None, action='查看结果', results=None):
    from .execution import now
    schema(db)
    body = dict(project_id=record.get('project_id'), node_id=node, attempt_id=attempt,
                chain_id=chain, title=title, detail=detail, action=action, results=results or [])
    delivery = 'muted' if os.environ.get('FPILOT_NOTIFICATIONS')=='0' else 'pending'
    db.execute('INSERT OR IGNORE INTO task_activity(event_key,at,body,delivery) VALUES(?,?,?,?)',
               (key, now(), json.dumps(body, ensure_ascii=False), delivery))


def attempt_changed(db, record):
    state = record['state']
    if state not in ('FAILED','COMPLETED','UNKNOWN') or record.get('chain_run_id') or record.get('scan_batch_id'):
        return
    from .calculation_nodes import owner
    node = owner(record)
    label = record.get('node_label') or record.get('stage_slug') or record.get('config', {}).get('name') or '计算任务'
    title = label + {'COMPLETED':'已结束','FAILED':'运行失败','UNKNOWN':'提交回执待核查'}[state]
    detail = record.get('project_name') or record.get('project_slug') or record.get('config', {}).get('alias','')
    if state == 'COMPLETED' and (record.get('evidence') or {}).get('ediff_reached') is True:
        detail += ' · 已确认电子收敛'
    action = {'FAILED':'查看运行记录','COMPLETED':'查看结果','UNKNOWN':'核查原任务'}[state]
    add(db, 'attempt/'+record['id']+'/'+state, record, title, detail, node=node, attempt=record['id'], action=action)


def chain_changed(db, before, run):
    steps = run.get('steps', [])
    if not steps:
        return
    name = (run.get('project') or {}).get('name') or '项目'
    if run['state']=='COMPLETE' and (before or {}).get('state')!='COMPLETE':
        add(db, 'chain/'+run['id']+'/complete', run, name+' · 计算链已完成',
            '、'.join(step.get('label','计算节点') for step in steps), chain=run['id'],
            node=steps[-1].get('node_id'), action='查看计算链',
            results=[dict(node=s['node_id'], attempt=s.get('final_attempt_id') or s.get('attempt_id'), label=s.get('label','计算结果'))
                     for s in steps if s['node_id'] not in {child.get('parent_id') for child in steps}
                     and (s.get('final_attempt_id') or s.get('attempt_id'))])
    old = {step['node_id']:step for step in (before or {}).get('steps',[])}
    blocked = {s['node_id'] for s in steps if s.get('state')=='BLOCKED'}
    for step in steps:
        node = step['node_id']
        if node not in blocked or step.get('parent_id') in blocked or old.get(node,{}).get('state')=='BLOCKED':
            continue
        unknown = step.get('blocker_kind')=='SUBMISSION_UNKNOWN'
        action = '查看计算链'
        if step.get('attempt_id'):
            if unknown:action='核查原任务'
            elif step.get('convergence'):action='查看收敛摘要'
        add(db, 'chain/{}/{}/{}'.format(run['id'],node,run['revision']), run,
            name+' · '+step.get('label','计算节点')+'需要核查', step.get('blocker') or '后续步骤等待处理',
            chain=run['id'],node=node,attempt=step.get('attempt_id'),
            action=action)


def recent():
    from .execution import db
    with closing(db()) as conn:
        schema(conn)
        return [dict(json.loads(body), id=key, at=at) for key,at,body in conn.execute(
            'SELECT event_key,at,body FROM task_activity ORDER BY rowid DESC LIMIT 60')]


def deliver():
    if sys.platform!='darwin':
        return
    from .execution import db
    # Claim before calling the OS. A process crash may lose the banner, while
    # the activity stays visible and another process cannot send it twice.
    with closing(db()) as conn:
        schema(conn)
        for _ in range(8):
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute("SELECT event_key,body FROM task_activity WHERE delivery='pending' ORDER BY rowid LIMIT 1").fetchone()
            if not row:
                conn.rollback()
                return
            key,body=row
            conn.execute("UPDATE task_activity SET delivery='claimed' WHERE event_key=?",(key,))
            conn.commit()
            event=json.loads(body)
            try:
                result=subprocess.run(['osascript','-e','on run argv','-e',
                    'display notification (item 2 of argv) with title (item 1 of argv)','-e','end run',
                    event['title'], event['detail']],capture_output=True,timeout=8)
                status='sent' if result.returncode==0 else 'failed'
            except (OSError,subprocess.SubprocessError):
                status='failed'
            conn.execute('UPDATE task_activity SET delivery=? WHERE event_key=?',(status,key))
            conn.commit()
