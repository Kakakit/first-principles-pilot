import type {StructureOrigin} from './structureOrigin';
import {validateStructureOrigin} from './structureOrigin';
import {calculationKind,independentScan,calculationKinds} from './scanNodes';
import {validateLayer} from './parameters';
import type {ParameterLayer,ParameterProject} from './parameters';
import {validateStructure} from './structure';
import type {StructureDocument} from './structure';
import type { Edge, Node } from '@xyflow/react';
import {STAGE_SEQUENCES,staticDefaults,clearExecutionBindings} from './stagePolicy';

export const STORAGE_KEY = 'dft-workbench.workspace';
export const kinds = ['structure', 'relax', 'scf', 'bands', 'dos', 'vasp-wannier', 'wannier90', 'scan', 'program', 'analysis'] as const;
export type Kind = typeof kinds[number];
export const catalog: Record<Kind, {label: string; en: string; description: string; color: string}> = {
  structure: { label: '输入结构', en: 'STRUCTURE', description: '定义计算的初始晶体结构', color: '#63758a' },
  relax: { label: '结构优化', en: 'RELAXATION', description: '寻找稳定的原子位置和晶胞', color: '#16816e' },
  scf: { label: '静态自洽', en: 'SELF-CONSISTENT', description: '获得收敛的电子密度', color: '#347ac1' },
  bands: { label: '能带结构', en: 'BAND STRUCTURE', description: '沿高对称路径计算电子能带', color: '#8260b7' },
  dos: { label: '态密度', en: 'DENSITY OF STATES', description: '分析电子态随能量的分布', color: '#bf8142' },
  'vasp-wannier': { label: 'VASP→Wannier 接口', en: 'VASP WANNIER', description: '读取 SCF 电荷并生成 Wannier 接口矩阵', color: '#a05d8d' },
  wannier90: { label: 'Wannier90 局域化', en: 'WANNIER90', description: '读取接口矩阵并运行 Wannier90', color: '#81518e' },
  analysis: {label:'后处理分析',en:'ANALYSIS',description:'引用计算运行和扩展产物，执行分析或查看已有结果',color:'#456b96'},
  program: {label:'自定义程序',en:'CUSTOM PROGRAM',description:'编辑文本输入，在服务器直接运行命令',color:'#39758a'},
  scan: { label: '参数迭代', en: 'PARAMETER SCAN', description: '迭代 VASP 参数或逐个测试 Wannier90 窗口边界', color: '#7058a1' },
};
export type ReportPin={nodeId:string;analysisId:string;path:string};
export type AnalysisBinding = {reports?:Record<string,ReportPin>;runIds?:string[];attemptId?:string;resultId?:string;report?:{nodeId:string;analysisId:string;path:string}};
export type StepData = { analysisPreset?:import('./analysisPreset').AnalysisPreset; analysisBinding?:AnalysisBinding; comparisonBaseline?:{nodeId:string;attemptId:string}; kind: Kind; label: string; note: string; params: Record<string, string>; executionMode:'vasp'|'wannier90'|'scan'|'program'|'analysis'; stageSequence:number; stageSlug:string; extensionId?:string; structure?:StructureDocument; parameters?:ParameterLayer; [key: string]: unknown };
export type Step = Node<StepData, 'step'>;
export const COMPACT_PATH_POLICY='project-directory-v3' as const;
export type Project = { remoteWorkspaceRoot?:string; remotePathPolicy?:'project-directory-v2'|typeof COMPACT_PATH_POLICY; remoteDirectories?:Record<string,string>; stagePolicy?:'kind-fixed-v1'; parameters?:ParameterProject; sharedPotcar?:{id:string;provenance_id?:string}; recipeRuntime?:unknown; id: string; name: string; remoteSlug?:string; nodes: Step[]; edges: Edge[]; updatedAt: string };
export type Workspace = { activeId: string; projects: Project[] };
export type Issue = { level: 'error' | 'info'; message: string; nodeId?: string };
export const uid = () => crypto.randomUUID();
export function slugify(value:string):string {
  return value.toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'').slice(0,64);
}
export function makeStep(kind: Kind, position = { x: 80, y: 80 }, stageSequence=STAGE_SEQUENCES[kind],stages?:import('./stagePolicy').StageSettings): Step {
  const stage=kind==='scan'?'scf':kind;
  const defaults=stages?.[stage]?.defaults;
  const parameters=defaults?{values:staticDefaults(stage,defaults),stageDefaults:{...defaults}}:{values:staticDefaults(stage)};
  return { id: uid(), type: 'step', position, data: { kind, label: catalog[kind].label, note: '', executionMode:kind==='analysis'?'analysis':kind==='program'?'program':kind==='scan'?'scan':kind==='wannier90'?'wannier90':'vasp', stageSequence, stageSlug:kind, ...(kind==='scan'?{scanSpec:{calculationKind:'scf'}}:{}), ...(defaults||Object.keys(parameters.values).length?{parameters}:{}), params: kind==='program'||kind==='analysis'?{}:kind === 'structure' ? { material: '未指定' } : { functional: 'PBE', encut: '', kmesh: '', spin: '未设置' } } };
}
export function newProject(name: string, demo = false): Project {
  const nodes = demo ? [makeStep('structure', {x: 40, y: 190},1), makeStep('relax', {x: 310, y: 190},2), makeStep('scf', {x: 580, y: 190},3), makeStep('bands', {x: 850, y: 85},4), makeStep('dos', {x: 850, y: 295},5)] : [makeStep('structure',undefined,1)];
  if (demo) { nodes[0].data.params.material = 'Si · 硅（演示）'; nodes.forEach(n => {n.data.note = n.data.kind === 'structure' ? '可导入真实结构' : '仅展示流程组织，尚未生成计算输入';}); }
  const edges = demo ? [[0,1],[1,2],[2,3],[2,4]].map(([a,b]) => ({id:uid(),source:nodes[a].id,target:nodes[b].id})) : [];
  const id=uid();return { id, name, remotePathPolicy:COMPACT_PATH_POLICY, remoteWorkspaceRoot:'$HOME/fpilot', stagePolicy:'kind-fixed-v1', remoteSlug:slugify(name)||`project-${id.slice(0,8)}`, nodes, edges, updatedAt: new Date().toISOString() };
}
export function demoWorkspace(): Workspace { const p = newProject('Si · 电子结构', true); return { activeId:p.id, projects:[p] }; }
export function initialWorkspace(): Workspace { const p = newProject('新项目'); return { activeId:p.id, projects:[p] }; }
export function cleanWorkspace(w: Workspace): Workspace {
  return { ...w, projects: w.projects.map(p => ({...p, name:p.name.trim() || '未命名项目', remoteSlug:p.remoteSlug||undefined, nodes:p.nodes.map(n => ({id:n.id,type:'step',position:n.position,data:{...n.data,label:n.data.label.trim() || catalog[n.data.kind].label}})), edges:p.edges.map(e => ({id:e.id,source:e.source,target:e.target}))})) };
}

