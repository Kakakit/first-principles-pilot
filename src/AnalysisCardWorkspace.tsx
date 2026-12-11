import {NodeTitle} from './WorkflowSummary';
import AnalysisStep from './AnalysisStep';
import {useEffect,useState} from 'react';
import type {AnalysisBinding,Project,Step} from './model';
import {analysisLabel,runningAnalysis,type Analysis,type ExtensionManifest} from './extensionModel';
import {cardRunIds,analysisConsumers,PinAnalysisContext} from './analysisCards';
import type {ArtifactRule} from './extensionProjectArtifact';
import ExtensionPanel from './ExtensionPanel';
import ExtensionResult from './ExtensionResult';
import {sourceCaption,type SourceCandidate} from './extensionSourceSelection';
import {requestJson,errorMessage} from './apiClient';

type Page='config'|'run'|'results';
type Props={rename:(name:string,remember:boolean)=>void;page:Page;viewedId?:string;go:(page:Page,id?:string)=>void;project:Project;node:Step;editable:boolean;update:(binding:AnalysisBinding,extension?:string)=>void;
  next:(record:Analysis,extension:ExtensionManifest,rule:ArtifactRule)=>void};
export default function AnalysisCardWorkspace({project,node,editable,update,next,page,go,viewedId,rename}:Props){
  const binding=node.data.analysisBinding||{};
  const [sources,setSources]=useState<SourceCandidate[]>([]),[records,setRecords]=useState<Analysis[]>([]);
  const [packages,setPackages]=useState<ExtensionManifest[]>([]),[error,setError]=useState(''),[loaded,setLoaded]=useState(false);
  const [revision,reload]=useState(0);
  const runIds=cardRunIds(binding).reverse();
  const resultId=page==='results'&&viewedId?viewedId:binding.resultId||runIds[0];
  const [limit,setLimit]=useState(20);
  const visibleIds=runIds.slice(0,limit);
  const parents=project.nodes.filter(n=>project.edges.some(e=>e.source===n.id&&e.target===node.id));
  const ids=[...new Set([resultId,binding.report?.analysisId,...Object.values(binding.reports||{}).map(r=>r.analysisId),...(page==='run'?visibleIds:[]),...(page==='config'?parents.flatMap(p=>cardRunIds(p.data.analysisBinding)):[])].filter(Boolean))].sort().join(',');
  useEffect(()=>{
    const controller=new AbortController();
    const get=(path:string)=>requestJson('/api/extension-host/'+path,undefined,undefined,{signal:controller.signal});
    const q='?project_id='+encodeURIComponent(project.id);
    setError('');
    void Promise.all([get('sources'+q),(async()=>{const keys=ids?ids.split(','):[],analyses:Analysis[]=[];for(let i=0;i<keys.length;i+=50){const part=await get('analyses'+q+'&ids='+keys.slice(i,i+50).join(','));analyses.push(...part.analyses);}return {analyses};})(),get('packages')]).then(([s,r,p])=>{
      if(!controller.signal.aborted){setSources(s.attempts);setRecords(r.analyses);setPackages(p.packages);setLoaded(true);}
    }).catch(e=>{if(!controller.signal.aborted){setError(errorMessage(e));setLoaded(false);}});
    return ()=>controller.abort();
  },[project.id,revision,ids]);
  const calculations=parents.filter(n=>n.data.kind!=='analysis');
  const choices=sources.filter(s=>s.state==='COMPLETED'&&(!calculations.length||calculations.some(n=>n.id===s.node_id||n.id===(s as SourceCandidate&{owner_node_id?:string}).owner_node_id)));
  const attempt=choices.find(s=>s.id===binding.attemptId);
  const result=records.find(r=>r.id===resultId&&runIds.includes(r.id));
  useEffect(()=>{
    if(!records.some(r=>runningAnalysis(r.state)||r.presentation?.status==='GENERATING'))return;
    const timer=window.setTimeout(()=>reload(v=>v+1),5000);
    return ()=>window.clearTimeout(timer);
  },[records]);
  const extension=packages.find(e=>e.id===node.data.extensionId);
  const namedRules:ArtifactRule[]=extension?.ui_schema['ui:projectArtifacts']||[];
  const report=binding.report;
  const reportRecord=report&&records.find(r=>r.id===report.analysisId);
  const connected=parents.some(p=>p.id===report?.nodeId);
  const compatible=reportRecord&&analysisConsumers(reportRecord,packages).find(c=>c.extension.id===node.data.extensionId&&c.rule.path===report?.path);
  const validReport=!report||Boolean(connected&&compatible);
  const pinned=(field:string)=>{const pin=binding.reports?.[field],parent=parents.find(p=>p.id===pin?.nodeId);
    return parent&&cardRunIds(parent.data.analysisBinding).includes(pin!.analysisId)?records.find(r=>r.id===pin!.analysisId):undefined;};
  const namedExtra=namedRules.find(rule=>rule.match==='same_sources'&&pinned(rule.field));
  const extra=namedExtra?pinned(namedExtra.field)!.sources.flatMap(s=>s.attempt_id&&s.attempt_id!==binding.attemptId?[s.attempt_id]:[]):compatible?.rule.match==='same_sources'?reportRecord!.sources.flatMap(s=>s.attempt_id&&s.attempt_id!==binding.attemptId?[s.attempt_id]:[]):[];
  const reuseQuery=page==='run'&&validReport&&compatible?.rule.match==='same_sources'&&report&&attempt&&reportRecord?.sources.some(s=>s.attempt_id===attempt.id)
    ?new URLSearchParams({project_id:project.id,analysis_id:report.analysisId,extension_id:compatible.extension.id}).toString():'';
  const [newRunFor,setNewRunFor]=useState('');
  const [reused,setReused]=useState<{query:string;items:{id:string;name:string;created_at:string}[];error?:string}>();
  useEffect(()=>{
    if(!reuseQuery)return;
    const controller=new AbortController();
    void requestJson('/api/extension-host/reusable-analyses?'+reuseQuery,undefined,undefined,{signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted)setReused({query:reuseQuery,items:data.analyses});})
      .catch(e=>{if(!controller.signal.aborted)setReused({query:reuseQuery,items:[],error:errorMessage(e)});});
    return ()=>controller.abort();
  },[reuseQuery,revision]);
  return <section className="node-results" data-navigation-scroll><article className="input-submit-card">
    <div className="handoff-heading"><NodeTitle label={node.data.label} readOnly={!editable} onRename={rename}/><button className="button" onClick={()=>reload(v=>v+1)}>刷新记录</button></div>
    {error&&<p role="alert">{error}</p>}
    {loaded&&<>
      {page!=='results'&&report&&<p role="status">{validReport?'上游报告':'上游报告不可用或连线已移除'} · {reportRecord?.manifest.name} · {report.path} {reportRecord&&new Date(reportRecord.created_at).toLocaleString()}</p>}
      {page!=='results'&&namedRules.map(rule=>{
        const pin=binding.reports?.[rule.field],source=pinned(rule.field);
        const choices=parents.flatMap(parent=>cardRunIds(parent.data.analysisBinding).flatMap(id=>{
          const r=records.find(item=>item.id===id);
          return r&&analysisConsumers(r,packages).some(c=>c.extension.id===extension?.id&&c.rule.field===rule.field)?[{parent,r}]:[];
        }));
        return <label className="field" key={rule.field}>{rule.title} · 冻结报告副本
          <select disabled={!editable||page!=='config'} value={pin?JSON.stringify([pin.nodeId,pin.analysisId]):''} onChange={event=>{
            const choice=choices.find(c=>JSON.stringify([c.parent.id,c.r.id])===event.target.value);
            const reports={...binding.reports};if(choice)reports[rule.field]={nodeId:choice.parent.id,analysisId:choice.r.id,path:rule.path};else delete reports[rule.field];
            update({...binding,reports,resultId:undefined,attemptId:binding.attemptId||(rule.match==='same_sources'?choice?.r.sources[0]?.attempt_id:undefined)},extension?.id);
          }}><option value="">选择已连线卡片的一次运行</option>{pin&&!choices.some(c=>c.parent.id===pin.nodeId&&c.r.id===pin.analysisId)&&<option value={JSON.stringify([pin.nodeId,pin.analysisId])}>原报告不可用，请重新选择</option>}
          {choices.map(({parent,r})=><option key={parent.id+r.id} value={JSON.stringify([parent.id,r.id])}>{parent.data.label} · {new Date(r.created_at).toLocaleString()} · {rule.path}</option>)}</select>
          {source&&parents.find(p=>p.id===pin?.nodeId)?.data.analysisBinding?.resultId!==source.id&&<small>已固定历史版本，可手动选择其他运行。</small>}
        </label>;
      })}
      {page==='config'&&parents.filter(p=>p.data.kind==='analysis').map(p=>{
        const upstream=records.find(r=>r.id===p.data.analysisBinding?.resultId);
        return upstream&&analysisConsumers(upstream,packages).filter(c=>!c.extension.ui_schema['ui:projectArtifacts']).map(({extension,rule})=><button className="button" key={p.id+extension.id}
          disabled={!editable} onClick={()=>update({report:{nodeId:p.id,analysisId:upstream.id,path:rule.path},attemptId:rule.match==='same_sources'?upstream.sources[0]?.attempt_id:binding.attemptId},extension.id)}>
          使用「{p.data.label}」的{rule.title} · {extension.name}</button>);
      })}
      {page==='config'&&<><label className="field">计算来源<select disabled={!editable} value={binding.attemptId||''} onChange={e=>update({...binding,attemptId:e.target.value||undefined,resultId:undefined},node.data.extensionId)}>
        <option value="">选择已完成的运行</option>
        {binding.attemptId&&!attempt&&<option value={binding.attemptId}>原运行不可用或与当前连线不符</option>}
        {choices.map(s=><option key={s.id} value={s.id}>{sourceCaption(s,true)}</option>)}</select></label>
      {!choices.length&&<p>当前来源范围内没有已完成的计算运行。</p>}
      </>}
      {page==='results'&&loaded&&resultId&&!result&&<p role="alert">原分析结果不可用，请检查分析回收区。</p>}
      {page==='results'&&!resultId&&<p>这张卡片还没有关联分析结果。</p>}
      {page==='results'&&result&&<><h3>已关联的分析结果</h3><PinAnalysisContext.Provider value={undefined}><ExtensionResult record={result} onChanged={async()=>reload(v=>v+1)} onRefresh={editable?async()=>{const current=await requestJson('/api/extension-host/analyses/'+encodeURIComponent(result.id)+'/refresh',{});reload(v=>v+1);return current;}:undefined}/></PinAnalysisContext.Provider>
        {analysisConsumers(result,packages).map(({extension,rule})=><button className="button" key={extension.id+rule.field} disabled={!editable} onClick={()=>next(result,extension,rule)}>用此结果继续 · {extension.name} · {rule.title}</button>)}</>}
      {reuseQuery&&<div><h3>可复用的已有分析</h3>{reused?.query!==reuseQuery?<p>正在核对报告与计算来源…</p>:reused.error?<p role="alert">{reused.error}</p>:reused.items.length?reused.items.map(r=>
        <button className="button" key={r.id} disabled={!editable} onClick={()=>{update({...binding,resultId:r.id},node.data.extensionId);go('results',r.id);}}>打开已有{r.name} · {new Date(r.created_at).toLocaleString()}</button>):<p>没有找到使用同一份报告及计算来源的完成记录。</p>} {editable&&newRunFor!==reuseQuery&&<button className="button" onClick={()=>setNewRunFor(reuseQuery)}>准备按当前参数新建分析</button>}</div>}
      {page==='run'&&<><h3>此卡片的运行记录</h3>{!runIds.length&&<p>还没有运行记录。</p>}{visibleIds.map(id=>{
        const row=records.find(r=>r.id===id);
        return row?<div className="action-row" key={id}><button className="button" onClick={()=>go('results',id)}>{row.manifest.name} · {new Date(row.created_at).toLocaleString()} · {analysisLabel(row.state)}</button>
          <AnalysisStep record={row} watch={id===visibleIds[0]}/>
          <small>计算 · {analysisLabel(row.computation_state||row.state)}　收集 · {analysisLabel(row.collection_state||'PENDING')}　展示 · {row.presentation?.status==='READY'?'已就绪':row.presentation?.status==='GENERATING'?'生成中':row.presentation?.status==='FAILED'?'生成失败':'未生成'}</small>
          {editable&&['FAILED','UNKNOWN'].includes(row.state)&&<button className="button" onClick={()=>void requestJson('/api/extension-host/analyses/'+id+'/refresh',{}).then(()=>reload(v=>v+1)).catch(e=>setError(errorMessage(e)))}>核对原运行</button>}
          {row.state==='PAUSED'&&editable&&<button className="button" onClick={()=>void requestJson('/api/extension-host/analyses/'+id+'/resume',{}).then(()=>reload(v=>v+1)).catch(e=>setError(errorMessage(e)))}>继续暂停的分析</button>}</div>:null;
      })}{limit<runIds.length&&<button className="button" onClick={()=>setLimit(n=>n+20)}>更多记录</button>}</>}
      {page==='run'&&attempt&&<p>主计算来源 · {sourceCaption(attempt,true)}</p>}
      {page==='run'&&!attempt&&<p>请先到参数页选择可用的计算来源。</p>}
    </>}
  </article>
  {page==='results'&&result&&<details className="workspace-card"><summary>本次分析的冻结参数</summary>{Object.entries(result.options||{}).map(([key,value])=><p key={key}><strong>{result.manifest.options_schema?.properties?.[key]?.title||key}</strong> · {typeof value==='string'&&value.startsWith('data:')?'已冻结的输入文件':JSON.stringify(value)}</p>)}</details>}
  {editable&&loaded&&page!=='results'&&(!reuseQuery||newRunFor===reuseQuery)&&attempt&&validReport&&<ExtensionPanel page={page} title={page==='config'?'分析参数':'执行环境与审阅'} key={JSON.stringify([node.id,attempt.id,node.data.extensionId,report,extra])} cardId={node.id} initialExtension={node.data.extensionId}
    onExtensionChange={id=>update({...binding,resultId:undefined,reports:undefined,report:undefined},id)} namedPins={Object.fromEntries(namedRules.flatMap(rule=>pinned(rule.field)&&binding.reports?.[rule.field]?.path===rule.path?[[rule.field,binding.reports[rule.field]]]:[]))} fixedReport={report} initialExtra={extra} onResult={r=>update({...binding,resultId:r.id},r.extension_id)}
    projectId={project.id} source={{kind:'attempt',attempt_id:attempt.id}}/>}
  {page==='config'&&<button className="button primary" onClick={()=>go('run')}>前往提交与监控</button>}
  </section>;
}
