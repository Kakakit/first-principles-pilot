"""Convert a collinear LOCPROJ calculation into the extension's PDOS model."""
from pathlib import Path
import numpy as np
from pymatgen.core import Structure
from onsite_core import rotation,neighbors
from local_reference import inherit
from polyhedron_types import parse_types,label
from pdos_core import outcar_metadata,spectral_moment
from project_spectra import project,ORDER,dimensions

def geometry(options,structure):
    options,reference,sites=inherit(options,structure)
    specs=parse_types(options)
    if not specs:
        raise ValueError('请填写多面体类型（如 CrS6、FeS4）')
    frames={}
    geometries={}
    for atom,site in enumerate(structure,1):
        name=site.specie.symbol
        if name not in specs:continue
        spec=specs[name]
        if reference:
            g=sites[atom]['geometry']
            q=np.asarray(g['axes'])
        else:
            q,g=neighbors(structure,atom-1,[spec['ligand']],spec['coordination'])
        if max(n['distance_ang'] for n in g['neighbors'])>float(options.get('search_radius_angstrom',3)):
            raise ValueError('搜索半径内配体不足，请检查多面体类型或最大键长')
        if g['next_neighbor_distance_ang']-max(n['distance_ang'] for n in g['neighbors']) < 0.15:
            raise ValueError('局域配位第一和第二壳层难以分开，请核对中心和配体')
        frames[atom]=rotation(2,q)
        geometries[atom]=(g,label(name,spec))
    if not frames:raise ValueError('指定多面体未匹配所选结构')
    return frames,geometries,reference

def read_settings(outcar):
    settings=outcar_metadata(outcar)
    if not settings['program_finished']:raise ValueError('OUTCAR 缺少正常结束标记')
    if not settings['ediff_reached']:raise ValueError('OUTCAR 缺少 EDIFF 收敛标记')
    if settings['spin']!=2 or settings['noncollinear']:raise ValueError('局域 d-PDOS 需要共线 ISPIN=2；SOC 可查看 DOSCAR 全局谱')
    if settings['nsw']!=0:raise ValueError('局域 d-PDOS 需要静态计算 NSW=0')
    return settings

def analyze(locproj,eigen,mesh,dos,structure,outcar,options,source,check=False):
    settings=read_settings(outcar)
    crystal=Structure.from_file(str(structure))
    frames,geometries,ref=geometry(options,crystal)
    lines=Path(mesh).read_text().splitlines()
    if len(lines)<4 or lines[1].strip()!='0' or lines[2].strip().lower()[0:1] not in ('g','m'):
        raise ValueError('需同一次静态计算的三维均匀 Gamma 或 Monkhorst–Pack 网格')
    divisions=list(map(int,lines[3].split()[:3]))
    if len(divisions)!=3 or min(divisions)<1:raise ValueError('k 网格无效')
    with Path(dos).open() as f:
        for _ in range(6):row=next(f)
        fermi=float(row.split()[3])
    if str(locproj).endswith('.npz'):
        if eigen is None:raise ValueError('旧版谱矩阵需要 EIGENVAL 核对来源，也可直接选择 LOCPROJ')
        if check:return []
        from compact_locproj import rotate
        files=dict(EIGENVAL=eigen,POSCAR=structure,KPOINTS=mesh,DOSCAR=dos,OUTCAR=outcar)
        grid,pdos,audit=rotate(locproj,files,frames,fermi)
    else:
        _,nk,_,_=dimensions(locproj)
        if nk!=np.prod(divisions):raise ValueError(f'LOCPROJ 有 {nk} 个 k 点，KPOINTS 完整网格需要 {np.prod(divisions)} 个。请核对来源或查看 DOSCAR 全局谱')
        if check:return []
        grid,pdos,audit=project(locproj,eigen,frames,fermi)
    if audit['nk']!=np.prod(divisions):raise ValueError('投影矩阵与完整 k 网格不匹配')
    audit['dos_trace_error']=float(np.max(np.abs(pdos[0].sum(axis=2)-pdos[1].sum(axis=2))))
    if not np.isfinite(pdos).all() or audit['dos_trace_error']>1e-8:
        raise ValueError('局域旋转后 d 壳总谱未通过守恒检查')
    models=[]
    for basis,frame in [(1,'局域配位轴'),(0,'VASP 全局轴')]:
        atoms=[]
        for ia,atom in enumerate(frames):
            g,poly=geometries[atom]
            spins=[]
            for si,name in enumerate(('↑','↓')):
                curves=pdos[basis,si,ia]
                moments=[spectral_moment(grid,y,grid[0],grid[-1]) for y in curves]
                spins.append(dict(label=name,density=curves.tolist(),full_range_moments=moments))
            atoms.append(dict(atom=atom,element=crystal[atom-1].specie.symbol,geometry=g,polyhedron=poly,shells=[dict(l=2,labels=ORDER,spins=spins)]))
        models.append(dict(mode='pdos',source=source,pdos_frame=frame,energy_ev=grid.tolist(),fermi_ev=fermi,energy_reference='E − E_F',atoms=atoms,settings=settings,evidence={**audit,'method':'LOCPROJ Pr','frame':frame,'reference_source':ref.get('source') if ref else None},warnings=['同一 PAW 径向投影的复振幅，按完整 k 网格权重累积，高斯展宽 σ = 0.08 eV。与常规 DOSCAR 的径向投影、积分方法可不同。','局域 x′、y′、z′ 是配位几何的一种右手轴约定，轴列及周期配体见位点证据。']))
    return models
