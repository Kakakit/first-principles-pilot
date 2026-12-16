import {makeStep,uid,canConnect,type Step,type Project} from './model';
import {VASP_KINDS,nextStageSequence} from './stagePolicy';
import {calculationKind,calculationKinds} from './scanNodes';
import {memberOf,copyBatchVaspSettings} from './structureBatch';
import {copyAnalysisSettings,type AnalysisTemplate} from './analysisTemplate';
import type {ExtensionManifest} from './extensionModel';
import type {SourceCandidate} from './extensionSourceSelection';

export type CopyContext=AnalysisTemplate&{sources?:Array<SourceCandidate&{owner_node_id?:string}>};
export type CopyTarget={id:string;attemptId?:string};
export const canCopyToNodes=(node:Step)=>node.data.kind==='analysis'||VASP_KINDS.some(k=>k===node.data.kind);

export function sourceIssue(project:Project,template:Step,parent:Step,manifest?:ExtensionManifest){
  if(template.id===parent.id)return '模板本身';
  const kind=calculationKind(parent,project),target=template.data.kind;
  if(target==='analysis'){
    if(!calculationKinds.some(k=>k===kind))return '需要计算节点';
    if(template.data.extensionId){
      if(!manifest?.enabled||manifest.id!==template.data.extensionId)return '扩展未安装或未启用';
      if(!manifest.contexts.includes('attempt')||manifest.stages.length&&!manifest.stages.includes(kind))return '扩展不支持该阶段';
    }
  }else if(target==='relax'||target==='scf'){
    if(!['structure','relax','scf'].includes(kind))return '需要结构、优化或 SCF';
  }else if(kind!=='scf')return '需要 SCF';
  return '';
}
export function sourceRuns(ctx:CopyContext,parent:Step,project:Project){
  const kind=calculationKind(parent,project);
  return (ctx.sources||[]).filter(s=>s.state==='COMPLETED'&&(s.owner_node_id||s.node_id)===parent.id&&
    s.stage===kind&&(!ctx.manifest?.stages.length||ctx.manifest.stages.includes(s.stage)));
}
export function copyName(template:Step,parent:Step){
  const owner=memberOf(parent)?.name||parent.data.label;
  const prefix=memberOf(template)?.name;
  const title=prefix&&template.data.label.startsWith(prefix+' · ')?template.data.label.slice(prefix.length+3):template.data.label;
  return (owner.slice(-55)+' · '+title.slice(0,42)).slice(0,100);
}

function position(nodes:Step[],parent:Step,analysis:boolean){
  const x=parent.position.x+Math.max(300,(parent.measured?.width||232)+52);
  const height=analysis?72:174;
  const occupied=nodes.flatMap(node=>{
    const right=node.position.x+(node.measured?.width||248);
    const bottom=node.position.y+(node.measured?.height||(node.data.kind==='analysis'?72:174));
    return x<right+24&&x+272>node.position.x?[{start:node.position.y-height-24,end:bottom+24}]:[];
  });
  // Prefer the closest free spot on either side of a crowded row.
  let above=parent.position.y,below=above;
  for(const {start,end} of occupied.sort((a,b)=>a.start-b.start))if(below>start&&below<end)below=end;
  for(const {start,end} of occupied.sort((a,b)=>b.end-a.end))if(above>start&&above<end)above=start;
  const y=below-parent.position.y<=parent.position.y-above?below:above;
  if(Math.abs(x)>1e6||Math.abs(y)>1e6)throw new Error('副本位置超出画布范围，请先调整上游位置。');
  return {x,y};
}

export function copyToNodes(project:Project,templateId:string,targets:CopyTarget[],ctx:CopyContext={}){
  const template=project.nodes.find(n=>n.id===templateId);
  if(!template||!canCopyToNodes(template))throw new Error('请选择 VASP 或后处理卡片作为模板。');
  if(!targets.length||targets.length!==new Set(targets.map(t=>t.id)).size)throw new Error('请选择互不重复的上游节点。');
  if(project.nodes.length+targets.length>500||project.edges.length+targets.length>2000)throw new Error('创建后超过 500 个节点或 2000 条连线上限，请减少勾选。');
  const nodes=[...project.nodes],edges=[...project.edges],added:Step[]=[];
  const analysis=template.data.kind==='analysis';
  for(const target of targets){
    const parent=project.nodes.find(n=>n.id===target.id);
    if(!parent)throw new Error('上游节点已变化，请重新选择。');
    const issue=sourceIssue(project,template,parent,ctx.manifest);
    if(issue)throw new Error(parent.data.label+' · '+issue);
    const sequence=nextStageSequence({...project,nodes},template.data.kind);
    if(sequence>999)throw new Error('项目阶段编号超过 999，请拆分项目。');
    const child=makeStep(template.data.kind,position(nodes,parent,analysis),sequence);
    child.data.label=copyName(template,parent);
    const member=memberOf(parent);
    if(member)child.data.batchMember={...member};
    if(analysis){
      copyAnalysisSettings(template,child,ctx);
      if(target.attemptId){
        if(!sourceRuns(ctx,parent,project).some(r=>r.id===target.attemptId))throw new Error('所选运行与上游节点不匹配。');
        child.data.analysisBinding={attemptId:target.attemptId};
      }
    }else{
      copyBatchVaspSettings(template,child,parent.data.kind!=='structure');
    }
    nodes.push(child);
    if(!canConnect(nodes,edges,parent.id,child.id))throw new Error('无法连接 '+parent.data.label+'，请重新检查来源。');
    edges.push({id:uid(),source:parent.id,target:child.id});
    added.push(child);
  }
  return {project:{...project,nodes,edges},added};
}
