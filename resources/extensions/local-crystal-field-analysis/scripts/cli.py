#!/usr/bin/env python3
"""Workstation/SSH adapter, source IDs are paired explicitly; no scheduler calls."""
import csv,hashlib,json,re
from pathlib import Path
from protocol_cli import main,dump,artifact
from runtime_v1 import InputNotApplicable,input_file

def selected(request,role,source,required=True):
    matches=[i for i in request['inputs'].get(role,[]) if i['source_id']==source['id']]
    if len(matches)!=1:
        if not matches and not required:return None
        raise InputNotApplicable('同来源需选择一个 '+role)
    return input_file(matches[0])

def collect(request,parse=True):
    from onsite_core import analyze_files
    from pdos_core import analyze_pdos
    from occupation_core import analyze_occupation
    from polyhedron_types import parse_types
    outputs=[]
    stages={s.get('stage') for s in request['sources']}
    opts=dict(request['options'])
    if 'local_reference' in opts:raise InputNotApplicable('请直接选择计算文件，不接收分析报告')
    choice=opts.get('analysis') or opts.get('vasp_quantity','auto')
    if stages=={'wannier90'} and choice in ('wannier','auto'):
        mode='hamiltonian'
    elif stages<={'dos','scf'} and choice in ('occupation','pdos','auto','local_pdos'):
        mode='vasp'
        if choice=='pdos' and opts.get('local_pdos'):choice='local_pdos'
    else:raise InputNotApplicable('一次分析请选择同一种模式的来源。Wannier 能级使用 Wannier90，轨道占据和 PDOS 使用静态 SCF 或 DOS')
    if choice!='pdos':
        try:parse_types(opts)
        except ValueError as exc:raise InputNotApplicable(str(exc)) from exc
    output=Path(request['output_dir']).resolve()
    for items in request['inputs'].values():
        for item in items:
            parent=Path(item['path']).resolve().parent
            if output==parent or parent in output.parents:raise InputNotApplicable('输出目录不得覆盖或位于原输入目录内')
    for source in request['sources']:
        if source.get('state')!='COMPLETED':raise InputNotApplicable('请选择已完成的来源')
        if mode=='vasp':
            dos=selected(request,'doscar',source,False);structure=selected(request,'structure',source);outcar=selected(request,'outcar',source)
            if choice=='local_pdos':
                from locproj_model import analyze as local_pdos
                roles=[selected(request,role,source,role!='dos-eigenvalues') for role in ('locproj','dos-eigenvalues','dos-mesh','doscar')]
                try:models=local_pdos(*roles,structure,outcar,request['options'],source,check=not parse)
                except ValueError as exc:raise InputNotApplicable(str(exc)) from exc
                outputs.extend(models if parse else [{'mode':'pdos'}])
                continue
            if choice not in ('auto','occupation','pdos'):raise InputNotApplicable('VASP分析内容选项无效')
            has_matrix=False
            if choice=='auto' and (source.get('stage')=='scf' or dos is None):
                with outcar.open(errors='replace') as stream:has_matrix=any('onsite density matrix' in line.lower() for line in stream)
            chosen='occupation' if choice=='occupation' or choice=='auto' and has_matrix else 'pdos'
            if chosen=='pdos' and dos is None:raise InputNotApplicable('当前来源缺少DOSCAR或最终占据矩阵，请选择对应来源/分析内容；不自动重跑')
            if parse:
                data=analyze_occupation(structure,outcar,request['options']) if chosen=='occupation' else analyze_pdos(dos,structure,outcar)
                data['source']=source;outputs.append(data)
            else:
                if chosen=='occupation':analyze_occupation(structure,outcar,request['options'])
                outputs.append({'mode':chosen})
            continue
        hr=selected(request,'hamiltonian',source);win=selected(request,'wannier-input',source);wout=selected(request,'wannier-output',source);centres=selected(request,'centres',source,False)
        names={role:next((i['name'] for i in request['inputs'].get(role,[]) if i['source_id']==source['id']),None) for role in ['hamiltonian','wannier-input','wannier-output','centres']}
        seed=names['hamiltonian'][:-7] if names['hamiltonian'].endswith('_hr.dat') else ''
        if not seed or names['wannier-input']!=seed+'.win' or names['wannier-output']!=seed+'.wout' or centres and names['centres']!=seed+'_centres.xyz':raise InputNotApplicable('hr/win/wout/centres 前缀必须属于同一模型')
        frozen=source.get('input_summary') or {}
        if frozen.get('seed') and frozen['seed']!=seed:raise InputNotApplicable('文件通道与冻结 Wannier seed 不符')
        if source.get('state')!='COMPLETED' or source.get('stage')!='wannier90':raise InputNotApplicable('请选择已完成的 Wannier90 来源')
        if parse:
            data=analyze_files(hr,win,wout,centres,opts);data.update(source=source,seed=seed)
            data['wf_identity_note']='仅显示 WF 编号与初始投影候选。未计算最终成分。'
            if opts.get('wf_character',False):
                add_character(request,source,data,seed,win)
            outputs.append(data)
    if mode=='vasp':
        modes={m['mode'] for m in outputs}
        if len(modes)!=1:raise InputNotApplicable('所选VASP来源进入不同分析内容，请分别分析，或明确选择统一内容')
        mode=next(iter(modes))
    if not 1<=len(request['sources'])<=64:raise InputNotApplicable('需要 1–64 个来源')
    return {'schema':'fpilot.occupation-bundle.v1' if mode=='occupation' else 'fpilot.pdos-bundle.v1' if mode=='pdos' else 'fpilot.onsite-bundle.v2','mode':mode,'models':outputs,'comparison':'分来源展示；PDOS 重心与 Wannier 局域能级含义不同，不做自动跨方法相减或自旋平均'}

