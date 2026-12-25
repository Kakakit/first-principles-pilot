import type {Project,Step,Kind} from './model';
import {clearExecutionBindings,staticDefaults} from './stagePolicy';
export const calculationKinds=['relax','scf','bands','dos','vasp-wannier','wannier90'] as const;
export type CalculationKind=typeof calculationKinds[number];
export type ScanSpec={calculationKind:CalculationKind};
export function calculationKind(node:Step,project?:Project):Kind;
export function calculationKind(node?:Step,project?:Project):Kind|undefined;
export function calculationKind(node?:Step,project?:Project):Kind|undefined {
 if(!node)return undefined;
 if(node.data.kind!=='scan')return node.data.kind;
 const spec=node.data.scanSpec as ScanSpec|undefined;
 if(spec)return spec.calculationKind;
 const parent=project?.nodes.find(n=>project.edges.some(e=>e.source===n.id&&e.target===node.id));
 return parent&&parent.data.kind!=='scan'?parent.data.kind:'scan';
}
export function independentScan(node?:Step){return node?.data.kind==='scan'&&Boolean(node.data.scanSpec);}
export function copyCalculationDraft(data:Step['data']):Step['data'] {
 const clean=clearExecutionBindings(data);
 if(data.wannierDrafts){clean.wannierDrafts=structuredClone(data.wannierDrafts);clean.activeWannierDraft=data.activeWannierDraft;}
 return clean;
}
export function calculationDefaults(node:Step,kind:CalculationKind,stageDefaults?:Record<string,string>):Step{
 const values={...node.data.parameters?.values};
 if(kind==='relax'){
  if(stageDefaults?.NSW&&(values.NSW===undefined||values.NSW==='0'))delete values.NSW;
  else if(!(Number(values.NSW)>0))values.NSW=null;
  if(stageDefaults?.IBRION&&(values.IBRION===undefined||values.IBRION==='-1'))delete values.IBRION;
  else if(!['1','2','3'].includes(values.IBRION||''))values.IBRION='2';
 }else Object.assign(values,staticDefaults(kind,stageDefaults));
 const data=clearExecutionBindings(node.data);
 return {...node,data:{...data,scanSpec:{calculationKind:kind},parameters:{...data.parameters,stageDefaults,values}}};
}
export function upgradeScan(project:Project,node:Step):Project {
 const parents=project.edges.filter(e=>e.target===node.id);
 const base=project.nodes.find(n=>n.id===parents[0]?.source);
 if(parents.length!==1||!base||!calculationKinds.includes(base.data.kind as CalculationKind))throw new Error('旧迭代须有唯一基础计算节点');
 const inherited=project.edges.filter(e=>e.target===base.id);
 if(inherited.length!==1)throw new Error('基础节点须有唯一实际上游，升级前请核对连线');
 const copied=copyCalculationDraft(base.data);
 const upgraded={...node,data:{...copied,kind:'scan' as const,executionMode:'scan' as const,label:node.data.label,note:node.data.note,stageSequence:node.data.stageSequence,stageSlug:node.data.stageSlug,scanSpec:{calculationKind:base.data.kind as CalculationKind},scanDraft:node.data.scanDraft,windowScanDraft:node.data.windowScanDraft}};
 return {...project,nodes:project.nodes.map(n=>n.id===node.id?upgraded:n),edges:[...project.edges.filter(e=>e.target!==node.id),{...parents[0],source:inherited[0].source}]};
}
/** Commas between values split cases; quoted INCAR text keeps its own commas. */
export function splitScanValues(text:string):string[]{
 const values:string[]=[];let start=0,quoted=false;
 for(let i=0;i<text.length;i++){
  if(quoted&&text[i]==='\\'&&text[i+1]==='"'){i++;continue;}
  if(text[i]==='"')quoted=!quoted;
  if(text[i]===','&&!quoted){values.push(text.slice(start,i));start=i+1;}
 }
 values.push(text.slice(start));return values;
}


export type ScanDimension={kind:'incar'|'u'|'j'|'kmesh'|'poscar';mode?:'volume_ratio'|'volume'|'length_scale';tag?:string;element?:string;start?:string;end?:string;step?:string;sampling?:'step'|'count'|'list';values?:string[];point_count?:number|'';meshText?:string;meshes?:number[][]};

// Existing workspaces store numeric rows. Once edited, the text itself is the draft.
export function meshDraftText(d:ScanDimension){
 return d.meshText??(d.meshes||[]).map(row=>row.join(' ')).join('\n');
}

// Parse only when building a preview or freeze request. Blank lines are not cases.
export function scanRequestDimension(d:ScanDimension,index:number){
 if(d.kind!=='kmesh'){
  if(d.point_count!=='')return d;
  if(d.sampling==='count')throw new Error('维度 '+(index+1)+' 的取样点数须为 2–64 的整数');
  const {point_count,...rest}=d;
  return rest;
 }
 const meshes:number[][]=[];
 const label='维度 '+(index+1)+' 的 k 网格';
 for(const [line,raw] of meshDraftText(d).split(/\r\n?|\n/).entries()){
  if(!raw.trim())continue;
  const fields=raw.trim().split(/\s+/);
  if(fields.length!==3||fields.some(x=>!/^\+?\d+$/.test(x)||Number(x)<1||Number(x)>1000)){
   throw new Error(label+'第 '+(line+1)+' 行需要三个 1–1000 的整数，例如 7 7 7');
  }
  meshes.push(fields.map(Number));
 }
 if(!meshes.length||meshes.length>64)throw new Error(label+'需要 1–64 行有效网格');
 return {kind:d.kind,meshes};
}
