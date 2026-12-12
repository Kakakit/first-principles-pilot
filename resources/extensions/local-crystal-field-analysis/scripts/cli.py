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
    from pdos_core import analyze_pdos, attach_local_reference
    from occupation_core import analyze_occupation
    from polyhedron_types import parse_types
    from local_reference import decode_reference,inherit,export_reference,BUNDLE
    try:
        parse_types(request['options'])
        imported=decode_reference(request['options'].get('local_reference'))
    except ValueError as exc:raise InputNotApplicable(str(exc)) from exc
    outputs=[]
    stages={s.get('stage') for s in request['sources']}
    if stages<={'dos','scf'}:mode='vasp'
    elif stages=={'wannier90'}:mode='hamiltonian'
    else:raise InputNotApplicable('一次分析请选择同一种模式的 DOS/SCF 或 Wannier90 来源')
    output=Path(request['output_dir']).resolve()
    for items in request['inputs'].values():
        for item in items:
            parent=Path(item['path']).resolve().parent
            if output==parent or parent in output.parents:raise InputNotApplicable('输出目录不得覆盖或位于原输入目录内')
    for source in request['sources']:
        if source.get('state')!='COMPLETED':raise InputNotApplicable('请选择已完成的来源')
        if mode=='vasp':
            dos=selected(request,'doscar',source,False);structure=selected(request,'structure',source);outcar=selected(request,'outcar',source)
            choice=request['options'].get('vasp_quantity','auto')
            if choice=='local_pdos':
                from locproj_model import analyze as local_pdos
                roles=[selected(request,role,source) for role in ('locproj','dos-eigenvalues','dos-mesh','doscar')]
                models=local_pdos(*roles,structure,outcar,request['options'],source,check=not parse)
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
                if chosen=='pdos' and imported:
                    attach_local_reference(data, structure, request['options'])
                data['source']=source;outputs.append(data)
            else:
                if chosen=='occupation':analyze_occupation(structure,outcar,request['options'])
                elif imported:
                    from pymatgen.core import Structure
                    current = Structure.from_file(str(structure))
                    try:inherit(request['options'],current)
                    except ValueError as exc:raise InputNotApplicable(str(exc)) from exc
                outputs.append({'mode':chosen})
            continue
        hr=selected(request,'hamiltonian',source);win=selected(request,'wannier-input',source);wout=selected(request,'wannier-output',source);centres=selected(request,'centres',source,False)
        names={role:next((i['name'] for i in request['inputs'].get(role,[]) if i['source_id']==source['id']),None) for role in ['hamiltonian','wannier-input','wannier-output','centres']}
        seed=names['hamiltonian'][:-7] if names['hamiltonian'].endswith('_hr.dat') else ''
        if not seed or names['wannier-input']!=seed+'.win' or names['wannier-output']!=seed+'.wout' or centres and names['centres']!=seed+'_centres.xyz':raise InputNotApplicable('hr/win/wout/centres 前缀必须属于同一模型')
        frozen=source.get('input_summary') or {}
        if frozen.get('seed') and frozen['seed']!=seed:raise InputNotApplicable('文件通道与冻结 Wannier seed 不符')
        if source.get('state')!='COMPLETED' or source.get('stage')!='wannier90':raise InputNotApplicable('请选择已完成的 Wannier90 来源')
        if not parse and imported:
            from onsite_core import win_model
            current = win_model(win)['structure']
            try:inherit(request['options'],current)
            except ValueError as exc:raise InputNotApplicable(str(exc)) from exc
        identity_files={role:selected(request,role,source,False) for role in ['wf-projections','wf-unitary','wf-disentanglement','wf-eigenvalues']}
        if any(identity_files.values()):
            if not identity_files['wf-projections'] or not identity_files['wf-unitary']:raise InputNotApplicable('WF身份分析需同来源.amn和_u.mat；有解缠结还需_u_dis.mat')
            if identity_files['wf-disentanglement'] and not identity_files['wf-eigenvalues']:raise InputNotApplicable('U_dis需要同来源.eig恢复解缠结外窗口能带行')
            for role,suffix in [('wf-projections','.amn'),('wf-unitary','_u.mat'),('wf-disentanglement','_u_dis.mat'),('wf-eigenvalues','.eig')]:
                if identity_files[role] and next(i['name'] for i in request['inputs'][role] if i['source_id']==source['id'])!=seed+suffix:raise InputNotApplicable('WF矩阵文件前缀与冻结来源不符')
        if parse:
            data=analyze_files(hr,win,wout,centres,request['options']);data.update(source=source,seed=seed)
            if any(identity_files.values()):
                if data['spinors']:
                    data['wf_identity_note']='SOC身份首版暂未核验，保留候选与原spinor分析'
                elif not identity_files['wf-projections'] or not identity_files['wf-unitary']:
                    raise InputNotApplicable('WF身份分析需同来源.amn和_u.mat；有解缠结还需_u_dis.mat')
                else:
                    for role,suffix in [('wf-projections','.amn'),('wf-unitary','_u.mat'),('wf-disentanglement','_u_dis.mat'),('wf-eigenvalues','.eig')]:
                        item=identity_files[role]
                        if item and next(i['name'] for i in request['inputs'][role] if i['source_id']==source['id'])!=seed+suffix:raise InputNotApplicable('WF矩阵文件前缀与冻结来源不符')
                    from wf_identity import analyze as identify
                    report=identify(identity_files['wf-projections'],identity_files['wf-unitary'],identity_files['wf-disentanglement'],win,data,seed,eig_path=identity_files['wf-eigenvalues']);data['wf_identity']=report
                    data['wf_identity_note']='最终WF成分已计算；当前展示原WF基底，不把几何旋转当作已完成基底对齐'
                    for r in data['reports']:
                        r['orbital_labels']=['WF'+str(wf)+' · '+report['orbitals'][wf-1]['label'] for wf in r['wf_indices']]
                        r['global_axes_candidate']=None;r['coordination_candidate']=None;r['transforms']={};r['basis_status']='FINAL_REFERENCE_CHARACTER_NO_REBASING'
                        r.setdefault('warnings',[]).append('子块按原投影序号选取，未按最终参考归属重新分组；跨原子或混合WF不能当作已确认的原子d壳。')
            else:data['wf_identity_note']='缺少.amn/U矩阵，继续原有候选分析；write_u_matrices=true并保留.amn后可新建身份后处理'
            outputs.append(data)
    if mode=='vasp':
        modes={m['mode'] for m in outputs}
        if len(modes)!=1:raise InputNotApplicable('所选VASP来源进入不同分析内容，请分别分析，或明确选择统一内容')
        mode=next(iter(modes))
    if not 1<=len(request['sources'])<=64:raise InputNotApplicable('需要 1–64 个来源')
    return {'schema':'fpilot.occupation-bundle.v1' if mode=='occupation' else 'fpilot.pdos-bundle.v1' if mode=='pdos' else 'fpilot.onsite-bundle.v2','mode':mode,'models':outputs,'comparison':'分来源展示；PDOS 重心与 Wannier 局域能级含义不同，不做自动跨方法相减或自旋平均'}

