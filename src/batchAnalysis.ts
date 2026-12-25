import {cardRunIds} from './analysisCards';
import {analysisRequest,analysisSources,analysisOptions,reportRequirement,extensionDraftKey,extensionDrafts} from './analysisPreset';
import {runtimeChoice,analysisLocation,type ExtensionManifest,type EnvironmentData} from './extensionModel';
import type {SourceCandidate} from './extensionSourceSelection';
import {analysisCalculationIds,memberOf,hasReportInput,legacyReportHint} from './structureBatch';
import {calculationKind} from './scanNodes';
import type {Project,Step} from './model';

export type Candidate=SourceCandidate&{owner_node_id?:string};
export type Receipt={analysis_id?:string;state:string;attempt_id?:string;extension_id?:string};
export type Catalog={packages:ExtensionManifest[];attempts:Candidate[];environment:EnvironmentData;receipts:Record<string,Receipt>};
export type Choice={attempt?:string;location?:string};
export type BatchRequest={
  run_note?:string;
  project_id:string;card_id:string;extension_id:string;extension_revision?:string;location:string;alias:string;runtime_python:string;
  sources:{kind:'attempt';attempt_id:string;files:Record<string,string>}[];options:Record<string,unknown>;revision:number;
};
export type Review={request:BatchRequest;status:string;reason:string;preview_id?:string;review_id?:string;script?:string;files?:string[]};
export function approved(review?:Review):review is Review&{preview_id:string;review_id:string}{
  return !!review?.preview_id&&!!review.review_id&&['APPLICABLE','BASIC'].includes(review.status);
}

export function candidates(project:Project,card:Step,catalog:Catalog){
  const scope=analysisCalculationIds(project,card);
  const pinned=card.data.analysisBinding?.attemptId;
  const manifest=catalog.packages.find(m=>m.id===card.data.extensionId);
  return catalog.attempts.filter(r=>{
    const owner=r.owner_node_id||r.node_id||'';
    if(r.state!=='COMPLETED'||(scope?!scope.has(owner):r.id!==pinned))return false;
    const parent=project.nodes.find(n=>n.id===owner);
    return (!parent||calculationKind(parent,project)===r.stage)&&(!manifest?.stages?.length||manifest.stages.includes(r.stage));
  });
}

export function prepareCard(project:Project,card:Step,catalog:Catalog,choice:Choice={}){
  const binding=card.data.analysisBinding||{},id=card.data.extensionId;
  const manifest=catalog.packages.find(m=>m.id===id);
  const optionsForSource=candidates(project,card,catalog);
  const attempt=binding.attemptId??choice.attempt??(optionsForSource.length===1?optionsForSource[0].id:'');
  const primary=optionsForSource.find(r=>r.id===attempt);
  const base={card,manifest,primary,optionsForSource};
  const blocked=(reason:string)=>({...base,reason,request:undefined});
  if(cardRunIds(binding).length)return blocked('已有分析记录，请到卡片核对原运行');
  if(catalog.receipts[card.id])return blocked('已有批量创建回执');
  if(!id||!manifest?.enabled)return blocked(id?'扩展未安装或已停用':'请先选择后处理扩展');
  if(!manifest.contexts.includes('attempt'))return blocked('此扩展不支持计算运行来源');
  if(hasReportInput(project,card))return blocked(legacyReportHint);
  const requirement=reportRequirement(manifest);
  if(requirement)return blocked(requirement);
  if(!primary)return blocked(binding.attemptId?'原运行不可用或与连线不符':optionsForSource.length?'有多次完成记录，请选择运行':'等待上游完成或补选计算来源');
  const key=extensionDraftKey(project.id,{kind:'attempt',attempt_id:primary.id},card.id,id);
  const extra=extensionDrafts.get<string[]>(key+':extra',[]);
  const files=extensionDrafts.get<Record<string,Record<string,string>>>(key+':files',{});
  const selected=[primary.id,...extra];
  if(selected.length<manifest.sources.min||selected.length>manifest.sources.max||extra.some(k=>!k))
    return blocked('需要 '+manifest.sources.min+'–'+manifest.sources.max+' 个来源，请在卡片补选');
  if(new Set(selected).size!==selected.length||extra.some(k=>!catalog.attempts.some(r=>r.id===k&&r.state==='COMPLETED')))
    return blocked('附加来源重复或已不可用');
  const draft=extensionDrafts.get<Record<string,Record<string,unknown>>>(key,{})[id];
  const options=analysisOptions(manifest,card.data.analysisPreset,draft,primary.stage);
  const location=choice.location||analysisLocation(manifest,extensionDrafts.get(key+':location',''),primary.alias,catalog.environment.runtimes);
  if(!location||!manifest.execution.locations.includes(location))return blocked('请检查扩展的运行位置');
  const alias=location==='ssh'?extensionDrafts.get(key+':alias','')||primary.alias:'';
  if(location==='ssh'&&selected.some(k=>catalog.attempts.find(r=>r.id===k)?.alias!==alias))
    return blocked('来源与运行服务器不一致，请在卡片核对运行位置和附加来源');
  const runtime=runtimeChoice(id,location,alias,catalog.environment);
  const sources=analysisSources({kind:'attempt',attempt_id:primary.id},extra,files);
  const request:Omit<BatchRequest,'revision'>={card_id:card.id,extension_revision:manifest.revision,
    run_note:extensionDrafts.get(key+':note',card.data.note||'').trim(),
    ...analysisRequest(project.id,id,sources,options,location,alias,runtime?.python)};
  return {...base,request,reason:runtime?.python?'':'请配置'+(alias||'本机')+'的 Python 环境'};
}

export function attachReceipts(project:Project,receipts:Record<string,Receipt>){
  let changed=false;
  const nodes=project.nodes.map(n=>{
    const item=receipts[n.id],binding=n.data.analysisBinding;
    if(n.data.kind!=='analysis'||!item?.analysis_id||!item.attempt_id||item.extension_id!==n.data.extensionId||
      cardRunIds(binding).length||binding?.attemptId&&binding.attemptId!==item.attempt_id)return n;
    changed=true;
    return {...n,data:{...n.data,analysisBinding:{...binding,attemptId:item.attempt_id,resultId:item.analysis_id,runIds:[item.analysis_id]}}};
  });
  return changed?{...project,nodes,updatedAt:new Date().toISOString()}:project;
}

export function batchCards(project:Project,batch:string,selection:string[]){
  const ids=new Set(selection);
  return project.nodes.filter(n=>n.data.kind==='analysis'&&(batch?memberOf(n)?.batch===batch:ids.has(n.id)));
}
