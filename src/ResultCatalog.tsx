import RecordPlaceholder from './RecordPlaceholder';
import {useEffect,useRef,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import AnalysisDatasets from './AnalysisDatasets';
import ExtensionResult from './ExtensionResult';
import AnalysisDatasetRegister from './AnalysisDatasetRegister';
import CatalogFiles from './FileCollection';
import HistoryList from './HistoryList';
import {DeleteRecord} from './RecordCleanup';
import {runningAnalysis,type Analysis} from './extensionModel';
import {pollSerial} from './pollSerial';
import './file-collection.css';

type Row={key:string;kind:string;source_id:string;project_id?:string;project_name:string;title:string;type:string;created_at:string;state:string;recycle_kind:string;href?:string;focus?:string;producer_kind?:'attempt'|'analysis';analysis_id?:string;error?:string;files?:Array<{name:string;href:string}>};
export default function ResultCatalog({projectId,focusId='',onFocus}:{projectId:string;focusId?:string;onFocus?:(id:string)=>void}){
 const [rows,setRows]=useState<Row[]>([]),[owner,setOwner]=useState(projectId),[type,setType]=useState(''),[query,setQuery]=useState(''),[selected,setSelected]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(true),[analysis,setAnalysis]=useState<Analysis|null>(null);
 const ticket=useRef(0),appliedFocus=useRef('');
 const load=async()=>{const request=++ticket.current;setBusy(true);setError('');try{const result=await requestJson('/api/result-catalog');if(request===ticket.current){setRows(result.records);setError('');}}catch(cause){if(request===ticket.current)setError(errorMessage(cause));}finally{if(request===ticket.current)setBusy(false);}};
 useEffect(()=>{void load();const change=()=>void load();window.addEventListener('fpilot:history-changed',change);return()=>{ticket.current++;window.removeEventListener('fpilot:history-changed',change);};},[]);
 useEffect(()=>{setOwner(projectId);setType('');setQuery('');setSelected('');},[projectId]);
 useEffect(()=>{if(!focusId||appliedFocus.current===focusId)return;const row=rows.find(row=>row.focus===focusId);if(row){appliedFocus.current=focusId;setOwner('');setType('');setQuery('');setSelected(row.key);}},[focusId,rows]);
 const visible=rows.filter(row=>(!owner||row.project_id===owner)&&(!type||row.type===type)&&[row.title,row.project_name,row.type].join(' ').toLocaleLowerCase().includes(query.toLocaleLowerCase()));
 const chosen=visible.find(row=>row.key===selected);
 const open=(row:Row)=>{setSelected(row.key);if(row.focus&&onFocus){appliedFocus.current=row.focus;onFocus(row.focus);}};
 const activeId=chosen?.analysis_id;
 const [revision,reload]=useState(0);
 useEffect(()=>{
  if(!activeId){setAnalysis(null);return;}
  let live=true;
  const stop=pollSerial(async()=>{
   const value:Analysis=await requestJson('/api/extension-host/analyses/'+activeId);
   if(!live)return;
   setAnalysis(value);
   if(!runningAnalysis(value.state)&&value.state!=='UNKNOWN'&&value.presentation?.status!=='GENERATING'){
    live=false;stop();
   }
  },cause=>{if(live)setError(errorMessage(cause));},2500,0);
  return ()=>{live=false;stop();};
 },[activeId,revision]);
 return <section className="result-catalog"><div className="handoff-heading"><div><h2>结果目录</h2><p>计算、分析、保存图表和独立副本统一列出。完成分析会自动出现。</p></div><button className="button" disabled={busy} onClick={()=>{reload(v=>v+1);void load();}}>{busy?'正在读取…':'刷新结果目录'}</button></div><div className="filter-bar"><label>项目范围<select aria-label="结果目录项目范围" value={owner} onChange={e=>setOwner(e.target.value)}><option value="">全部项目</option>{!rows.some(row=>row.project_id===projectId)&&<option value={projectId}>当前项目</option>}{[...new Map(rows.filter(r=>r.project_id).map(r=>[r.project_id,r.project_name])).entries()].map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label><label>结果类型<select value={type} onChange={e=>setType(e.target.value)}><option value="">全部类型</option>{[...new Set(rows.map(row=>row.type))].map(name=><option key={name}>{name}</option>)}</select></label><label>搜索结果<input value={query} onChange={e=>setQuery(e.target.value)} placeholder="名称、项目、类型"/></label><span>{(busy||error)&&!rows.length?'—':visible.length+' 条'}</span></div>{error&&<p className="structure-error" role="alert">{error}</p>}{busy&&!rows.length&&!error&&<RecordPlaceholder layout="list" label="正在读取结果目录"/>}<HistoryList rows={visible.map(row=>({...row,id:row.key}))} context={[owner,type,query].join(':')} render={row=><article key={row.key} className="result-catalog-entry history-row"><button className="button catalog-open" onClick={()=>open(row)} aria-pressed={selected===row.key}><strong>{row.title}</strong><small>{row.project_name} · {row.type} · {row.created_at?new Date(row.created_at).toLocaleString():''}</small></button><span>{row.state==='COMPLETED'?'已完成':row.state==='FAILED'?'需要处理':row.state}</span>{row.href&&<a className="button" href={row.href}>打开原结果</a>}<DeleteRecord kind={row.recycle_kind} id={row.source_id} label={row.title} onChanged={load}/></article>}/>{!visible.length&&!busy&&!error&&<p>当前范围暂无结果。</p>}{chosen&&<section className="workspace-card">{!chosen.focus&&!activeId&&<h3>{chosen.title}</h3>}{chosen.kind==='attempt'&&<AnalysisDatasetRegister kind="attempt" sourceId={chosen.source_id} state={chosen.state} onRegistered={load}/ >}{!activeId&&chosen.error&&<p role="status">{chosen.error}</p>}{chosen.focus&&!activeId?<AnalysisDatasets key={chosen.key} projectId={chosen.project_id||projectId} focusId={chosen.focus} embedded/>:activeId?analysis?.id===activeId?<ExtensionResult key={activeId} record={analysis} onRefresh={async()=>{const updated=await requestJson('/api/extension-host/analyses/'+analysis.id+'/refresh',{});setAnalysis(updated);await load();return updated;}} onChanged={async()=>{reload(v=>v+1);await load();}}/>:!error&&<RecordPlaceholder label="正在读取分析结果"/>:chosen.producer_kind&&chosen.project_id?<CatalogFiles key={chosen.key} projectId={chosen.project_id} kind={chosen.producer_kind} id={chosen.source_id}/>:null}{chosen.files?.map(file=><a className="button" key={file.name} href={file.href} download>{file.name}</a>)}</section>}</section>;
}
