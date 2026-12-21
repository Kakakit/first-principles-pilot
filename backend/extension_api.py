"""One generic API for every v2 package; legacy reports keep their old routes."""
from fastapi import APIRouter, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse
import subprocess
import zipfile
from . import extension_protocol as p, extension_runs as runs, extension_remote as remote, extension_environments as environments, extension_presentations as views, servers

router=APIRouter(prefix='/api/extension-host')

def call(function,*args,**kwargs):
    try:return function(*args,**kwargs)
    except (ValueError,KeyError,TypeError,OSError,subprocess.TimeoutExpired,zipfile.BadZipFile) as exc:
        from .action_issues import error_detail
        raise HTTPException(422,error_detail(exc)) from exc

@router.get('/packages')
def packages():return {'packages':call(p.catalog)}

@router.post('/packages/import')
def import_package(payload:dict):
    if set(payload)=={'path'}:return call(p.install_directory,payload['path'])
    if set(payload)=={'base64'}:return call(p.import_zip,payload['base64'])
    raise HTTPException(422,'请选择本地目录或单个 ZIP')

@router.post('/packages/{key}/install')
def install(key:str):return call(p.install_builtin,key)

@router.put('/packages/{key}/enabled')
def enabled(key:str,payload:dict):
    if set(payload)!={'enabled'} or type(payload['enabled']) is not bool:raise HTTPException(422,'enabled 须为布尔值')
    return call(p.enable,key,payload['enabled'])

@router.post('/packages/{key}/doctor')
def doctor(key:str,payload:dict=None):
    result=call(environments.check,key,payload)
    return {**p.public(p.installed(key),p.registry()['installed'][key]),**result}

@router.put('/packages/{key}/runtime')
def package_runtime(key:str,payload:dict):return call(environments.save_override,key,payload)

@router.delete('/packages/{key}')
def uninstall(key:str):return call(p.uninstall,key)

@router.get('/runtimes')
def runtimes():return {'runtimes':remote.runtimes(),'aliases':call(servers.registered_profiles),'local':environments.local_default(),'overrides':environments.settings()['overrides']}

@router.post('/runtimes/{alias}/use-site')
def use_site_runtime(alias:str):return call(remote.use_site_runtime,alias)

@router.put('/runtimes/local')
def local_runtime(payload:dict):return call(environments.save_local,payload)

@router.get('/runtimes/{alias}/config')
def runtime_config(alias:str):return call(servers.select_profile,alias)

@router.put('/runtimes')
def save_runtime(payload:dict):return call(remote.save_runtime,payload)

@router.get('/sources')
def sources(project_id:str):return call(runs.source_catalog,project_id)

@router.post('/context')
def context(payload:dict):return call(runs.context,payload)

@router.post('/preflight')
def preflight(payload:dict):
    from .extension_preflight import preflight as inspect
    return call(inspect,payload)

@router.post('/batch/receipts')
def batch_receipts(payload:dict):
    from .extension_batch import receipts
    return call(receipts,payload)

@router.post('/batch/preflight')
def batch_preflight(payload:dict):
    from .extension_batch import inspect
    return call(inspect,payload)

@router.post('/batch/confirm')
def batch_confirm(payload:dict):
    from .extension_batch import confirm
    return call(confirm,payload)

@router.post('/check')
def check(payload:dict):return call(runs.check,payload)

@router.post('/preview')
def preview(payload:dict):return call(runs.preview,payload)

@router.post('/analyses')
def start(payload:dict):return call(runs.start,payload)

@router.get('/analyses')
def history(project_id:str=None,attempt_id:str=None,ids:str=None):
    if ids is not None:
        return {'analyses':call(runs.card_records,project_id,ids)}
    return {'analyses':call(runs.history,project_id,attempt_id)}

@router.get('/comparison-choices')
def comparison_choices(project_id:str):
    return {'choices':call(runs.comparison_choices,project_id)}

@router.get('/card-states')
def card_states(project_id:str,ids:str):
    return {'states':{r['id']:r['state'] for r in call(runs.card_records,project_id,ids)}}

@router.get('/reusable-analyses')
def reusable_analyses(project_id:str,analysis_id:str,extension_id:str):
    return {'analyses':call(runs.reusable_analyses,project_id,analysis_id,extension_id)}

@router.get('/project-artifacts')
def project_artifacts(project_id:str,producer:str,name:str):
    return {'artifacts':call(runs.project_artifacts,project_id,producer,name)}

@router.get('/analyses/{key}')
def analysis(key:str):return call(runs.get,key)

@router.get('/analyses/{key}/progress')
def progress(key:str):return call(runs.progress,key)

@router.put('/analyses/{key}/note')
def update_note(key:str,payload:dict):return call(runs.update_note,key,payload)

@router.post('/analyses/{key}/observe')
def observe(key:str):return call(runs.observe,key)

@router.post('/analyses/{key}/refresh')
def refresh(key:str):return call(runs.refresh,key)

@router.post('/analyses/{key}/presentation')
def presentation(key:str):return call(views.schedule,key)

@router.get('/analyses/{key}/presentation/{version}/state')
def presentation_state(key:str,version:str):return call(views.state,key,version)

@router.put('/analyses/{key}/presentation/{version}/state')
def presentation_save_state(key:str,version:str,payload:dict):return call(views.save_state,key,version,payload)

@router.get('/analyses/{key}/presentation/{version}/files/{name:path}')
def presentation_file(key:str,version:str,name:str):
    path,media=call(views.asset,key,version,name)
    return FileResponse(path,media_type=media,headers={'X-Content-Type-Options':'nosniff','Content-Security-Policy':"sandbox allow-scripts allow-downloads; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'"})

@router.get('/analyses/{key}/files/{name:path}')
def output(key:str,name:str):
    path,media=call(runs.output,key,name)
    return FileResponse(path,media_type=media,filename=path.name)


@router.get('/analyses/{key}/remote-cleanup')
def preview_analysis_cleanup(key:str,project_id:str=None):
    from . import file_lifecycle
    return call(file_lifecycle.analysis_cleanup_preview,key,project_id)


@router.post('/analyses/{key}/remote-cleanup')
def clean_analysis_directory(key:str,payload:dict,background_tasks:BackgroundTasks):
    from . import file_lifecycle
    receipt=call(file_lifecycle.clean_analysis_directory,key,payload)
    background_tasks.add_task(file_lifecycle.tick)
    return receipt
