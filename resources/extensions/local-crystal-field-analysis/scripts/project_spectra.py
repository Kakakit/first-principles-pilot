"""Read a complete collinear VASP 6 d shell and rotate complex amplitudes before binning."""
import numpy as np
from pathlib import Path

ORDER = ['dz2', 'dxz', 'dyz', 'dx2-y2', 'dxy']

def dimensions(path):
    with Path(path).open('rb') as stream:
        header=stream.readline().split(b'#')[0].split()
    if len(header)!=4 or not all(v.isdigit() for v in header):
        raise ValueError('LOCPROJ 文件头缺少自旋、k 点、能带或投影数')
    ns,nk,nb,nproj=map(int,header)
    if ns!=2 or min(nk,nb,nproj)<1:
        raise ValueError('局域 d-PDOS 需要共线双自旋的非空 LOCPROJ')
    return ns,nk,nb,nproj


def read_energies(path,shape):
    # Determine the spectral range without retaining the large amplitude array.
    ns,nk,nb=shape
    values=np.empty(shape)
    count=0
    with Path(path).open('rb') as stream:
        for row in stream:
            if not row.lstrip().startswith(b'orbital'):continue
            fields=row.split()
            spin,index=divmod(count,nk*nb)
            k,band=divmod(index,nb)
            if spin>=ns or len(fields)<6 or tuple(map(int,fields[1:4]))!=(spin+1,k+1,band+1):
                raise ValueError('LOCPROJ 的自旋、k 点或能带编号不连续')
            values[spin,k,band]=float(fields[4])
            count+=1
    if count!=values.size or not np.isfinite(values).all():
        raise ValueError('LOCPROJ 逐态能量缺失或含非有限值')
    return values


def check_eigenval(path,energies):
    """Compare energy distributions, never pair IBZ indices with full mesh indices."""
    if path is None:return {'eigenval_check':'未提供'}
    ns,nk,nb=energies.shape
    with Path(path).open() as stream:
        for _ in range(5):next(stream)
        _,nir,bands=map(int,next(stream).split())
        if not 0<nir<=nk or bands!=nb:
            raise ValueError('EIGENVAL 与 LOCPROJ 能带数或网格不匹配')
        ref=np.empty((ns,nir,nb))
        multiplicities=[]
        for k in range(nir):
            if next(stream).strip():raise ValueError('EIGENVAL k 点块边界无效')
            x,y,z,w=map(float,next(stream).split())
            mult=round(w*nk)
            if mult<1 or abs(w*nk-mult)>1e-4:
                raise ValueError('EIGENVAL 权重无法还原完整均匀网格')
            multiplicities.append(mult)
            for band in range(nb):
                row=next(stream).split()
                if len(row)!=5 or int(row[0])!=band+1:
                    raise ValueError('需共线双自旋 EIGENVAL 和连续能带编号')
                ref[:,k,band]=row[1:3]
    if sum(multiplicities)!=nk or not np.isfinite(ref).all():
        raise ValueError('EIGENVAL 总权重或能量无效')
    expanded=np.repeat(ref,multiplicities,axis=1)
    error=float(np.max(np.abs(np.sort(expanded,axis=1)-np.sort(energies,axis=1))))
    if error>1e-4:raise ValueError('EIGENVAL 加权能谱与 LOCPROJ 不一致，请核对来源或取消可选核验')
    return {'eigenval_check':'按自旋和能带核对加权能谱','eigenval_nk':nir,'max_energy_error_ev':error}

def project(path,eigen,frames,fermi,*,compact=False):
    from scipy.ndimage import gaussian_filter1d
    ns,nk,nb,nproj=dimensions(path)
    energies=read_energies(path,(ns,nk,nb))
    try:audit=check_eigenval(eigen,energies)
    except StopIteration as exc:raise ValueError('EIGENVAL 文件截断') from exc
    if not np.isfinite(fermi):raise ValueError('DOSCAR 费米能无效')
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
    raw_weight=np.zeros(bins.shape[:-1])
    raw_first=np.zeros_like(raw_weight)
    with Path(path).open() as f:
        header=f.readline().split('#')[0].split()
        if tuple(map(int,header))!=(ns,nk,nb,nproj):raise ValueError('LOCPROJ 文件头发生变化')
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
                    if len(fields)<6 or fields[0]!="orbital" or tuple(map(int,fields[1:4]))!=(spin+1,k+1,band+1) or float(fields[4])!=energies[spin,k,band]:
                        raise ValueError('LOCPROJ 逐态能量或编号发生变化')
                    for j in range(nproj):
                        fields=f.readline().split()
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
                            w=pairs[:,a,m]/nk
                            np.add.at(cross_bins[spin,a,m],left,w*(1-frac))
                            np.add.at(cross_bins[spin,a,m],left+1,w*frac)
                    continue
                for basis,vals in enumerate((g,loc)):
                    raw_weight[basis,spin]+=vals.sum(axis=0)/nk
                    raw_first[basis,spin]+=np.einsum('b,bam->am',energies[spin,k]-fermi,vals)/nk
                    for a in range(len(sites)):
                        for m in range(5):
                            w=vals[:,a,m]/nk
                            np.add.at(bins[basis,spin,a,m],left,w*(1-frac))
                            np.add.at(bins[basis,spin,a,m],left+1,w*frac)
        if line.strip() or any(l.strip() for l in f):raise ValueError('LOCPROJ 尾部存在未解析记录')
    if max_error>1e-8:raise ValueError('逐态 d 壳权重不守恒')
    spectra=gaussian_filter1d(cross_bins if compact else bins,width/step,axis=-1,mode='constant',truncate=5)/step
    if not compact:
        weight=spectra.sum(axis=-1)*step
        first=np.einsum('...e,e->...',spectra,grid)*step
        if not (np.allclose(weight,raw_weight,atol=1e-10,rtol=1e-9) and
                np.allclose(first,raw_first,atol=1e-9,rtol=1e-9)):
            raise ValueError('展宽谱的积分或一阶矩与 LOCPROJ 逐态求和不符')
        mask=raw_weight>1e-10
        delta=first[mask]/weight[mask]-raw_first[mask]/raw_weight[mask]
        audit.update(max_weight_error=float(np.max(abs(weight-raw_weight))),
                     max_centroid_error_ev=float(np.max(abs(delta))) if delta.size else None)
    return grid,spectra,{**audit,'energy_source':'LOCPROJ','nk':nk,'nbands':nb,'spin':ns,'state_trace_error':max_error,'sigma_ev':width,'step_ev':step}
