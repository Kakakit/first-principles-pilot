"""Local result summaries. Opening this view never contacts a cluster."""
import hashlib
import json
import re
import zipfile
from . import execution as ex
from .extension_protocol import atomic_json
from .input_display import manifest_note


def signature(record):
    fields=('id','project_id','bundle_id','state','evidence','final_incar','kind','config','job_id',
            'remote_path_absolute','remote_relative_path','parent_attempt_id','chain_source_snapshot','restart_snapshot','dependency_snapshot','source_snapshot')
    return hashlib.sha256(json.dumps({k:record.get(k) for k in fields},sort_keys=True).encode()).hexdigest()


def cache(record, row):
    atomic_json(ex.ROOT/'result-summaries'/(record['id']+'.json'),
                {'signature':signature(record),'checked_at':ex.now(),'row':row})


def frozen_input(record):
    key=record.get('bundle_id');result={'id':key,'parameters':{},'files':{},'stage':None,'warning':None}
    if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{64}',key):
        result['warning']='未记录有效冻结输入';return result
    try:
        from . import external_vasp
        if external_vasp.external(record):
            from .incar_text import parse
            manifest, files = external_vasp.actual_inputs(record)
            result.update(**manifest, display_name='外部计算 · 只读', parameter_origin='登记时 INCAR',
                          parameters=parse(files['INCAR'].decode())[0],
                          kpoints=files.get('KPOINTS',b'').decode(errors='replace')[:1000])
            return result
        if record.get('kind')=='wannier90':
            path=ex.ROOT/'wannier-bundles'/(key+'.json')
            if path.stat().st_size>1024*1024:raise ValueError('Wannier 输入过大')
            raw=json.loads(path.read_text())
            tags={}
            for line in raw.get('win','').splitlines():
                line=re.split(r'[!#]',line,1)[0]
                if '=' in line:
                    tag,value=line.split('=',1);tags[tag.strip().upper()]=' '.join(value.split())
            channel='通道 1' if str(raw.get('seed','')).endswith('.1') else '通道 2' if str(raw.get('seed','')).endswith('.2') else '单通道'
            result.update(display_name=' · '.join(filter(None,[raw.get('input_reason') or 'Wannier90 冻结输入',channel,raw.get('created_at','')[:19].replace('T',' ')])),stage='wannier90',seed=raw.get('seed'),parent_attempt_id=raw.get('parent_attempt_id'),parameters=tags,parameter_origin='冻结 .win',files={str(raw.get('seed') or 'wannier90')+'.win':{'sha256':raw.get('win_sha256')}})
            return result
        with zipfile.ZipFile(ex.ROOT/'inputs'/(key+'.zip')) as archive:
            if archive.getinfo('manifest.json').file_size>1024*1024:raise ValueError('输入清单过大')
            manifest=json.loads(archive.read('manifest.json'))
            result.update(display_name=manifest_note(manifest) or '已保存的计算输入',stage=manifest.get('stage'),files=manifest.get('files') or {},species=manifest.get('species') or [],geometry_sha256=manifest.get('geometry_sha256'))
            text=record.get('final_incar')
            if not text:
                if archive.getinfo('INCAR').file_size>256*1024:raise ValueError('INCAR 过大')
                text=archive.read('INCAR').decode()
            tags={}
            for line in text.splitlines():
                line=re.split(r'[!#]',line,1)[0]
                for part in line.split(';'):
                    if '=' in part:
                        tag,value=part.split('=',1);tags[tag.strip().upper()]=' '.join(value.split())
            result['parameters']=tags;result['parameter_origin']='实际准备 INCAR' if record.get('final_incar') else '冻结 INCAR'
            if manifest.get('sampling_mode')=='spacing':result['kpoints']=manifest.get('sampling_note','INCAR KSPACING')
            elif archive.getinfo('KPOINTS').file_size<=256*1024:result['kpoints']=archive.read('KPOINTS').decode()[:1000]
    except (OSError,ValueError,KeyError,TypeError,AttributeError,zipfile.BadZipFile,UnicodeError) as exc:result['warning']='冻结输入暂不可读：'+str(exc)[:200]
    return result


def sources(record):
    rows=[]
    for field in ('chain_source_snapshot','restart_snapshot','dependency_snapshot','source_snapshot'):
        snapshot=record.get(field)
        if not isinstance(snapshot,dict):continue
        key=next((snapshot[k] for k in ('source_attempt_id','upstream_attempt_id','parent_attempt_id','attempt_id') if snapshot.get(k)),None)
        files=snapshot.get('files') or {}
        rows.append({'type':field,'attempt_id':key,'files':list(files) if isinstance(files,(dict,list)) else [],'reason':snapshot.get('reason'),'path':snapshot.get('source_path_absolute') or snapshot.get('source_path')})
    if record.get('parent_attempt_id') and not any(r['attempt_id']==record['parent_attempt_id'] for r in rows):rows.append({'type':'wannier_parent','attempt_id':record['parent_attempt_id'],'files':[]})
    return rows


def read_cache(record):
    try:
        value=json.loads((ex.ROOT/'result-summaries'/(record['id']+'.json')).read_text())
        if value['signature']==signature(record):return value
    except (OSError,ValueError,KeyError):pass
    return None


def summary(project_id,key):
    record=ex.get(key)
    if record.get('project_id')!=project_id:raise ValueError('结果不属于当前项目')
    from .analysis_datasets import context
    return summarize_record(record,*context())


def summarize_record(record,projects,attempts):
    key=record['id']
    cached=read_cache(record)
    project=projects.get(record.get('project_id')) or {}
    source_rows=sources(record)
    for source in source_rows:
        item=attempts.get(source.get('attempt_id')) or {}
        node=next((n for n in project.get('nodes',[]) if n['id']==item.get('node_id')),{})
        source['display_name']=' · '.join(filter(None,[node.get('data',{}).get('label') or item.get('kind') or item.get('stage_slug') or '历史计算来源',item.get('job_id') or item.get('created_at','')[:19].replace('T',' ')]))
    from .source_contracts import electronic
    frozen = frozen_input(record)
    evidence = record.get('evidence') or {}
    candidate = (frozen.get('stage') == 'scf' and record['state'] == 'COMPLETED'
                 and evidence.get('vasp_timing') and evidence.get('wrapper_exit') in (None, 0)
                 and evidence.get('output_sanity', True) and electronic(evidence))
    if candidate and record.get('path_schema')=='fpilot.external-vasp.v1':
        from .artifacts import cached_listing
        candidate = any(f['name']=='CHGCAR' and f['size_bytes'] for f in (cached_listing(record) or {}).get('files',[]))
    return {'attempt_id':key,'state':record['state'],'evidence':evidence,'input':frozen,'dos_source_candidate':bool(candidate),
            'sources':source_rows,'metrics':cached['row'].get('metrics') if cached else None,
            'metrics_error':cached['row'].get('error') if cached else None,'metrics_checked_at':cached['checked_at'] if cached else None,
            'remote_checked':False,'cache_status':'available' if cached else 'not-read'}
