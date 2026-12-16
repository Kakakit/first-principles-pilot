import {copyAnalysisSettings,type AnalysisTemplates} from './analysisTemplate';
import {inspectFlow,makeStep,uid,type Project,type Step} from './model';
import {clearExecutionBindings,nextStageSequence,VASP_KINDS} from './stagePolicy';
import type {StructureDocument} from './structure';

export type BatchInput={name:string;structure:StructureDocument};
export type Member={batch:string;member:string;name:string};
export function memberOf(node?:Step):Member|undefined{
  const value=node?.data.batchMember as Partial<Member>|undefined;
  if(typeof value?.batch==='string'&&typeof value.member==='string'&&typeof value.name==='string')return value as Member;
}

export function routeTo(project:Project,endpoint:string){
  const ids=new Set<string>(),pending=[endpoint];
  while(pending.length){
    const id=pending.pop()!;
    if(ids.has(id))continue;
    ids.add(id);
    for(const edge of project.edges)if(edge.target===id)pending.push(edge.source);
  }
  return [...ids];
}

// Keep legacy edges readable, but never infer a calculation through another analysis.
export function hasReportInput(project:Project,card:Step){
  const binding=card.data.analysisBinding;
  return !!binding?.report||!!Object.keys(binding?.reports||{}).length||
    project.edges.some(e=>e.target===card.id&&project.nodes.some(n=>n.id===e.source&&n.data.kind==='analysis'));
}

export const legacyReportHint='此卡片使用旧版报告关联。请右键选择「复制并连接到多个节点…」，选择原始计算节点并核对参数。历史结果仍可查看。';

export function analysisCalculationIds(project:Project,card:Step){
  const member=memberOf(card);
  const ids=new Set<string>();
  const nodes=new Map(project.nodes.map(n=>[n.id,n]));
  for(const edge of project.edges){
    if(edge.target!==card.id)continue;
    const parent=nodes.get(edge.source);
    if(!parent||parent.data.kind==='analysis'||parent.data.kind==='structure')continue;
    const tag=memberOf(parent);
    if(member&&(tag?.batch!==member.batch||tag.member!==member.member))continue;
    ids.add(parent.id);
  }
  return member||ids.size||hasReportInput(project,card)?ids:undefined;
}

// A single VASP route may feed several independent terminal analyses.
export function templateRoute(project:Project,selection:string[]){
  const ids=new Set(selection);
  const byId=new Map(project.nodes.map(n=>[n.id,n]));
  for(const e of project.edges)if(ids.has(e.target)&&byId.get(e.source)?.data.kind==='structure')ids.add(e.source);
  const nodes=project.nodes.filter(n=>ids.has(n.id));
  if(nodes.length!==ids.size)throw new Error('模板节点已变化，请重新选择。');
  if(nodes.some(n=>!['structure','analysis',...VASP_KINDS].includes(n.data.kind)))throw new Error('本次选区仅支持结构、VASP 和后处理节点。');
  if(!nodes.some(n=>VASP_KINDS.some(k=>k===n.data.kind)))throw new Error('请选中要复用的 VASP 计算节点，或从下拉框选择路线终点。');
  for(const n of nodes)if(n.data.kind==='analysis'&&hasReportInput(project,n))
    throw new Error('「'+n.data.label+'」'+legacyReportHint);
  const edges=project.edges.filter(e=>ids.has(e.target));
  const parents=new Map(nodes.map(n=>[n.id,[] as Step[]]));
  const roots=nodes.filter(n=>n.data.kind==='structure');
  if(roots.length!==1)throw new Error('请从同一输入结构开始，选齐中间的计算节点。');
  const successors=new Map<string,Step>();
  for(const {source,target} of edges){
    const parent=byId.get(source),child=byId.get(target)!;
    if(!parent||!ids.has(source))throw new Error('请选齐「'+child.data.label+'」的上游节点，或从下拉框选择路线终点。');
    const upstream=parents.get(target)!;
    if(upstream.includes(parent))throw new Error('模板中存在重复连线。');
    upstream.push(parent);
    if(child.data.kind==='analysis'){
      if(parent.data.kind==='structure')throw new Error('后处理须直接连接到计算节点。');
    }else{
      if(parent.data.kind==='analysis'||upstream.length>1)throw new Error('每个计算节点需要唯一的结构或计算上游。');
      if(successors.has(source))throw new Error('计算有分支，请选择一条 VASP 路线，可同时选择多个后处理分支。');
      successors.set(source,child);
    }
  }
  const issue=inspectFlow({...project,nodes,edges}).find(i=>i.level==='error');
  if(issue)throw new Error(issue.message);
  const chain:Step[]=[];
  for(let n:Step|undefined=roots[0];n;n=successors.get(n.id))chain.push(n);
  const analyses=nodes.filter(n=>n.data.kind==='analysis');
  if(chain.length+analyses.length!==nodes.length)throw new Error('请选齐一条连续的计算路线。');
  const positions=new Map(chain.map((n,column)=>[n.id,{column,row:0}]));
  const heights=new Map([...positions.values()].map(({column})=>[column,1]));
  for(const n of analyses){
    const upstream=parents.get(n.id)!;
    if(!upstream.length)throw new Error('「'+n.data.label+'」未连接上游，请先连接计算节点。');
    const column=1+Math.max(...upstream.map(p=>positions.get(p.id)!.column));
    const row=heights.get(column)||0;
    positions.set(n.id,{column,row});heights.set(column,row+1);
    chain.push(n);
  }
  return {chain,edges,parents,positions,analyses,rows:Math.max(...heights.values())};
}