def check(request):
    data=collect(request,parse=False);return f"{len(request['sources'])} 个 {data['mode']} 来源的冻结文件可用；{'已核对导入参考的结构与局域轴；' if request['options'].get('local_reference') else ''}运行时解析数值，物理有效性需另行审核"

def analyze(request):
    from local_reference import export_reference,BUNDLE
    data=collect(request);out=Path(request['output_dir'])
    if data['mode']=='occupation':
        references=[]
        for model in data['models']:
            if model.get('structure') and any(a.get('geometry') for a in model['atoms']):
                model['local_reference']=export_reference(model);references.append(model['local_reference'])
        dump(out/'occupation.json',data)
        if references:dump(out/'local-orbital-reference.json',references[0] if len(references)==1 else {'schema':BUNDLE,'references':references})
        rows=[{'source':m['source'].get('name','来源'),'site':a['label'],'polyhedron':a['polyhedron'],'spin':sp['label'],'n_d':sp['global']['trace']} for m in data['models'] for a in m['atoms'] for sp in a['spins']]
        columns=[{'key':k,'label':label,'unit':u} for k,label,u in [('source','来源',''),('site','原子',''),('polyhedron','多面体',''),('spin','自旋',''),('n_d','d壳占据','电子')]]
        with (out/'occupation.csv').open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.DictWriter(f,fieldnames=[c['key'] for c in columns]);writer.writeheader();writer.writerows(rows)
        return {'summary':f"已读取 {len(rows)//3} 个位点的最终VASP占据矩阵；占据不是晶场能量",'scientific_validation':'INSUFFICIENT','warnings':list(dict.fromkeys(w for m in data['models'] for w in m['warnings'])),'tables':[{'title':'最终 d 壳占据','columns':columns,'rows':rows}],'artifacts':[artifact(out/'occupation.json','完整占据矩阵、局域配位架与来源证据'),artifact(out/'occupation.csv','逐位点占据汇总','text/csv')]+([artifact(out/'local-orbital-reference.json','导出至Wannier阶段的局域轨道参考')] if references else [])}
    if data['mode']=='pdos':
        dump(out/'pdos.json',data)
        return {'summary':f"已解析 {len(data['models'])} 个逐原子 PDOS 来源；可直接浏览并调整重心积分区间",'scientific_validation':'INSUFFICIENT','warnings':list(dict.fromkeys(w for m in data['models'] for w in m['warnings'])),'artifacts':[artifact(out/'pdos.json','冻结逐原子 PDOS、全范围重心及来源证据')]}
    reports=[m['wf_identity'] for m in data['models'] if m.get('wf_identity')]
    extra=[]
    if reports:
        from wf_identity import compare_channels
        from wf_report import SCHEMA
        identity={'schema':SCHEMA,'models':reports,'spin_alignment':compare_channels(reports),'meaning':'成分识别报告，不是新基底或PAW占据，不按概率重分配交换'}
        raw=json.dumps(identity,ensure_ascii=False,allow_nan=False)
        if len(raw.encode())>8*1024**2:raise ValueError('WF身份报告超过8 MiB，请分批选择来源')
        dump(out/'wf-identity.json',identity);data['wf_spin_alignment']=identity['spin_alignment'];extra=[artifact(out/'wf-identity.json','供TB2J使用的最终WF身份报告')]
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
    return {'summary':f"已分析 {len(data['models'])} 个模型、{len(rows)} 个 s/p/d 子壳；物理晶场解释尚未验证",'scientific_validation':'INSUFFICIENT','warnings':list(dict.fromkeys(w for m in data['models'] for w in m['warnings'])),'tables':[{'title':'原始 onsite 子壳与条件分组候选','columns':columns,'rows':rows}], 'artifacts':[artifact(out/'onsite.json','完整复矩阵、WF 映射、原文与过程'),artifact(out/'onsite.csv','子壳汇总 CSV','text/csv')]+extra}
if __name__=='__main__':raise SystemExit(main(check,analyze))
