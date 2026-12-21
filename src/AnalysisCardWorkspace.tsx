import RecordPlaceholder from './RecordPlaceholder';
import AnalysisNoteEditor from './AnalysisNoteEditor';
import {DeleteRecord} from './RecordCleanup';
import AnalysisRemoteCleanup,{cleaned} from './AnalysisRemoteCleanup';
import {NodeTitle} from './WorkflowSummary';
import {analysisCalculationIds,memberOf,hasReportInput,legacyReportHint} from './structureBatch';
import AnalysisStep from './AnalysisStep';
import {useEffect,useState} from 'react';
import {usePageVisible} from './usePageVisible';
import {pollSerial} from './pollSerial';
import type {AnalysisBinding,Project,Step} from './model';
import {analysisRunTitle,analysisLabel,runningAnalysis,awaitingPresentation,type Analysis} from './extensionModel';
import {cardRunIds,PinAnalysisContext} from './analysisCards';
import ExtensionPanel from './ExtensionPanel';
import ExtensionResult from './ExtensionResult';
import {sourceCaption,type SourceCandidate} from './extensionSourceSelection';
import {requestJson,errorMessage} from './apiClient';

async function cardRecords(projectId:string,ids:string,signal:AbortSignal){
  const keys=ids?ids.split(','):[],rows:Analysis[]=[];
  for(let i=0;i<keys.length;i+=50){
    const path='/api/extension-host/analyses?project_id='+encodeURIComponent(projectId)+'&ids='+keys.slice(i,i+50).join(',');
    rows.push(...(await requestJson(path,undefined,undefined,{signal})).analyses);
  }
  return rows;
}