export function templateChain(project:Project,selection:string[]){
  return templateRoute(project,selection).chain;
}

export function instantiateBatch(project:Project,selection:string[],files:BatchInput[],templates?:AnalysisTemplates){
  const route=templateRoute(project,selection);
  if(!files.length)throw new Error('请选择至少一个有效结构。');
  if(project.nodes.length+route.chain.length*files.length>500||project.edges.length+route.edges.length*files.length>2000)throw new Error('生成后将超过项目的 500 个节点或 2000 条连线上限，请减少结构数。');
  const batch=uid(),nodes=[...project.nodes],edges=[...project.edges];
  const top=Math.max(0,...nodes.map(n=>n.position.y))+240;
  for(const [index,file] of files.entries()){
    const member=uid(),copies=new Map<string,string>();
    for(const source of route.chain){
      const sequence=nextStageSequence({...project,nodes},source.data.kind);
      if(sequence>999)throw new Error('项目阶段编号超过 999，请拆分项目。');
      const {column,row}=route.positions.get(source.id)!;
      const y=top+(index*route.rows+row)*220;
      if(y>1e6)throw new Error('批量节点位置超出画布范围，请先调整原节点位置。');
      const node=makeStep(source.data.kind,{x:80+column*320,y},sequence);
      node.data.batchMember={batch,member,name:file.name};
      const oldName=memberOf(source)?.name.slice(-60);
      const title=oldName&&source.data.label.startsWith(oldName+' · ')?source.data.label.slice(oldName.length+3):source.data.label;
      node.data.label=(file.name.slice(-60)+' · '+title).slice(0,100);
      if(source.data.kind==='structure'){
        node.data.structure=file.structure;
        node.data.params.material=file.structure.formula.slice(0,200);
      }else if(source.data.kind==='analysis'){
        copyAnalysisSettings(source,node,templates?.get(source.id));
      }else{
        copyBatchVaspSettings(source,node,column>1);
      }
      copies.set(source.id,node.id);
      nodes.push(node);
    }
    for(const edge of route.edges)edges.push({id:uid(),source:copies.get(edge.source)!,target:copies.get(edge.target)!});
  }
  return {...project,nodes,edges};
}

// Only transfer settings independent of a particular site, file or attempt.
export function copyBatchVaspSettings(source:Step,node:Step,hasCalculationParent:boolean){
  const data=clearExecutionBindings(source.data);
  const rule=source.data.sourceDraft as Record<string,unknown>|undefined;
  if(rule?.mode==='upstream'&&hasCalculationParent||rule?.mode==='new'){
    node.data.sourceDraft=Object.fromEntries(Object.entries(rule).filter(([key])=>['mode','purpose','files','read_charge','inherit_structure'].includes(key)));
  }
  node.data.params=data.params;
  node.data.note=data.note;
  node.data.parameters=data.parameters;
  if(node.data.parameters)delete node.data.parameters.moments;
  const input=data.inputDraft as Record<string,string>|undefined;
  if(input)node.data.inputDraft=Object.fromEntries(Object.entries(input).filter(([key])=>['grid','center','mesh_shift','line_points','kspacing','kgamma','sampling'].includes(key)));
}
