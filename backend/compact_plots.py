"""Remote extraction with the same scientific parsers used by local plots.

Only derived, individually bounded files cross the controlled transfer boundary.
"""
import ast
import gzip
import json
import shlex
import shutil
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath
import numpy as np
from . import execution, remote_paths, remote_transport, safe_files, recycle, external_vasp
from .storage import ROOT

VERSION = 2
CACHE = ROOT / 'compact-plot-data'


def identity(record, kind):
    return execution.hashlib.sha256(json.dumps([VERSION, record['id'], record['config']['alias'],
        external_vasp.observation(record)['root'] if external_vasp.external(record) else execution.attempt_path(record)['shell'], kind]).encode()).hexdigest()


def local(record, kind):
    recycle.assert_available('attempts', record['id'], record)
    directory = CACHE / identity(record,kind)
    path = directory / 'receipt.json'
    if not path.exists() or not (directory / 'data.npz').exists(): return None
    value = json.loads(path.read_text())
    return {**value, 'cached': True, 'directory': str(directory)}


def _parser_source(names):
    """Resolve top-level definitions by name in one consistent source snapshot."""
    path = Path(__file__).with_name('interactive_plots.py')
    source = path.read_text(encoding='utf-8')
    lines = source.splitlines(keepends=True)
    definitions = {}
    for node in ast.parse(source, filename=str(path)).body:
        if isinstance(node, ast.FunctionDef):
            name = node.name
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        else:
            continue
        if name in names:
            definitions[name] = ''.join(lines[node.lineno - 1:node.end_lineno])
    return '\n'.join(definitions[name] for name in names)


def _python_command(alias, source):
    from .analysis_queue import interpreter
    compile(source, '<工作台绘图脚本>', 'exec')
    return shlex.quote(interpreter(alias)) + ' -c ' + shlex.quote(source)


def script(record, kind, output):
    from .extension_remote import runtimes
    cores=max(1,int(runtimes().get(record['config']['alias'],{}).get('cores') or 1))
    functions = ['_sha','_pband_names','_species','_canonical','_doscar','_eigenval','_pband',
                 '_outcar_info','_check_procar_eigenval','_procar','_kpath_labels']
    source = _parser_source(['NUMBER', 'PBAND_COLUMNS', *functions])
    source = ('from __future__ import annotations\nimport os,json,re,math,hashlib,stat,time\n'
              'from pathlib import Path\n'
              'for name in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):os.environ[name]='+repr(str(cores))+'\n'
              'import numpy as np\n'
              +source)
    from .source_contracts import source_path
    request = {'root': source_path(record), 'external': external_vasp.external(record), 'output': output, 'kind':kind,
               'attempt_id':record['id'],'host':record['config']['alias']}
    source += '\nREQUEST='+repr(request)+'\n'+EXTRACT
    return _python_command(record['config']['alias'], source)