type Page='config'|'run'|'results';
type Props={rename:(name:string,remember:boolean)=>void;page:Page;viewedId?:string;go:(page:Page,id?:string)=>void;project:Project;node:Step;editable:boolean;update:(binding:AnalysisBinding,extension?:string)=>void};
export default function AnalysisCardWorkspace({project,node,editable,update,page,go,viewedId,rename}:Props){
  const binding=node.data.analysisBinding||{};
  const [sources,setSources]=useState<SourceCandidate[]>([]),[records,setRecords]=useState<Analysis[]>([]);
  const [error,setError]=useState(''),[loaded,setLoaded]=useState(false);
  const [revision,reload]=useState(0);
  const runIds=cardRunIds(binding).reverse();
  const resultId=page==='results'&&viewedId?viewedId:binding.resultId||runIds[0];
  const [limit,setLimit]=useState(20);
  const visibleIds=runIds.slice(0,limit);
  const byId=new Map(records.map(r=>[r.id,r]));
  const watchedId=visibleIds.find(id=>runningAnalysis(byId.get(id)?.state||''))||visibleIds.find(id=>byId.get(id)?.state==='UNKNOWN');
  const legacy=hasReportInput(project,node);
  const ids=[...new Set([resultId,...(page==='run'?visibleIds:[])].filter(Boolean))].sort().join(',');
  useEffect(()=>{
    const controller=new AbortController();
    const get=(path:string)=>requestJson('/api/extension-host/'+path,undefined,undefined,{signal:controller.signal});
    const q='?project_id='+encodeURIComponent(project.id);
    setError('');
    void Promise.all([page==='results'?Promise.resolve({attempts:[]}):get('sources'+q),cardRecords(project.id,ids,controller.signal)]).then(([s,r])=>{
      if(!controller.signal.aborted){setSources(s.attempts);setRecords(r);setLoaded(true);}
    }).catch(e=>{if(!controller.signal.aborted){setError(errorMessage(e));setLoaded(false);}});
    return ()=>controller.abort();
  },[project.id,revision,ids,page]);
  const calculations=analysisCalculationIds(project,node);
  const batchMember=memberOf(node);
  const choices=sources.filter(s=>{
    const owner=(s as SourceCandidate&{owner_node_id?:string}).owner_node_id;
    return s.state==='COMPLETED'&&(!calculations||calculations.has(owner||s.node_id||'')||!batchMember&&calculations.has(s.node_id||''));
  });
  const attempt=choices.find(s=>s.id===binding.attemptId);
  const result=records.find(r=>r.id===resultId&&runIds.includes(r.id));
  const visible=usePageVisible();
  const [pollError,setPollError]=useState('');
  const rendering=records.some(r=>r.presentation?.status==='GENERATING'||awaitingPresentation(r));
  const activeIds=records.filter(r=>runningAnalysis(r.state)||r.presentation?.status==='GENERATING'||awaitingPresentation(r)).map(r=>r.id).sort().join(',');
  useEffect(()=>{
    setPollError('');
    if(!activeIds||!visible||!loaded)return;
    const controller=new AbortController();
    const watched=new Set(activeIds.split(','));
    const stop=pollSerial(async()=>{
      const rows=await cardRecords(project.id,activeIds,controller.signal);
      if(controller.signal.aborted)return;
      setPollError('');
      const latest=new Map(rows.map(r=>[r.id,r]));
      setRecords(old=>old.flatMap(r=>watched.has(r.id)?latest.get(r.id)??[]:r));
    },e=>setPollError(errorMessage(e)),rendering?1000:4000);
    return ()=>{controller.abort();stop();};
  },[activeIds,rendering,visible,loaded,project.id,ids,revision]);
  return <section className="node-results analysis-card" data-navigation-scroll><article className="input-submit-card">
    <div className="handoff-heading"><NodeTitle label={node.data.label} readOnly={!editable} onRename={rename}/><button className="button" onClick={()=>reload(v=>v+1)}>刷新记录</button></div>
    {error&&<p role="alert">{error}</p>}{pollError&&<p role="status">进度暂不可用，将自动重试。{pollError}</p>}
    {!loaded&&!error&&<RecordPlaceholder layout={page==='results'?'summary':'list'} label="正在读取分析卡片"/>}
    {loaded&&<>
      {legacy&&page!=='results'&&<p className="handoff-warning" role="status">{legacyReportHint}</p>}
      {page==='config'&&!legacy&&<><label className="field">计算来源<select disabled={!editable} value={binding.attemptId||''} onChange={e=>update({...binding,attemptId:e.target.value||undefined,resultId:undefined},node.data.extensionId)}>
        <option value="">选择已完成的运行</option>
        {binding.attemptId&&!attempt&&<option value={binding.attemptId}>原运行不可用或与当前连线不符</option>}
        {choices.map(s=><option key={s.id} value={s.id}>{sourceCaption(s,true)}</option>)}</select></label>
      {!choices.length&&<p>当前来源范围内没有已完成的计算运行。</p>}
      </>}
      {page==='results'&&loaded&&resultId&&!result&&<p role="alert">原分析结果不可用，请检查分析回收区。</p>}
      {page==='results'&&!resultId&&<p>这张卡片还没有关联分析结果。</p>}
      {page==='results'&&result&&<><PinAnalysisContext.Provider value={undefined}><ExtensionResult key={result.id} allowCleanup={editable} record={result} onChanged={async()=>reload(v=>v+1)} onRefresh={editable?async()=>{const current=await requestJson('/api/extension-host/analyses/'+encodeURIComponent(result.id)+'/refresh',{});reload(v=>v+1);return current;}:undefined}/></PinAnalysisContext.Provider>
        </>}
      {page==='run'&&<><h3>此卡片的运行记录</h3>{!records.some(r=>visibleIds.includes(r.id))&&limit>=runIds.length&&<p>还没有运行记录。</p>}{visibleIds.map(id=>{
        const row=byId.get(id);
        return row?<div className="history-row action-row analysis-run-row" key={id}>
          {editable&&<DeleteRecord kind="analyses" id={id} state={row.state} label={analysisRunTitle(row)} onChanged={()=>reload(v=>v+1)}/>}
          <button className="button analysis-run-title" title={analysisRunTitle(row)} onClick={()=>go('results',id)}>{analysisRunTitle(row)} · {new Date(row.created_at).toLocaleString()} · {analysisLabel(row.state)}</button>
          <AnalysisStep record={row} watch={editable&&id===watchedId} onChanged={()=>reload(v=>v+1)}/>
          {editable&&<AnalysisNoteEditor record={row} onChanged={()=>reload(v=>v+1)}/>}
          {row.collection_state==='FAILED'&&<small>结果收集失败</small>}
          {row.presentation?.status==='GENERATING'&&<small>正在生成展示</small>}
          {row.presentation?.status==='FAILED'&&<small>展示生成失败</small>}
          {editable&&<AnalysisRemoteCleanup record={row} onChanged={()=>reload(v=>v+1)}/>}
          {editable&&!cleaned(row.remote_cleanup_state)&&['FAILED','UNKNOWN'].includes(row.state)&&<button className="button" onClick={()=>void requestJson('/api/extension-host/analyses/'+id+'/refresh',{}).then(()=>reload(v=>v+1)).catch(e=>setError(errorMessage(e)))}>核对原运行</button>}
          {row.state==='PAUSED'&&editable&&<button className="button" onClick={()=>void requestJson('/api/extension-host/analyses/'+id+'/resume',{}).then(()=>reload(v=>v+1)).catch(e=>setError(errorMessage(e)))}>继续暂停的分析</button>}</div>:null;
      })}{limit<runIds.length&&<button className="button" onClick={()=>setLimit(n=>n+20)}>更多记录</button>}</>}
      {page==='run'&&attempt&&<p>主计算来源 · {sourceCaption(attempt,true)}</p>}
      {page==='run'&&!legacy&&!attempt&&<p>请先到参数页选择可用的计算来源。</p>}
    </>}
  </article>
  {editable&&loaded&&page!=='results'&&!legacy&&attempt&&<ExtensionPanel page={page} cardRuns={records} title={page==='config'?'分析参数':'执行环境与审阅'} key={JSON.stringify([node.id,attempt.id,node.data.extensionId])} defaultNote={node.data.note} cardId={node.id} preset={node.data.analysisPreset} initialExtension={node.data.extensionId}
    onExtensionChange={id=>update({...binding,resultId:undefined},id)} onResult={r=>update({...binding,resultId:r.id},r.extension_id)}
    projectId={project.id} source={{kind:'attempt',attempt_id:attempt.id}}/>}
  {page==='config'&&<button className="button primary" onClick={()=>go('run')}>前往提交与监控</button>}
  </section>;
}