// One editor document layout; no historical workspace conversion.
export function parseWorkspace(raw: string): Workspace {
  const w = JSON.parse(raw);
  const text = (v: unknown, max = 2000): v is string => typeof v === 'string' && v.length <= max;
  const nonempty = (v: unknown) => text(v, 200) && Boolean((v as string).trim());
  if (!w || Object.prototype.hasOwnProperty.call(w, 'version') || !Array.isArray(w.projects) || w.projects.length === 0 || w.projects.length > 100) throw new Error('不是支持的工作台备份。');
  const projectIds = new Set();
  for (const p of w.projects) {
    if (!p || !nonempty(p.id) || projectIds.has(p.id) || !nonempty(p.name) || !text(p.updatedAt, 100) || !Array.isArray(p.nodes) || !Array.isArray(p.edges) || p.nodes.length > 500 || p.edges.length > 2000) throw new Error('项目内容或大小无效。');
    if(p.remotePathPolicy!==undefined&&p.remotePathPolicy!=='project-directory-v2'&&p.remotePathPolicy!==COMPACT_PATH_POLICY)throw new Error('项目目录规则无效。');
    if(p.remoteWorkspaceRoot!==undefined&&(typeof p.remoteWorkspaceRoot!=='string'||!(/^(\/|\$HOME(?:\/|$))/.test(p.remoteWorkspaceRoot))||/[\0\r\n]/.test(p.remoteWorkspaceRoot)))throw new Error('通用工作区需为绝对路径或 $HOME 路径。');
    if(p.remoteDirectories!==undefined&&(!p.remoteDirectories||typeof p.remoteDirectories!=='object'||Array.isArray(p.remoteDirectories)||Object.values(p.remoteDirectories).some(v=>typeof v!=='string'||!v.startsWith('/')||/[\0\r\n]/.test(v))))throw new Error('项目目录需为绝对路径。');
    if(p.stagePolicy!==undefined&&p.stagePolicy!=='kind-fixed-v1')throw new Error('项目阶段编号规则无效。');
    if(!text(p.remoteSlug,64)||!/^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/.test(p.remoteSlug))throw new Error('远程项目标识无效。');
    if(p.sharedPotcar!==undefined&&(!p.sharedPotcar||!/^[a-f0-9]{64}$/.test(p.sharedPotcar.id)||p.sharedPotcar.provenance_id!==undefined&&!/^[a-f0-9]{64}$/.test(p.sharedPotcar.provenance_id)))throw new Error('项目共享 POTCAR 无效。');
    if(p.parameters!==undefined){if(p.parameters.version!==1)throw new Error('不支持的参数版本。');validateLayer(p.parameters.shared);if(p.parameters.templates!==undefined){if(!Array.isArray(p.parameters.templates)||p.parameters.templates.length>20)throw new Error('参数模板过多。');for(const t of p.parameters.templates){if(!nonempty(t.name))throw new Error('模板名称无效。');validateLayer(t.layer);}}}
    projectIds.add(p.id);
    const nodeIds = new Set();
    for (const n of p.nodes) {
      if (!n || !nonempty(n.id) || nodeIds.has(n.id) || n.type !== 'step' || !n.position || !Number.isFinite(n.position.x) || !Number.isFinite(n.position.y) || Math.abs(n.position.x)>1e6 || Math.abs(n.position.y)>1e6 || !n.data || !kinds.includes(n.data.kind) || !nonempty(n.data.label) || !text(n.data.note) || !n.data.params || typeof n.data.params !== 'object' || Array.isArray(n.data.params) || Object.keys(n.data.params).length > 30 || !Object.values(n.data.params).every(v=>text(v,200))) throw new Error('流程节点格式无效。');
      if(!Number.isInteger(n.data.stageSequence)||n.data.stageSequence<1||n.data.stageSequence>999||!text(n.data.stageSlug,48)||!/^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$/.test(n.data.stageSlug)||((n.data.kind==='program')!==(n.data.executionMode==='program'))||((n.data.kind==='analysis')!==(n.data.executionMode==='analysis'))||!['vasp','wannier90','scan','program','analysis'].includes(n.data.executionMode)||((n.data.kind==='scan')!==(n.data.executionMode==='scan'))||((n.data.kind==='wannier90')!==(n.data.executionMode==='wannier90')))throw new Error('节点执行类型或远程阶段标识无效。');
      if(p.stagePolicy==='kind-fixed-v1'&&n.data.stageSequence!==STAGE_SEQUENCES[n.data.kind as Kind])throw new Error('新项目阶段编号须与节点类型一致。');
      const binding=n.data.analysisBinding;
      if(binding!==undefined&&(n.data.kind!=='analysis'||!binding||typeof binding!=='object'||Array.isArray(binding)||
        (binding.runIds!==undefined&&(!Array.isArray(binding.runIds)||!binding.runIds.every(nonempty)))||
        ['attemptId','resultId'].some(k=>binding[k]!==undefined&&!nonempty(binding[k]))||
        (binding.reports!==undefined&&(!binding.reports||typeof binding.reports!=='object'||Array.isArray(binding.reports)||Object.keys(binding.reports).length>16||Object.values(binding.reports).some((r:any)=>!r||![r.nodeId,r.analysisId,r.path].every(nonempty))))||
        (binding.report!==undefined&&(!binding.report||!['nodeId','analysisId','path'].every(k=>nonempty(binding.report[k]))))))throw new Error('后处理来源引用无效。');
      const baseline=n.data.comparisonBaseline;
      if(baseline!==undefined&&(!baseline||!nonempty(baseline.nodeId)||!nonempty(baseline.attemptId)))throw new Error('对照基线记录格式无效。');
      if(n.data.programDraft!==undefined){
        const draft=n.data.programDraft;
        if(n.data.kind!=='program'||!draft||typeof draft.alias!=='string'||typeof draft.command!=='string'||
          !Array.isArray(draft.files)||!draft.files.every((file:{name?:unknown;text?:unknown}|null)=>file&&typeof file.name==='string'&&typeof file.text==='string')||
          (draft.sources!==undefined&&(!Array.isArray(draft.sources)||!draft.sources.every((r:Record<string,unknown>)=>r&&['source_attempt_id','file','name','node_id'].every(k=>typeof r[k]==='string'))))||
          !Array.isArray(draft.outputs)||!draft.outputs.every((name:unknown)=>typeof name==='string'))throw new Error('自定义程序草稿格式无效。');
      }
      if(n.data.scanSpec!==undefined&&(n.data.kind!=='scan'||!calculationKinds.includes(n.data.scanSpec.calculationKind)))throw new Error('迭代计算类型无效。');
      if(n.data.structure!==undefined) {if(n.data.kind!=='structure')throw new Error('结构只能绑定输入结构节点。');validateStructure(n.data.structure);}
      if(n.data.structureOrigin!==undefined){if(n.data.kind!=='structure')throw new Error('来源记录只属于结构节点');validateStructureOrigin(n.data.structureOrigin,n.data.structure);}
      if(n.data.structureOriginNodeId!==undefined&&(!n.data.structureOrigin||!nonempty(n.data.structureOriginNodeId)))throw new Error('结构来源连线引用无效');
      if(n.data.parameters!==undefined)validateLayer(n.data.parameters);
      if(n.data.inputDraft!==undefined){const d=n.data.inputDraft;if(!d||typeof d!=='object'||Array.isArray(d)||!Object.entries(d).every(([k,v])=>['grid','center','path','line_points','potcar_id','potcar_provenance_id','reason','projections','num_wann','path_structure_hash','path_source_attempt_id','path_source_file','kmesh_info','sampling','kspacing','kgamma','mesh_shift','kpoints_edit','selective_flags','selective_base','poscar_edit','poscar_text','poscar_base','poscar_edit_base','weighted_kpoints'].includes(k)&&typeof v==='string'&&(['poscar_edit','poscar_text','weighted_kpoints','kpoints_edit'].includes(k)?new TextEncoder().encode(v).length<=262144:v.length<=20000)))throw new Error('输入文件配置格式无效。');}
      nodeIds.add(n.id);
    }
    const edgeIds = new Set();
    for (const e of p.edges) {
      if (!e || !nonempty(e.id) || edgeIds.has(e.id) || !nodeIds.has(e.source) || !nodeIds.has(e.target) || e.source === e.target) throw new Error('流程连接无效。');
      edgeIds.add(e.id);
    }
  }
  if (!projectIds.has(w.activeId)) throw new Error('当前项目不存在。');
  return cleanWorkspace(w as Workspace);
}
export function canConnect(nodes: Step[], edges: Edge[], source: string, target: string): boolean {
  if (source === target || !nodes.some(n=>n.id===source) || !nodes.some(n=>n.id===target) || nodes.find(n=>n.id===target)?.data.kind === 'structure' || edges.some(e=>e.source===source && e.target===target)) return false;
  const a=nodes.find(n=>n.id===source)!,b=nodes.find(n=>n.id===target)!,p={nodes,edges} as Project;
  if(a.data.kind==='analysis'||b.data.kind==='analysis'&&a.data.kind==='structure')return false;
  if(b.data.kind!=='analysis'&&a.data.kind==='program'&&b.data.kind!=='program'||b.data.kind==='program'&&a.data.kind==='structure')return false;
  const from=calculationKind(a,p),to=calculationKind(b,p);
  if(b.data.kind==='scan'&&!independentScan(b)&&!['relax','scf','wannier90'].includes(a.data.kind))return false;
  if(b.data.kind!=='analysis'&&b.data.kind!=='program'&&(a.data.kind==='scan'||independentScan(b))&&(['relax','scf'].includes(to||'')?!['structure','relax','scf'].includes(from||''):['bands','dos','vasp-wannier'].includes(to||'')?from!=='scf':to==='wannier90'?from!=='vasp-wannier':true))return false;
  if(to==='wannier90'&&from!=='vasp-wannier')return false;
  const seen = new Set<string>();
  const visit = (id: string): boolean => { if(id === source) return true; if(seen.has(id)) return false; seen.add(id); return edges.filter(e=>e.source===id).some(e=>visit(e.target)); };
  return !visit(target);
}
export function inspectFlow(p: Project): Issue[] {
  const out: Issue[] = [];
  if (!p.nodes.length) out.push({level:'error',message:'流程为空，请添加输入结构和计算节点。'});
  if (p.nodes.some(n=>!['program','analysis'].includes(n.data.kind))&&!p.nodes.some(n=>n.data.kind === 'structure')) out.push({level:'error',message:'缺少输入结构节点。'});
  for (const n of p.nodes) {
    const parents = p.edges.filter(e=>e.target===n.id).map(e=>p.nodes.find(x=>x.id===e.source)).filter(Boolean) as Step[];
    if (n.data.kind !== 'structure' && !['program','analysis'].includes(n.data.kind) && !parents.length) out.push({level:'error',nodeId:n.id,message:`「${n.data.label}」尚未连接上游节点。`});
    if (['bands','dos','vasp-wannier'].includes(calculationKind(n,p)||'') && !parents.some(x=>calculationKind(x,p)==='scf')) out.push({level:'error',nodeId:n.id,message:`「${n.data.label}」需要连接静态自洽节点。`});
    if (calculationKind(n,p)==='wannier90' && (parents.length!==1 || calculationKind(parents[0],p)!=='vasp-wannier')) out.push({level:'error',nodeId:n.id,message:`「${n.data.label}」需要直接连接一个 VASP→Wannier 接口节点。`});
    if(n.data.kind==='scan'&&!independentScan(n)&&(parents.length!==1||!['relax','scf','wannier90'].includes(parents[0].data.kind)))out.push({level:'error',nodeId:n.id,message:`「${n.data.label}」需要直接连接一个 relax、SCF 或 Wannier90 节点。`});
    if (n.data.kind === 'structure' && parents.length) out.push({level:'error',nodeId:n.id,message:'输入结构不能接收上游连接。'});
  }
  const visiting = new Set<string>(), visited = new Set<string>();
  const cycle = (id: string): boolean => { if(visiting.has(id)) return true; if(visited.has(id)) return false; visiting.add(id); if(p.edges.filter(e=>e.source===id).some(e=>cycle(e.target))) return true; visiting.delete(id); visited.add(id); return false; };
  if (p.nodes.some(n=>cycle(n.id))) out.push({level:'error',message:'流程存在循环连接，请删除形成回路的连线。'});
  if (!out.length) out.push({level:'info',message:'流程连接检查通过。尚未检查物理参数或生成计算输入。'});
  return out;
}
export function mergeWorkspace(current: Workspace, imported: Workspace, workspaceRoot='$HOME/fpilot'): Workspace {
  const projects = imported.projects.map(p=>{
    const ids = new Map(p.nodes.map(n=>[n.id,uid()]));
    const id=uid(),base=(p.remoteSlug||slugify(p.name)||'project').slice(0,55).replace(/-+$/,'');
    return {...p,id,remotePathPolicy:COMPACT_PATH_POLICY,remoteWorkspaceRoot:workspaceRoot,remoteDirectories:{},stagePolicy:'kind-fixed-v1' as const,remoteSlug:`${base}-${id.slice(0,8)}`,name:`${p.name.slice(0,190)} · 导入`,nodes:p.nodes.map(n=>{const data=clearExecutionBindings(n.data);if(Object.keys(staticDefaults(data.kind)).length)data.parameters={...data.parameters,values:{...staticDefaults(data.kind,data.parameters?.stageDefaults),...data.parameters?.values}};data.stageSequence=STAGE_SEQUENCES[data.kind];const origin=data.structureOrigin as StructureOrigin|undefined,originNode=typeof data.structureOriginNodeId==='string'?data.structureOriginNodeId:origin?.project_id===p.id?origin.node_id:undefined;if(originNode&&ids.has(originNode))data.structureOriginNodeId=ids.get(originNode);else delete data.structureOriginNodeId;return {...n,id:ids.get(n.id)!,data};}),edges:p.edges.map(e=>({...e,id:uid(),source:ids.get(e.source)!,target:ids.get(e.target)!}))};
  });
  if(current.projects.length+projects.length>100) throw new Error('最多保存 100 个项目，请先导出备份并整理。');
  return {...current,activeId:projects[0].id,projects:[...current.projects,...projects]};
}
