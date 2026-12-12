"""Convert a collinear LOCPROJ calculation into the extension's PDOS model."""
from pathlib import Path
import re
import numpy as np
from pymatgen.core import Structure
from onsite_core import rotation,neighbors
from local_reference import inherit
from polyhedron_types import parse_types,label
from pdos_core import outcar_metadata
from project_spectra import project,ORDER

def geometry(options,structure):
    options,reference,sites=inherit(options,structure)
    specs=parse_types(options)
    if not specs:
        raise ValueError('请填写多面体类型（如 CrS6、FeS4）或关联同结构的局域占据参考')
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
    sym=None
    with Path(outcar).open(errors='replace') as f:
        for line in f:
            match=re.match(r'^\s*ISYM\s*=\s*(-?\d+)',line)
            if match:sym=int(match[1])
    if not settings['program_finished'] or not settings['ediff_reached'] or settings['spin']!=2 or settings['noncollinear'] or settings['nsw']!=0 or sym!=-1:
        raise ValueError('此模式需要静态共线 ISPIN=2、ISYM=-1、程序正常结束且达到 EDIFF 的 DOS 计算')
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
        if check:return []
        from compact_locproj import rotate
        files=dict(EIGENVAL=eigen,POSCAR=structure,KPOINTS=mesh,DOSCAR=dos,OUTCAR=outcar)
        grid,pdos,audit=rotate(locproj,files,frames,fermi)
    else:
        with Path(locproj).open() as f:header=f.readline().split()
        if int(header[1])!=np.prod(divisions):raise ValueError('LOCPROJ k 点数与完整均匀网格不一致')
        if check:return []
        grid,pdos,audit=project(locproj,eigen,frames,fermi)
    if audit['nk']!=np.prod(divisions):raise ValueError('投影矩阵与完整 k 网格不匹配')
    models=[]
    for basis,frame in [(1,'局域配位轴'),(0,'VASP 全局轴')]:
        atoms=[]
        for ia,atom in enumerate(frames):
            g,poly=geometries[atom]
            spins=[dict(label=name,density=pdos[basis,si,ia].tolist()) for si,name in enumerate(('↑','↓'))]
            atoms.append(dict(atom=atom,element=crystal[atom-1].specie.symbol,geometry=g,polyhedron=poly,shells=[dict(l=2,labels=ORDER,spins=spins)]))
        models.append(dict(mode='pdos',source=source,pdos_frame=frame,energy_ev=grid.tolist(),fermi_ev=fermi,energy_reference='E − E_F',atoms=atoms,settings=settings,evidence={**audit,'method':'LOCPROJ Pr','frame':frame,'reference_source':ref.get('source') if ref else None},warnings=['同一 PAW 径向投影的复振幅，按完整 k 网格权重累积，高斯展宽 σ = 0.08 eV。与常规 DOSCAR 的径向投影、积分方法可不同。','局域 x′、y′、z′ 是配位几何的一种右手轴约定，轴列及周期配体见位点证据。']))
    return models
