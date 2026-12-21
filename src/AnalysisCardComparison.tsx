import RecordPlaceholder from './RecordPlaceholder';
import AnalysisComparisonPanes from "./AnalysisComparisonPanes";
import {useEffect,useState} from 'react';
import {comparisonRuns,type CompletedAnalysis} from './analysisCards';
import {errorMessage,requestJson} from './apiClient';
import CompareResults from './CompareResults';
import {ResultContents} from './ExtensionResult';
import {readableSource,type Analysis} from './extensionModel';
import type {Project} from './model';

type Props={project:Project;ids:string[];open:(nodeId:string,runId?:string)=>void;back:()=>void};
const time=(date:string)=>new Date(date).toLocaleString();
const source=(run:CompletedAnalysis)=>run.sources.map(name=>readableSource(name||'')).filter(Boolean).join(' / ');

export default function AnalysisCardComparison({project,ids,open,back}:Props){
 const nodes=ids.flatMap(id=>project.nodes.find(n=>n.id===id)??[]);
 const cards=nodes.filter(n=>n.data.kind==='analysis');
 const calculations=nodes.filter(n=>n.data.kind!=='analysis'&&n.data.kind!=='structure');
 const [versions,setVersions]=useState<Record<string,string>>({});
 const [choices,setChoices]=useState<Map<string,CompletedAnalysis>|null>(null);
 const [records,setRecords]=useState<Map<string,Analysis>>(new Map());
 const [error,setError]=useState(''),[revision,setRevision]=useState(0);
 const [loading,setLoading]=useState(false);
 const projectId=project.id;
 useEffect(()=>{
  const controller=new AbortController();
  setError('');setChoices(null);setRecords(new Map());
  requestJson('/api/extension-host/comparison-choices?'+new URLSearchParams({project_id:projectId}),undefined,undefined,{signal:controller.signal})
   .then(({choices}:{choices:CompletedAnalysis[]})=>{
    if(!controller.signal.aborted)setChoices(new Map(choices.map(row=>[row.id,row])));
   }).catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e));});
  return ()=>controller.abort();
 },[projectId,revision]);

 const rows=cards.map(card=>{
  const {runs,current,preferred}=comparisonRuns(card,choices??new Map());
  const id=versions[card.id]??preferred;
  return {card,runs,current,selected:runs.find(r=>r.id===id)};
 });
 const selectedIds=[...new Set(rows.flatMap(row=>row.selected?[row.selected.id]:[]))].join(',');
 useEffect(()=>{
  if(!selectedIds){setLoading(false);return;}
  const controller=new AbortController();
  const {signal}=controller;
  setLoading(true);setError('');
  void (async()=>{
   const keys=selectedIds.split(',');
   const next=new Map<string,Analysis>();
   for(let i=0;i<keys.length;i+=50){
    const query=new URLSearchParams({project_id:projectId,ids:keys.slice(i,i+50).join(',')});
    const data=await requestJson('/api/extension-host/analyses?'+query,undefined,undefined,{signal});
    if(signal.aborted)return;
    for(const record of data.analyses as Analysis[]){
     if(record.project_id===projectId&&record.state==='COMPLETED')next.set(record.id,record);
    }
   }
   setRecords(next);
  })().catch(e=>{if(!signal.aborted)setError(errorMessage(e));}).finally(()=>{if(!signal.aborted)setLoading(false);});
  return ()=>controller.abort();
 },[selectedIds,projectId]);

 return <section className={'node-results analysis-card-compare'+(calculations.length?' mixed':'')} data-navigation-scroll>
  <div className="handoff-heading"><h2>分析结果对照 · {cards.length} 张卡片</h2>
   <div className="action-row"><button type="button" className="text-button" onClick={()=>setRevision(v=>v+1)}>刷新结果</button>
    <button type="button" className="button" onClick={back}>返回画布</button></div>
  </div>
  {error&&<p className="structure-error" role="alert">{error}</p>}
  {!choices&&!error&&<RecordPlaceholder layout="list" label="正在读取分析版本"/>}
  {choices&&<AnalysisComparisonPanes count={rows.length}>
   {rows.map(({card,runs,current,selected},index)=>{
    const record=selected&&records.get(selected.id);
    return <article key={card.id} className="analysis-comparison-pane">
     <header>
      <strong>{index+1} · {card.data.label}</strong>
      {runs.length>0&&<select aria-label={card.data.label+' 的分析版本'} value={selected?.id||''}
       onChange={e=>setVersions({...versions,[card.id]:e.target.value})}>
       {!selected&&<option value="" disabled>原选版本已不可用</option>}
       {runs.map(run=><option key={run.id} value={run.id}>{run.id===current?'当前 · ':''}{time(run.created)} · {run.run_note||run.summary||run.name}</option>)}
      </select>}
      <button className="text-button" type="button" onClick={()=>open(card.id,selected?.id)}>打开卡片</button>
      {selected&&<small>{selected.name} · {source(selected)||'未记录来源'}{current&&current!==selected.id&&
       <span className="analysis-history-note">{runs.some(r=>r.id===current)?'正在对照历史版本':'当前版本未完成或不可用，显示历史结果'}</span>}</small>}
     </header>
     {record?<ResultContents key={record.id} record={record}/>:<p role="status">{!runs.length?'这张卡片暂无可对照的已完成结果。':!selected?'请选择其他已完成版本。':loading?'正在读取结果…':'结果不可用，请刷新或选择其他版本。'}</p>}
    </article>;
   })}
  </AnalysisComparisonPanes>}
  {!!calculations.length&&<CompareResults project={project} comparisonNodes={calculations.map(n=>n.id).join(',')}/>}
 </section>;
}
