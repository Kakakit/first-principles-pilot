"""Hall-setting reference representatives and exactly verified generating sets.

This finite calculation is modulo integer translations of the Hall reference cell.
Three independent cell translations must be included to generate the space group.
"""
from collections import deque
from fractions import Fraction
from functools import lru_cache
from math import lcm
import numpy as np
import spglib


def xyz_expression(rotation,translation):
    parts=[]
    for row,t in zip(rotation,translation):
        text=''
        for coefficient,axis in zip(row,'xyz'):
            n=int(coefficient)
            if n:text+=('+' if n>0 and text else '-' if n<0 else '')+(str(abs(n)) if abs(n)!=1 else '')+axis
        f=Fraction(float(t)).limit_denominator(96)
        value=str(f) if abs(float(f)-float(t))<1e-10 else format(float(t),'.10g')
        if abs(float(t))>1e-12:text+=('+' if float(t)>0 and text else '')+value
        parts.append(text or '0')
    return ', '.join(parts)


def operation(rotation,translation,index):
    r=np.asarray(rotation,dtype=int);t=np.asarray(translation,dtype=float)
    determinant=int(round(np.linalg.det(r)));power=np.eye(3,dtype=int);order=None
    for k in range(1,13):
        power=power@r
        if np.array_equal(power,np.eye(3,dtype=int)):order=k;break
    kind='正旋转型' if determinant==1 else '反旋转/镜映型'
    if np.array_equal(r,np.eye(3,dtype=int)):kind='恒等' if np.allclose(t%1,0,atol=1e-10) else '平移代表'
    elif np.array_equal(r,-np.eye(3,dtype=int)):kind='反演型'
    return {'id':index,'rotation':r.tolist(),'translation':t.tolist(),'xyz':xyz_expression(r,t),'determinant':determinant,'point_operation_order':order,'kind':kind}


def verified_generators(rotations,translations):
    """Deterministic greedy generation, redundancy removal and exact closure.

Translations are reconstructed as rationals only after a strict numerical check.
No shortest/minimal/canonical generator-set claim is made.
"""
    r=np.asarray(rotations,dtype=int);t=np.asarray(translations,dtype=float)
    fractions=[[Fraction(float(v)).limit_denominator(96) for v in row] for row in t]
    if any(abs(float(f)-float(v))>1e-10 for row,raw in zip(fractions,t) for f,v in zip(row,raw)):raise ValueError('参考平移不能可靠地还原为有理数')
    denominator=1
    for row in fractions:
        for f in row:denominator=lcm(denominator,f.denominator)
    ti=np.asarray([[int(f*denominator)%denominator for f in row] for row in fractions],dtype=np.int64)
    keys=[tuple(map(int,row))+tuple(map(int,shift)) for row,shift in zip(r.reshape(-1,9),ti)]
    lookup={key:i for i,key in enumerate(keys)}
    if len(lookup)!=len(keys):raise ValueError('数据库操作代表重复')
    identity=lookup.get((1,0,0,0,1,0,0,0,1,0,0,0))
    if identity is None:raise ValueError('参考操作缺少恒等元')
    tables={}
    def table(g):
        if g not in tables:
            rr=r@r[g];tt=(ti+np.einsum('nij,j->ni',r,ti[g]))%denominator
            product_keys=[tuple(map(int,row))+tuple(map(int,shift)) for row,shift in zip(rr.reshape(-1,9),tt)]
            if any(key not in lookup for key in product_keys):raise ValueError('参考操作集合在整数平移取模后不闭合')
            tables[g]=[lookup[key] for key in product_keys]
        return tables[g]
    def closure(generators):
        edges=[table(g) for g in generators];found={identity};queue=deque([identity])
        while queue:
            current=queue.popleft()
            for edge in edges:
                value=edge[current]
                if value not in found:found.add(value);queue.append(value)
        return found
    generators=[];found={identity}
    for index in sorted(range(len(keys)),key=lambda i:keys[i]):
        if index not in found:generators.append(index);found=closure(generators)
    for index in list(reversed(generators)):
        candidate=[g for g in generators if g!=index]
        if len(closure(candidate))==len(keys):generators=candidate
    final=closure(generators)
    if final!=set(range(len(keys))):raise ValueError('生成元闭包未覆盖全部参考代表')
    return {'status':'VERIFIED','operation_ids':[g+1 for g in generators],'closure_count':len(final),'reference_count':len(keys),'translation_denominator':denominator,
            'cell_translation_generators':[[1,0,0],[0,1,0],[0,0,1]],
            'definition':'闭包按 Hall 参考晶胞的整数平移取模；另加三个晶胞平移生成元得到空间群。',
            'qualification':'经核验的一组生成元；非唯一，不保证最小，不等同国际表指定的标准列表。'}


@lru_cache(maxsize=530)
def hall_reference(hall_number):
    info=spglib.get_spacegroup_type(hall_number);dataset=spglib.get_symmetry_from_database(hall_number)
    if info is None or dataset is None:raise ValueError('Hall 数据库记录不存在')
    operations=[operation(r,t,i+1) for i,(r,t) in enumerate(zip(dataset['rotations'],dataset['translations']))]
    try:generators=verified_generators(dataset['rotations'],dataset['translations'])
    except (ValueError,OverflowError) as exc:generators={'status':'FAILED','reason':str(exc),'operation_ids':[]}
    return {'hall_number':hall_number,'space_group_number':int(info.number),'international_short':str(info.international_short),'international_full':str(info.international_full),'hall_symbol':str(info.hall_symbol),'choice':str(info.choice),'pointgroup':str(info.pointgroup_international),'schoenflies':str(info.schoenflies),
            'basis':'该 Hall 设定的数据库参考晶胞与原点；不是输入晶胞坐标',
            'operation_representative_count':len(operations),'operations':operations,'generators':generators,
            'bilbao_url':'https://www.cryst.ehu.es/cryst/get_gen.html'}


def crystal_system(number):
    for upper,name in [(2,'三斜'),(15,'单斜'),(74,'正交'),(142,'四方'),(167,'三方'),(194,'六方'),(230,'立方')]:
        if number<=upper:return name
    raise ValueError('空间群编号超出 1–230')
