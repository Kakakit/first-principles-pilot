import AnalysisComparisonPanes from "./AnalysisComparisonPanes";
import {useContext,useEffect,useState} from 'react';
import type {ReactNode} from 'react';
import {AnalysisTitles} from './analysisCards';
import {requestJson,errorMessage} from './apiClient';
import {readableSource,type Analysis} from './extensionModel';

type Choice={id:string;run_note?:string;name:string;created:string;sources:(string|null)[];summary:string};
type Props={primary:Analysis;render:(r:Analysis)=>ReactNode;close:()=>void};
export default function AnalysisComparison({primary,render,close}:Props){
 const titles=useContext(AnalysisTitles);
 const [choices,setChoices]=useState<Choice[]>([]),[peers,setPeers]=useState<Analysis[]>([]);
 const [selected,setSelected]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const project=primary.project_id!;
 useEffect(()=>{
  const controller=new AbortController();
  requestJson('/api/extension-host/comparison-choices?'+new URLSearchParams({project_id:project}),undefined,undefined,{signal:controller.signal})
   .then(data=>{if(!controller.signal.aborted)setChoices(data.choices);})
   .catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e));});
  return ()=>controller.abort();
 },[project]);
 const rows=[primary,...peers];
 const add=async()=>{
  if(!selected||busy)return;
  setBusy(true);setError('');
  try{
   const data=await requestJson('/api/extension-host/analyses?'+new URLSearchParams({project_id:project,ids:selected}));
   const record=data.analyses.find((r:Analysis)=>r.id===selected&&r.state==='COMPLETED');
   if(!record)throw Error('所选分析已不可用，请选择其他运行');
   setPeers(prev=>prev.some(r=>r.id===record.id)?prev:[...prev,record]);setSelected('');
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 };
 return <section className="analysis-comparison"><div className="action-row">
  <strong>同页对照</strong>
  <button type="button" className="text-button" onClick={close}>返回单份结果</button></div>
  <label className="field">同项目已完成的分析<select value={selected} onChange={e=>setSelected(e.target.value)}>
  <option value="">选择要对照的运行</option>{choices.filter(c=>!rows.some(r=>r.id===c.id)).map(c=><option key={c.id} value={c.id}>
   {c.run_note||titles[c.id]||c.name} · {c.sources.map(s=>readableSource(s||'')).join(' / ')} · {c.summary} · {new Date(c.created).toLocaleString()}
  </option>)}</select></label><button className="button" type="button" onClick={()=>void add()} disabled={!selected||busy}>{busy?'正在读取…':'加入对照'}</button>
  {error&&<p role="alert">{error}</p>}
  <AnalysisComparisonPanes count={rows.length}>{rows.map(r=><article key={r.id} className="analysis-comparison-pane">
  <header><strong>{r.run_note||titles[r.id]||r.manifest.name}</strong>{r.id!==primary.id&&<button type="button" className="text-button" onClick={()=>setPeers(prev=>prev.filter(p=>p.id!==r.id))}>移出对照</button>}
  <small>{r.sources.map(s=>readableSource(s.name)).join(' / ')} · {new Date(r.created_at).toLocaleString()}</small></header>
  {render(r)}</article>)}</AnalysisComparisonPanes></section>;
}