def add_character(request,source,data,seed,win):
    from wf_identity import analyze as identify
    from numpy.linalg import LinAlgError
    if data['spinors']:
        data['wf_identity_note']='SOC 暂不识别最终 WF 成分，保留 spinor 能级。'
        return
    try:
        matrices=[]
        for role,suffix in [('wf-projections','.amn'),('wf-unitary','_u.mat'),('wf-disentanglement','_u_dis.mat'),('wf-eigenvalues','.eig')]:
            path=selected(request,role,source,False)
            if path and next(i['name'] for i in request['inputs'][role] if i['source_id']==source['id'])!=seed+suffix:
                raise ValueError('矩阵文件与当前模型前缀不一致')
            matrices.append(path)
        amn,u,udis,eig=matrices
        if not amn or not u:raise ValueError('需要同一模型的 .amn 和 _u.mat')
        report=identify(amn,u,udis,win,data,seed,eig_path=eig)
    except (ValueError,OSError,StopIteration,IndexError,ArithmeticError,LinAlgError) as exc:
        data['wf_identity_note']='已保留能级，未标注最终 WF 成分。'+str(exc)
        return
    data['wf_identity']=report
    data['wf_identity_note']='按同一模型的参考投影识别成分，保留原 WF 基底。'
    for r in data['reports']:
        r['initial_projection_labels']=list(r['orbital_labels'])
        r['orbital_labels']=['WF'+str(wf)+' · '+report['orbitals'][wf-1]['label'] for wf in r['wf_indices']]
        r['global_axes_candidate']=None;r['coordination_candidate']=None;r['transforms']={};r['basis_status']='FINAL_REFERENCE_CHARACTER_NO_REBASING'
        r.setdefault('warnings',[]).append('按初始投影编号取子块，混合 WF 不等同于纯原子轨道。')


def check(request):
    data=collect(request,parse=False)
    return f"{len(request['sources'])} 个 {data['mode']} 来源已核对，运行时解析完整数值。"


def analyze(request):
    data=collect(request);out=Path(request['output_dir'])
    if data['mode']=='occupation':
        dump(out/'occupation.json',data)
        rows=[{'source':m['source'].get('name','来源'),'site':a['label'],'polyhedron':a['polyhedron'],'spin':sp['label'],'n_d':sp['global']['trace']} for m in data['models'] for a in m['atoms'] for sp in a['spins']]
        columns=[{'key':k,'label':label,'unit':u} for k,label,u in [('source','来源',''),('site','原子',''),('polyhedron','多面体',''),('spin','自旋',''),('n_d','d壳占据','电子')]]
        with (out/'occupation.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.DictWriter(f,fieldnames=[c['key'] for c in columns]);writer.writeheader();writer.writerows(rows)
        return {'summary':f"已读取 {sum(len(m['atoms']) for m in data['models'])} 个位点的最终VASP占据矩阵；占据不是晶场能量",'scientific_validation':'INSUFFICIENT','warnings':list(dict.fromkeys(w for m in data['models'] for w in m['warnings'])),'tables':[{'title':'最终 d 壳占据','columns':columns,'rows':rows}],'artifacts':[artifact(out/'occupation.json','完整占据矩阵、局域配位架与来源证据'),artifact(out/'occupation.csv','逐位点占据汇总','text/csv')]}
    if data['mode']=='pdos':
        dump(out/'pdos.json',data)
        return {'summary':f"已解析 {len(data['models'])} 个逐原子 PDOS 来源；可直接浏览并调整重心积分区间",'scientific_validation':'INSUFFICIENT','warnings':list(dict.fromkeys(w for m in data['models'] for w in m['warnings'])),'artifacts':[artifact(out/'pdos.json','冻结逐原子 PDOS、全范围重心及来源证据')]}
    reports=[m['wf_identity'] for m in data['models'] if m.get('wf_identity')]
    if reports and len(reports)==len(data['models']):
        from wf_identity import compare_channels
        data['wf_spin_alignment']=compare_channels(reports)
    dump(out/'onsite.json',data)
    rows=[]
    for model in data['models']:
        for r in model['reports']:
            candidate=r['coordination_candidate'];part=candidate['metrics'].get('cubic_partition') if candidate else None
            delta=part['eg_minus_t2g_ev']*(-1 if candidate['coordination']==4 else 1) if part else None
            rows.append({'model':model['source'].get('name',model['seed']),'site':r['label'],'wf':','.join(map(str,r['wf_indices'])),'span':r['raw']['span_ev'],'centroid':r['raw']['centroid_ev'],'delta_candidate':delta,'basis':r['basis_status']})
    columns=[{'key':k,'label':label,'unit':u} for k,label,u in [('model','模型',''),('site','原子/子壳',''),('wf','WF 编号（1 起）',''),('centroid','投影子壳重心','eV'),('span','投影子壳本征值范围','eV'),('delta_candidate','条件性的局域 d 分组差','eV'),('basis','轨道身份','')]]
    with (out/'onsite.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=[c['key'] for c in columns]);writer.writeheader();writer.writerows(rows)
    return {'summary':f"已分析 {len(data['models'])} 个模型、{len(rows)} 个 s/p/d 子壳；物理晶场解释尚未验证",'scientific_validation':'INSUFFICIENT','warnings':list(dict.fromkeys(w for m in data['models'] for w in [*m['warnings'],m['wf_identity_note']])),'tables':[{'title':'原始 onsite 子壳与条件分组候选','columns':columns,'rows':rows}], 'artifacts':[artifact(out/'onsite.json','完整复矩阵、WF 映射、原文与过程'),artifact(out/'onsite.csv','子壳汇总 CSV','text/csv')]}
if __name__=='__main__':raise SystemExit(main(check,analyze))
