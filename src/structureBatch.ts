import {inspectFlow,makeStep,uid,type Project,type Step} from './model';
import {clearExecutionBindings,nextStageSequence,VASP_KINDS} from './stagePolicy';
import type {StructureDocument} from './structure';

export type BatchInput={name:string;structure:StructureDocument};
export type Member={batch:string;member:string;name:string};
export function memberOf(node?:Step):Member|undefined{
  const value=node?.data.batchMember as Partial<Member>|undefined;
  if(typeof value?.batch==='string'&&typeof value.member==='string'&&typeof value.name==='string')return value as Member;
}

// Follow the selected linear chain by its edges, independently of click order.
export function templateChain(project:Project,selection:string[]){
  const ids=new Set(selection);
  for(const e of project.edges)if(ids.has(e.target)&&project.nodes.some(n=>n.id===e.source&&n.data.kind==='structure'))ids.add(e.source);
  const nodes=project.nodes.filter(n=>ids.has(n.id));
  if(!nodes.some(n=>n.data.kind!=='structure'))throw new Error('请选中要复用的 VASP 计算节点。');
  if(nodes.some(n=>n.data.kind!=='structure'&&!VASP_KINDS.some(k=>k===n.data.kind)))throw new Error('本次选区仅支持结构和 VASP 节点。');
  const edges=project.edges.filter(e=>ids.has(e.target));
  const roots=nodes.filter(n=>!edges.some(e=>e.target===n.id));
  if(roots.length!==1||roots[0].data.kind!=='structure')throw new Error('请从同一输入结构开始，选齐中间的计算节点。');
  const chain=[roots[0]];
  while(chain.length<nodes.length){
    const children=edges.filter(e=>e.source===chain.at(-1)!.id);
    const child=nodes.find(n=>n.id===children[0]?.target);
    if(children.length!==1||!child||chain.includes(child))throw new Error('请选中一条连续的计算链；有分支时可先选一条路径。');
    chain.push(child);
  }
  if(edges.length!==chain.length-1)throw new Error('选区包含额外上游，请检查来源连线。');
  const issue=inspectFlow({...project,nodes,edges}).find(i=>i.level==='error');
  if(issue)throw new Error(issue.message);
  return chain;
}

export function instantiateBatch(project:Project,selection:string[],files:BatchInput[]){
  const chain=templateChain(project,selection);
  if(!files.length)throw new Error('请选择至少一个有效结构。');
  if(project.nodes.length+chain.length*files.length>500||project.edges.length+(chain.length-1)*files.length>2000)throw new Error('生成后将超过项目的 500 个节点或 2000 条连线上限，请减少结构数。');
  const batch=uid(),nodes=[...project.nodes],edges=[...project.edges];
  const top=Math.max(0,...nodes.map(n=>n.position.y))+240;
  for(const [index,file] of files.entries()){
    const member=uid();
    let previous='';
    for(const [stage,source] of chain.entries()){
      const sequence=nextStageSequence({...project,nodes},source.data.kind);
      if(sequence>999)throw new Error('项目阶段编号超过 999，请拆分项目。');
      if(top+index*220>1e6)throw new Error('批量节点位置超出画布范围，请先调整原节点位置。');
      const node=makeStep(source.data.kind,{x:80+stage*320,y:top+index*220},sequence);
      node.data.batchMember={batch,member,name:file.name};
      node.data.label=(file.name.slice(-60)+' · '+source.data.label).slice(0,100);
      if(stage===0){
        node.data.structure=file.structure;
        node.data.params.material=file.structure.formula.slice(0,200);
      }else{
        const data=clearExecutionBindings(source.data);
        const rule=source.data.sourceDraft as Record<string,unknown>|undefined;
        if(rule?.mode==='upstream'&&stage>1||rule?.mode==='new'){
          node.data.sourceDraft=Object.fromEntries(Object.entries(rule).filter(([key])=>['mode','purpose','files','read_charge','inherit_structure'].includes(key)));
        }
        node.data.params=data.params;
        node.data.note=data.note;
        node.data.parameters=data.parameters;
        if(node.data.parameters)delete node.data.parameters.moments;
        const input=data.inputDraft as Record<string,string>|undefined;
        if(input)node.data.inputDraft=Object.fromEntries(Object.entries(input).filter(([key])=>['grid','center','mesh_shift','line_points','kspacing','kgamma','sampling'].includes(key)));
        edges.push({id:uid(),source:previous,target:node.id});
      }
      previous=node.id;
      nodes.push(node);
    }
  }
  return {...project,nodes,edges};
}
