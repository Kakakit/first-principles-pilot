"""File collection is separate from scientific submission."""
from urllib.parse import urlsplit
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from . import file_downloads, file_transfers as transfers

router=APIRouter(prefix='/api/file-transfers')


def call(function,*args):
    try:return function(*args)
    except (ValueError,OSError,KeyError,TypeError) as exc:raise HTTPException(400,str(exc))


@router.get('')
def listing(project_id:str=None):return {'jobs':call(transfers.listing,project_id)}


@router.post('')
def request(payload:dict):
    if 'references' in payload:
        return {'jobs':call(transfers.request_batch,payload.get('project_id'),payload['references'])}
    return call(transfers.request,payload.get('project_id'),payload.get('reference'))


def _local(request: Request):
    hosts = ('127.0.0.1','localhost','::1')
    origin = request.headers.get('origin')
    if (not request.client or request.client.host not in hosts or request.url.hostname not in hosts
            or origin and urlsplit(origin).hostname not in hosts):
        raise HTTPException(403,'请在本机工作台设置和使用下载目录')


@router.get('/directory')
def directory():
    return {'directory':call(file_downloads.directory)}


@router.post('/choose-directory')
def choose_directory(request: Request, payload: dict):
    _local(request)
    return {'directory':call(file_downloads.pick_directory)}


@router.post('/downloads')
def download_files(request: Request, payload: dict):
    _local(request)
    return call(file_downloads.enqueue, payload.get('project_id'), payload.get('producer_kind'),
                payload.get('producer_id'), payload.get('files'), payload.get('directory'))


@router.get('/{key}')
def get(key:str):return call(transfers.get,key)


@router.post('/{key}/{operation}')
def action(key:str,operation:str):return call(transfers.action,key,operation)


@router.get('/{key}/download')
def download(key:str):
    path,name=call(transfers.download,key)
    return FileResponse(path,filename=name,media_type='application/octet-stream')