EXTRACT = r'''
started=time.monotonic()
root=Path(REQUEST['root'] if REQUEST.get('external') else os.path.expandvars(REQUEST['root']));out=Path(os.path.expandvars(REQUEST['output']))
out.parent.mkdir(parents=True,exist_ok=True)
work=out.parent/'arrays';work.mkdir(exist_ok=True)
sources=[];before={}
def take(path):
    s=os.stat(path,follow_symlinks=False)
    if not stat.S_ISREG(s.st_mode) or s.st_size<=0:raise ValueError('missing ordinary nonempty file: '+str(path))
    before[str(path)]=(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    row={'attempt_id':REQUEST['attempt_id'],'host':REQUEST['host'],'remote_dir':str(path.parent),
         'name':path.name,'size_bytes':s.st_size,'modified_at':str(s.st_mtime_ns),
         'verification_mode':'metadata'}
    if path.name in ('KPOINTS','POSCAR','INCAR','EIGENVAL'):row['sha256']=_sha(path);row['verification_mode']='content'
    sources.append(row)
    return path
poscar=take(root/'POSCAR');outcar=take(root/'OUTCAR')
species=_species(poscar);elements=list(dict.fromkeys(species))
outcar_info=_outcar_info(outcar);reference=outcar_info['reference']
if reference is None:raise ValueError('OUTCAR has no Fermi energy')
sources[-1].update(sha256=outcar_info['sha256'],verification_mode='content')
generation=None
if REQUEST['kind']=='band':
    eigenval=take(root/'EIGENVAL');kpoints=take(root/'KPOINTS')
    found=_pband_names(elements,{p.name for p in root.glob('PBAND_*.dat') if p.is_file() and p.stat().st_size>0})
    procar=root/'PROCAR'
    if procar.exists() or procar.is_symlink():
        meta=_procar(take(procar),species,work,outcar_info['noncollinear'],eigenval)
        sources[-1].update(sha256=meta.pop('procar_sha256'),verification_mode='content')
        generation={'tool':'fpilot.procar-reader','version':1,'projection_component':meta['projection_component']}
    elif found:
        mode,names=found
        files=[take(root/name) for name in names]
        if (mode=='soc')!=outcar_info['noncollinear']:raise ValueError('PBAND SOC mode does not match OUTCAR')
        meta=_pband(files,elements,mode,eigenval,work)
    else:
        raise ValueError('缺少 PROCAR，也没有可读取的完整 PBAND 历史文件')
    meta['kpath_labels']=_kpath_labels(kpoints,meta['nk'])
    meta['kpath_breaks']=[r['index'] for r in meta['kpath_labels'][2::2]]
else:
    meta=_doscar(take(root/'DOSCAR'),species,work)
meta['energy_reference']=reference
for name,identity in before.items():
    s=os.stat(name,follow_symlinks=False)
    if (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)!=identity:raise ValueError('source changed during extraction: '+name)
arrays={p.stem:np.load(p,mmap_mode='r') for p in work.glob('*.npy')}
if REQUEST['kind']=='band':
    for name in ('band_energy','band_weight'):arrays[name]=arrays[name][:meta['spins']]
receipt={'schema':'fpilot.compact-projection.v1','metadata':meta,'sources':sources,'generation':generation,
         'parse_seconds':time.monotonic()-started,'kind':REQUEST['kind'],
         'poscar_text':poscar.read_text()}
if REQUEST['kind']=='band':
    receipt['kpoints_text']=kpoints.read_text()
    receipt['eigenval_text']=eigenval.read_text()
# Preserve all orbitals and k points; no downsampling and no partitioned transfer.
candidate=out.with_name('data-build.npz')
try:
    np.savez_compressed(str(candidate),metadata=np.array(json.dumps(receipt)),**arrays)
    if candidate.stat().st_size>10485760:
        receipt.update(remote_only=True,remote_directory=str(work))
        receipt.pop('eigenval_text',None)
        small={}
        if REQUEST['kind']=='dos':
            small={name:arrays[name] for name in ('dos_energy','dos_total')}
            receipt['metadata']['local_total']=True
        np.savez_compressed(str(candidate),metadata=np.array(json.dumps(receipt)),**small)
        if small and candidate.stat().st_size>10485760:
            receipt['metadata'].pop('local_total')
            np.savez_compressed(str(candidate),metadata=np.array(json.dumps(receipt)))
        if candidate.stat().st_size>10485760:raise ValueError('绘图摘要仍超过 10 MiB，原始数据保留在服务器')
    candidate.replace(out)
finally:
    candidate.unlink(missing_ok=True)
print('FPILOT_COMPACT='+json.dumps({'bytes':out.stat().st_size,'parse_seconds':receipt['parse_seconds']}))
'''


def fetch(record, kind, force=False):
    from .attempt_operations import locked
    upstream=(record.get('dependency_snapshot') or {}).get('upstream_attempt_id') if kind=='band' else None
    with locked({record['id'],upstream}-{None}):
        return _fetch(record,kind,force)


def _fetch(record,kind,force):
    from . import remote_cache, remote_energy
    key=identity(record,kind)
    with remote_cache.singleflight('plot-data',{'key':key}):
        cached=local(record,kind)
        if cached and not force:return cached
        from . import servers
        output=servers.scratch_root(record['config']['alias'],'compact-plots')+'/'+key+'/data.npz'
        companion=script(record,kind,output)
        scf=None
        if kind=='band' and (record.get('dependency_snapshot') or {}).get('upstream_attempt_id'):
            scf=execution.get(record['dependency_snapshot']['upstream_attempt_id'])
            recycle.assert_available('attempts',scf['id'],scf)
            if scf['config']['alias']!=record['config']['alias']:raise ValueError('绘图 SCF 来源服务器不一致')
            companion += '\n'+remote_energy.command(scf,remote_cache.read('energy',remote_energy.identity(scf)))
        started=time.monotonic()
        from .analysis_queue import slot
        with slot(record['config']['alias']),tempfile.TemporaryDirectory(prefix='fpilot-compact-') as temporary:
            recycle.assert_available('attempts',record['id'],record)
            target=Path(temporary)/'data.npz'
            receipt=safe_files.pull_many(record['config']['alias'],[{'remote_path':output,'destination':str(target)}],
                companion_command=companion,timeout=1500,lane='analysis')
            with np.load(target,allow_pickle=False) as data:
                value=json.loads(str(data['metadata']))
            if scf:
                reference=remote_energy.store(scf,receipt['companion_stdout'])
                value['metadata']['energy_reference']={**reference,'scf_attempt_id':scf['id']}
                value['sources'].append({'attempt_id':scf['id'],'host':scf['config']['alias'],
                    'name':'OUTCAR','sha256':reference['outcar_sha256'],**reference['source_receipt']})
            directory=CACHE/key;directory.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(target,directory/'data.npz')
            value.update(transferred_bytes=target.stat().st_size,prepare_seconds=time.monotonic()-started,
                         timing=receipt.get('timing'),cached=False,directory=str(directory))
            (directory/'receipt.json').write_text(json.dumps(value,ensure_ascii=False))
            return value


