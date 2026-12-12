"""Build a portable spectral matrix from VASP 6 Pr amplitudes at the source."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import os
import numpy as np
from project_spectra import ORDER, project

NAME='locproj-d-spectral.npz'
FILES=('EIGENVAL','POSCAR','KPOINTS','DOSCAR','OUTCAR')

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def build(root):
    raw=root/'LOCPROJ'
    with raw.open() as f:
        dims=list(map(int,next(f).split()[:4]))
        site_ids=[]
        for _ in range(dims[3]):
            line=next(f)
            if not line.strip().startswith('ISITE:'):raise ValueError('LOCPROJ 位点表不完整')
            site_ids.append(int(line.split(':')[1].split()[0]))
    sites=sorted(set(site_ids))
    with (root/'DOSCAR').open() as f:
        for _ in range(6):line=next(f)
        ef=float(line.split()[3])
    frames={i:np.eye(5) for i in sites}
    grid,matrix,audit=project(raw,root/'EIGENVAL',frames,ef,compact=True)
    meta={'schema':'fpilot.real-d-spectral-matrix.v1','labels':ORDER,'sites':sites,'fermi_ev':ef,
          'audit':audit,'sources':{n:digest(root/n) for n in FILES},'locproj_sha256':digest(raw)}
    with tempfile.NamedTemporaryFile(dir=root,suffix='.npz') as tmp:
        np.savez_compressed(tmp,energy=grid,matrix=matrix,metadata=json.dumps(meta))
        tmp.flush()
        os.link(tmp.name,root/NAME)
    print(root/NAME)

def rotate(path,files,frames,fermi):
    with np.load(path,allow_pickle=False) as data:
        meta=json.loads(str(data['metadata']))
        if meta['schema']!='fpilot.real-d-spectral-matrix.v1' or meta['labels']!=ORDER or abs(meta['fermi_ev']-fermi)>1e-6:
            raise ValueError('局域谱矩阵的基底或费米能不一致')
        if any(meta['sources'][name]!=digest(value) for name,value in files.items()):
            raise ValueError('局域谱矩阵与所选计算文件的来源不一致')
        grid=data['energy'];packed=data['matrix']
    sites=meta['sites'];n=len(grid)
    if packed.shape!=(2,len(sites),15,n) or n<2 or not np.all(np.diff(grid)>0) or not np.isfinite(packed).all():
        raise ValueError('谱矩阵维度或数据无效')
    if not set(frames)<=set(sites):raise ValueError('谱矩阵缺少所选中心原子的 d 壳')
    vals=packed[:,[sites.index(a) for a in frames]]
    i,j=np.triu_indices(5)
    r=np.asarray(list(frames.values()))
    factors=r[:,:,i]*r[:,:,j]*np.where(i==j,1.,2.)
    local=np.einsum('amt,sate->same',factors,vals)
    glob=vals[:,:,i==j]
    err=float(np.max(np.abs(local.sum(2)-glob.sum(2))))
    if err>1e-8 or local.min() < -1e-9:raise ValueError('谱矩阵旋转未通过 d 壳守恒或非负性检查')
    return grid,np.stack([glob,local]),dict(meta['audit'],dos_trace_error=err,locproj_sha256=meta['locproj_sha256'])

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    build(parser.parse_args().directory.resolve())
