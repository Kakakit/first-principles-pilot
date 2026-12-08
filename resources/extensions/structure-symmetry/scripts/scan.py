"""Bounded tolerance sampling; stability is observed evidence, never a phase proof."""
import hashlib,math
from importlib.metadata import version
import numpy as np
import spglib
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
from symmetry import parse_structure,SCHEMA
from group_info import hall_reference,operation,crystal_system

LIMIT=120
DEFAULTS={'symprec_min_angstrom':1e-5,'symprec_max_angstrom':.1,'sample_count':41,'angle_tolerance_degree':5}

def settings(options):
    result={**DEFAULTS,**options}
    for key in ['symprec_min_angstrom','symprec_max_angstrom','angle_tolerance_degree']:
        value=result[key]
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):raise ValueError('容差须为有限数值')
    if not 1e-8<=result['symprec_min_angstrom']<result['symprec_max_angstrom']<=1:raise ValueError('距离容差须满足 1e-8 ≤ 下界 < 上界 ≤ 1 Å')
    if not 0<result['angle_tolerance_degree']<=30:raise ValueError('角度容差须在 0–30°')
    if isinstance(result['sample_count'],bool) or not isinstance(result['sample_count'],int) or not 3<=result['sample_count']<=101:raise ValueError('采样数须为 3–101 的整数')
    return result

def orbit_signature(row):
    groups=row.get('equivalent_groups',[])
    return tuple(sorted(tuple(sorted(g['site_indices_1based'])) for g in groups))

def change_flags(a,b):
    if a.get('status','OK')!='OK' or b.get('status','OK')!='OK':return []
    flags=[]
    if a['space_group_number']!=b['space_group_number']:flags.append('space_group_type')
    if (a.get('hall_number'),a.get('choice'))!=(b.get('hall_number'),b.get('choice')):flags.append('setting')
    if orbit_signature(a)!=orbit_signature(b):flags.append('equivalent_atoms')
    return flags

def summarize(rows):
    segments=[];transitions=[];previous=None;gap=False
    for row in rows:
        if row.get('status','OK')!='OK':gap=True;continue
        tol=row['symprec_angstrom'];flags=change_flags(previous,row) if previous else []
        if previous is not None and flags:
            ratio=tol/previous['symprec_angstrom']
            transitions.append({'lower_angstrom':previous['symprec_angstrom'],'upper_angstrom':tol,'lower_number':previous['space_group_number'],'upper_number':row['space_group_number'],'flags':flags,'contains_failed_samples':gap,'resolution_met':not gap and ratio<=1.01,'ratio':ratio})
        if previous is not None and not gap and not flags:
            segments[-1]['upper_angstrom']=tol;segments[-1]['sample_count']+=1
        else:segments.append({'lower_angstrom':tol,'upper_angstrom':tol,'sample_count':1,'space_group_number':row['space_group_number'],'space_group_symbol':row['space_group_symbol'],'hall_number':row.get('hall_number'),'choice':row.get('choice')})
        previous=row;gap=False
    return segments,transitions

def sample_scan(evaluate,minimum,maximum,count,limit=LIMIT):
    """Refine all observed adjacent number changes, including a third label."""
    points={};calls=0
    def take(tol,coarse):
        nonlocal calls
        calls+=1
        try:row=evaluate(float(tol));row={**row,'status':'OK'}
        except Exception as exc:row={'status':'FAILED','error':str(exc) or type(exc).__name__}
        points[float(tol)]={**row,'symprec_angstrom':float(tol),'coarse_sample':coarse}
    for tol in np.geomspace(minimum,maximum,count):take(float(tol),True)
    while calls<limit:
        ordered=sorted(points);candidates=[]
        for a,b in zip(ordered,ordered[1:]):
            if 'space_group_type' in change_flags(points[a],points[b]) and b/a>1.01:candidates.append((math.log(b/a),a,b))
        if not candidates:break
        _,a,b=max(candidates);mid=math.sqrt(a*b)
        if mid in points:break
        take(mid,False)
    rows=[points[t] for t in sorted(points)];segments,transitions=summarize(rows)
    return {'results':rows,'stable_segments':segments,'transitions':transitions,'scan':{'calls':calls,'call_limit':limit,'budget_exhausted':calls>=limit,'coarse_sample_count':count,'boundary_ratio_target':1.01,'failed_sample_count':sum(r['status']=='FAILED' for r in rows),'unresolved_number_changes':sum('space_group_type' in t['flags'] and not t['resolution_met'] for t in transitions),'qualification':'稳定区间仅为所列采样证据；相同端点之间仍可能有未采到的窄区间，不是严格连续性证明。'}}