def install(value, destination):
    with np.load(Path(value['directory'])/'data.npz',allow_pickle=False) as data:
        for name in data.files:
            if name!='metadata':np.save(destination/(name+'.npy'),data[name])


SELECTION_SWEEP = r'''
cutoff=time.time()-3600
for prior in output.parent.glob('selection-*.json.gz'):
    try:
        if (re.fullmatch(r'selection-[a-f0-9]{32,64}\.json\.gz',prior.name)
                and not prior.is_symlink() and prior.is_file() and prior.stat().st_mtime < cutoff):
            prior.unlink(missing_ok=True)
    except OSError:
        pass
'''


def selected_series(meta, selected, emin, emax, directory):
    """Keep oversized arrays remote; return one bounded selected projection, with no sampling loss."""
    from . import interactive_plots as plots, remote_cache
    plots._selection(meta,selected)
    cache_identity={'sources':meta['sources'],'selected':selected,'emin':emin,'emax':emax,'version':VERSION}
    cached=remote_cache.read('selected-projection',cache_identity)
    if cached:return cached['series']
    def part(kind):
        info={**meta,'band':meta['band'] if kind=='band' else None,'dos':meta['dos'] if kind=='dos' else None}
        remote=meta.get('remote_parts',{}).get(kind)
        if not remote or (kind=='dos' and not selected and meta['dos'].get('local_total')):
            return plots._series_data(info,directory,selected,emin,emax)
        record=execution.get(remote['attempt_id']);recycle.assert_available('attempts',record['id'],record)
        root=remote['remote_directory']
        functions=(' _selection _orbital_indexes _reciprocal_lattice _series_data').split()
        source='from __future__ import annotations\nimport json,math,gzip,os,re,time\nfrom pathlib import Path\nimport numpy as np\n'
        source+=_parser_source(['ORBITAL_GROUPS', *functions])
        # The same series function uses the attempt POSCAR for reciprocal coordinates.
        source+='\nmeta='+repr(info)+'\nroot=Path('+repr(root)+')\n'
        source+='folder=root/'+repr(record['id'])+';folder.mkdir(exist_ok=True)\n'
        poscar=(directory/record['id']/'POSCAR').read_text()
        source+='poscar=folder/"POSCAR"\nif not poscar.is_file() or poscar.read_text()!='+repr(poscar)+':poscar.write_text('+repr(poscar)+')\n'
        source+='data=_series_data(meta,root,'+repr(selected)+','+repr(emin)+','+repr(emax)+')\n'
        output=str(PurePosixPath(root).parent/('selection-'+uuid.uuid4().hex+'.json.gz'))
        source+='output=Path('+repr(output)+')\n'
        source+=SELECTION_SWEEP
        source+='with gzip.open(str(output),"wt") as stream:json.dump(data,stream)\n'
        source+='if output.stat().st_size>10485760:raise ValueError("所选投影仍超过 10 MiB，请减少同时显示的轨道；不缩减 k 点或能带")\n'
        from .analysis_queue import slot,environment
        command=environment()+_python_command(record['config']['alias'], source)
        with slot(record['config']['alias']),tempfile.TemporaryDirectory(prefix='fpilot-selected-') as temp:
            recycle.assert_available('attempts',record['id'],record)
            target=Path(temp)/'selected.json.gz'
            safe_files.pull_many(record['config']['alias'],[{'remote_path':output,'destination':str(target)}],companion_command=command,lane='analysis',timeout=180)
            try:
                with gzip.open(target,'rt') as stream:return json.load(stream)
            finally:
                # Transfer acknowledged; this nonce belongs to this request.
                # An interrupted transfer leaves its file for the age-gated sweep.
                execution.ssh(record['config']['alias'],'rm -f -- '+remote_paths.shell_path(output),timeout=20,mutating=True,lane='analysis')
    with remote_cache.singleflight('selected-projection',cache_identity),remote_transport.operation('selected-projection'):
        cached=remote_cache.read('selected-projection',cache_identity)
        if cached:return cached['series']
        kinds=[kind for kind in ('band','dos') if meta.get(kind)]
        values=remote_transport.parallel([lambda kind=kind:part(kind) for kind in kinds])
        result={'id':meta['id'],'band':None,'dos':None,'selection':selected,'emin':emin,'emax':emax,
                'compatible':meta.get('compatible',True),'compatibility_note':meta.get('compatibility_note','')}
        for kind,value in zip(kinds,values):result[kind]=value[kind]
        remote_cache.write('selected-projection',cache_identity,{'series':result})
        return result
