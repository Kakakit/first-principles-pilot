"""Small local-only list projections; frozen inputs and receipts stay in details."""
from contextlib import closing
import re
from . import execution, scans, chain_runs
from .input_display import frozen_note

ATTEMPT_FIELDS=('id','node_id','owner_node_id','execution_scope','state','kind','created_at','updated_at','dispatch_started_at',
    'job_id','external_warnings','tracking_error','tracking_checked_at','state_checked_at','path_schema','stage_slug','remote_path_absolute','remote_path','bundle_id','evidence',
    'scan_batch_id','scan_case_id','case_index','batch_reason','parent_attempt_id','parameter_summary','project_id',
    'plot_source_attempt_id','band_attempt_id','node','cores','seed','chain_run_id','command_run_id','direct_runtime')


def attempt(row):
    return {**{k:row[k] for k in ATTEMPT_FIELDS if k in row},
            'input_note':frozen_note(row) if not row.get('scan_batch_id') else None,
            'config':{k:row.get('config',{}).get(k) for k in ('alias','scheduler','name') + (
                ('command_mode',) if 'command_mode' in row.get('config',{}) else ())}}


def attempts(project_id):
    return [attempt(r) for r in execution.history(project_id,limit=None)]


def page(project_id,limit=50,cursor=None,node_id=None):
    rows=execution.history(project_id,limit=None)
    if node_id:rows=[r for r in rows if node_id in (r.get('node_id'),r.get('owner_node_id'),r.get('execution_scope'))]
    result=paginate(rows,limit,cursor)
    result['items']=[attempt(row) for row in result['items']]
    return result


def jobs(query,limit=50,cursor=None):
    """Search local scheduler IDs before paging or reading frozen input notes."""
    from . import recycle
    from .calculation_nodes import case_info
    query=(query or '').strip().lower().lstrip('#')
    if not re.fullmatch(r'[0-9][a-z0-9_.\[\]-]{0,126}\*?',query):
        raise ValueError('请输入作业号或数字片段，例如 253、253xx 或 25301.server')
    digits=re.match(r'[0-9]+',query).group()
    prefix=query.endswith('*')
    wildcard=re.fullmatch(r'[0-9]+(x+)',query)
    mask=re.compile(digits+r'[0-9]{%d}(?![0-9])' % len(wildcard[1])) if wildcard else None
    matches=[]
    # A cheap candidate filter also works for legacy bodies containing NaN,
    # which cannot be passed through SQLite json_extract.
    with closing(execution.db()) as db:
        db.execute('BEGIN')
        for raw, in db.execute('SELECT body FROM attempts WHERE instr(body, ?) > 0 ORDER BY rowid DESC',(digits,)):
            row=execution.read_record(raw)
            job=str(row.get('job_id') or '').lower()
            if mask:
                if not mask.match(job):continue
            elif prefix:
                if not job.startswith(query[:-1]):continue
            elif query not in job:continue
            if recycle.inactive('attempts',row['id'],row):continue
            rank=0 if query in (job,job.partition('.')[0]) else 1 if job.startswith(digits) else 2
            # Keep only identity and rank until the requested page is known.
            matches.append((rank,{'id':row['id']}))
        result=paginate([item for _,item in sorted(matches,key=lambda pair:pair[0])],limit,cursor)
        if not result['items']:return result
        ids=[item['id'] for item in result['items']]
        placeholders=','.join('?' for _ in ids)
        page={key:execution.read_record(raw) for key,raw in db.execute(
            f'SELECT id,body FROM attempts WHERE id IN ({placeholders})',ids)}
    result['items']=[attempt({**page[key],**case_info(page[key])}) for key in ids]
    return result


def paginate(rows,limit=50,cursor=None):
    start=0
    if cursor:
        positions=[i for i,r in enumerate(rows) if r['id']==cursor]
        if not positions:raise ValueError('历史游标已失效，请刷新列表')
        start=positions[0]+1
    limit=max(1,min(limit,200));items=rows[start:start+limit]
    return {'items':items,'next_cursor':items[-1]['id'] if items and start+limit<len(rows) else None,'total':len(rows)}


def scan(row):
    return {**{k:row[k] for k in ('id','scan_node_id','stage','state','schema','promotion','waiting_reason','last_worker_error') if k in row},
            'cases':[{k:c[k] for k in ('id','index','state','attempt_id','parameters') if k in c} for c in row['cases']]}


def project(project_id):
    return {'attempts':attempts(project_id),'scans':{'batches':[scan(r) for r in scans.history(project_id)]},
            'chains':{'runs':[{k:r[k] for k in ('id','state','awaiting_original') if k in r} | {
                'steps':[{k:s[k] for k in ('node_id','state','label','parent_id','waiting_reason','blocker','attempt_id') if k in s} for s in r['steps']]}
                for r in chain_runs.history(project_id)]}}


def recovery(row):
    fields=('id','state','scope','max_parallel','skipped','requires_unknown_confirmation')
    item_fields=('id','state','error','waiting_reason','dispatch_state','job_id','attempt_id_new',
                 'receipt_note','receipt_state','progress')
    return {**{k:row[k] for k in fields if k in row},
            'items':[{k:item[k] for k in item_fields if k in item} for item in row['items']]}
