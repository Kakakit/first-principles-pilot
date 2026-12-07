import {useEffect,useState} from 'react';
import {errorMessage} from './apiClient';
import {loadProjectArtifacts,matchingArtifacts,type ArtifactRule,type ProjectArtifact} from './extensionProjectArtifact';
export function ReportSelect({rule,projectId,attempts,selected,select}:{rule:ArtifactRule;projectId:string;attempts:string[];selected:string;select:(id:string)=>void}){
 const [items,setItems]=useState<ProjectArtifact[]>([]),[error,setError]=useState('');
 useEffect(()=>{
   const controller=new AbortController();
   setItems([]);setError('');
   void loadProjectArtifacts(new URLSearchParams({project_id:projectId,producer:rule.producer,name:rule.path}).toString(),controller.signal)
     .then(rows=>{if(!controller.signal.aborted)setItems(rows);}).catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e));});
   return ()=>controller.abort();
 },[projectId,rule.producer,rule.path]);
 return <label className="field">{rule.title} · 冻结报告副本<select value={selected} onChange={e=>select(e.target.value)}><option value="">选择来源运行</option>
 {matchingArtifacts(rule,items,attempts).map(row=><option key={row.id} value={row.id}>{row.sources.map(s=>s.name).join(' / ')} · {new Date(row.created_at).toLocaleString()} · {rule.path}</option>)}</select>{error&&<span role="alert">{error}</span>}</label>;
}
