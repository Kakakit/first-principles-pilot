"""Read a complete collinear VASP 6 d shell and rotate complex amplitudes before binning."""
import numpy as np
from pathlib import Path

ORDER = ['dz2', 'dxz', 'dyz', 'dx2-y2', 'dxy']

def load_eigenval(path):
    with Path(path).open() as f:
        for _ in range(5):
            next(f)
        _, nk, nb = map(int, next(f).split())
        energies, weights, coords = [], [], []
        for k in range(nk):
            if next(f).strip():
                raise ValueError('EIGENVAL k 点块边界无效')
            x,y,z,w = map(float,next(f).split())
            coords.append([x,y,z]); weights.append(w)
            rows=np.array([list(map(float,next(f).split())) for _ in range(nb)])
            if rows.shape != (nb,5) or not np.array_equal(rows[:,0],np.arange(1,nb+1)):
                raise ValueError('需共线双自旋 EIGENVAL 和连续能带编号')
            energies.append(rows[:,1:3])
    weights=np.asarray(weights)
    if not np.allclose(weights,1/nk,rtol=1e-5,atol=1e-10) or len(np.unique(np.round(np.mod(coords,1),7),axis=0))!=nk:
        raise ValueError('需要完整均匀 k 网格和等权重')
    energies=np.asarray(energies).transpose(2,0,1)
    if not np.isfinite(energies).all():raise ValueError('EIGENVAL 含非有限能量')
    return energies, weights/weights.sum()

def project(path,eigen,frames,fermi,*,compact=False):
    from scipy.ndimage import gaussian_filter1d
    energies,weights=load_eigenval(eigen)
    width=.08
    step=.01
    lower=np.floor((energies.min()-fermi-6*width)/step)*step
    upper=np.ceil((energies.max()-fermi+6*width)/step)*step
    grid=np.arange(round((upper-lower)/step)+1)*step+lower
    nspin,nk,nb=energies.shape
    sites=list(frames)
    rotations=np.array([frames[s] for s in sites])
    if not np.allclose(rotations@rotations.transpose(0,2,1),np.eye(5),atol=1e-10): raise ValueError('d 轨道旋转矩阵不正交')
    bins=np.zeros((2,nspin,len(sites),5,len(grid)))
    upper_i,upper_j=np.triu_indices(5)
    cross_bins=np.zeros((nspin,len(sites),len(upper_i),len(grid))) if compact else None
    max_error=0.
    with Path(path).open() as f:
        header=f.readline().split('#')[0].split()
        ns,nk1,nb1,nproj=map(int,header[:4])
        if (ns,nk1,nb1)!=(nspin,nk,nb):raise ValueError('LOCPROJ 与 EIGENVAL 的自旋、k 点、能带数不同')
        rows=[]
        line=f.readline()
        while line and not line.lstrip().startswith('ISITE'):line=f.readline()
        for _ in range(nproj):
            cols=line.strip().split(':')
            if not cols[0].strip()=='ISITE' or 'PAW projector' not in line:raise ValueError('需有逐位点 PAW 径向投影标签')
            rows.append((int(cols[1].split()[0]),cols[-1].strip()))
            line=f.readline()
        indices=[]
        for site in sites:
            target=[(site,name) for name in ORDER]
            if any(rows.count(key)!=1 for key in target):raise ValueError('指定原子缺失完整且唯一的五个 d 分量')
            indices.append([rows.index(key) for key in target])
        for spin in range(ns):
            for k in range(nk):
                amps=np.empty((nb,nproj),complex)
                for band in range(nb):
                    while line and not line.strip():line=f.readline()
                    fields=line.split()
                    if len(fields)<6 or fields[0]!="orbital" or tuple(map(int,fields[1:4]))!=(spin+1,k+1,band+1) or abs(float(fields[4])-energies[spin,k,band])>1e-4:
                        raise ValueError('逐态能量或编号与 EIGENVAL 不一致')
                    for j in range(nproj):
                        fields=next(f).split()
                        if len(fields)!=3 or int(fields[0])!=j+1:
                            raise ValueError("LOCPROJ 投影序号或复数列不完整")
                        amps[band,j]=complex(float(fields[1]),float(fields[2]))
                    line=f.readline()
                if not np.isfinite(amps).all():raise ValueError('LOCPROJ 中含非有限投影')
                c=amps[:,indices]
                g=np.abs(c)**2
                loc=np.abs(np.einsum('aij,baj->bai',rotations,c))**2
                max_error=max(max_error,float(np.abs(g.sum(-1)-loc.sum(-1)).max()))
                x=(energies[spin,k]-fermi-lower)/step
                left=x.astype(int)
                frac=x-left
                if compact:
                    pairs=(c[:,:,upper_i]*c[:,:,upper_j].conj()).real
                    for a in range(len(sites)):
                        for m in range(len(upper_i)):
                            w=pairs[:,a,m]*weights[k]
                            np.add.at(cross_bins[spin,a,m],left,w*(1-frac))
                            np.add.at(cross_bins[spin,a,m],left+1,w*frac)
                    continue
                for basis,vals in enumerate((g,loc)):
                    for a in range(len(sites)):
                        for m in range(5):
                            w=vals[:,a,m]*weights[k]
                            np.add.at(bins[basis,spin,a,m],left,w*(1-frac))
                            np.add.at(bins[basis,spin,a,m],left+1,w*frac)
        if line.strip() or any(l.strip() for l in f):raise ValueError('LOCPROJ 尾部存在未解析记录')
    if max_error>1e-8:raise ValueError('逐态 d 壳权重不守恒')
    spectra=gaussian_filter1d(cross_bins if compact else bins,width/step,axis=-1,mode='constant',truncate=5)/step
    return grid,spectra,{'nk':nk,'nbands':nb,'spin':ns,'state_trace_error':max_error,'sigma_ev':width,'step_ev':step}