def dataset_row(dataset,structure,symprec,angle):
    equivalent=[int(v) for v in dataset.equivalent_atoms];groups={}
    for index,representative in enumerate(equivalent):groups.setdefault(representative,[]).append(index+1)
    rotations=np.asarray(dataset.rotations,dtype=int);translations=np.asarray(dataset.translations,dtype=float)
    return {'symprec_angstrom':symprec,'angle_tolerance_degree':angle,'space_group_symbol':str(dataset.international),'space_group_number':int(dataset.number),'hall_number':int(dataset.hall_number),'hall_symbol':str(dataset.hall),'choice':str(dataset.choice),'pointgroup':str(dataset.pointgroup),'crystal_system':crystal_system(int(dataset.number)),
            'centrosymmetric':bool(np.any(np.all(rotations==-np.eye(3,dtype=int),axis=(1,2)))),
            'wyckoff_letters_by_site':[str(v) for v in dataset.wyckoffs],'site_symmetry_symbols_by_site':[str(v) for v in dataset.site_symmetry_symbols],'equivalent_representative_1based':[v+1 for v in equivalent],
            'equivalent_groups':[{'representative_1based':key+1,'site_indices_1based':members,'element':structure[key].specie.symbol,'wyckoff_letter':str(dataset.wyckoffs[key]),'site_symmetry':str(dataset.site_symmetry_symbols[key])} for key,members in sorted(groups.items())],
            'input_operations':[operation(r,t,i+1) for i,(r,t) in enumerate(zip(rotations,translations))],
            'input_operation_basis':'当前输入晶胞的分数坐标；x′ = R x + t。有限列表为模晶胞平移的操作代表。',
            'transformation_matrix':np.asarray(dataset.transformation_matrix).tolist(),'origin_shift':np.asarray(dataset.origin_shift).tolist()}

def analyze_scan(source,source_name,options):
    config=settings(options);raw,structure=parse_structure(source);angle=config['angle_tolerance_degree']
    def evaluate(tol):
        dataset=SpacegroupAnalyzer(structure,symprec=tol,angle_tolerance=angle).get_symmetry_dataset()
        if dataset is None:raise ValueError('spglib 未识别空间群')
        return dataset_row(dataset,structure,tol,angle)
    result=sample_scan(evaluate,config['symprec_min_angstrom'],config['symprec_max_angstrom'],config['sample_count'])
    references={}
    for row in result['results']:
        if row['status']!='OK':continue
        key=str(row['hall_number'])
        if key not in references:
            try:references[key]=hall_reference(row['hall_number'])
            except Exception as exc:references[key]={'hall_number':row['hall_number'],'generators':{'status':'FAILED','reason':str(exc),'operation_ids':[]}}
    return {'schema':SCHEMA,'extension_version':'2.1.0','input':{'name':source_name,'sha256':hashlib.sha256(raw).hexdigest(),'atom_count':len(structure),'formula':structure.composition.reduced_formula,'lattice_angstrom':structure.lattice.matrix.tolist()},
            'libraries':{'pymatgen':version('pymatgen'),'spglib':spglib.__version__},'parameters':{**config,'symprec_angstrom':[r['symprec_angstrom'] for r in result['results']]},**result,'hall_references':references,'scientific_review':'NOT_PERFORMED','scope':'普通几何空间群；容差敏感性不等于结构相变或物理有效性。不分析磁空间群，不修正或替换输入结构。'}
