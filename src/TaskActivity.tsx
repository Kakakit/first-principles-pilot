import RecordPlaceholder from './RecordPlaceholder';
import {calculationKind} from './scanNodes';
import {useEffect,useState} from 'react';
import {Bell} from 'lucide-react';
import {requestJson,errorMessage} from './apiClient';
import type {TaskDestination} from './taskNavigation';
import type {Project} from './model';

type EventRow={id:string;at:string;project_id:string;node_id:string;attempt_id?:string;chain_id?:string;
 title:string;detail:string;results?:{node:string;attempt:string;label:string}[];action:string};
export default function TaskActivity({projects,navigate}:{projects:Project[];navigate:(target:TaskDestination)=>void}){
 const [open,setOpen]=useState(false),[rows,setRows]=useState<EventRow[]>([]),[error,setError]=useState(''),[loaded,setLoaded]=useState(false);
 useEffect(()=>{
  if(!open)return;
  let active=true,timer:ReturnType<typeof setTimeout>;
  async function read(){try{const events=await requestJson('/api/task-activity');if(active){setRows(events);setLoaded(true);setError('');}}
   catch(e){if(active)setError(errorMessage(e));}finally{if(active)timer=setTimeout(read,10000);}}
  void read();return()=>{active=false;clearTimeout(timer);};
 },[open]);
 return <div className="activity-anchor" onKeyDown={e=>{if(e.key==='Escape')setOpen(false);}}>
 <button className="appearance-shortcut" aria-expanded={open} onClick={()=>setOpen(!open)}><Bell size={15}/>最近动态</button>
 {open&&<section className="activity-popover" aria-label="最近动态"><div className="server-detail-heading"><strong>最近动态</strong><button className="text-button" onClick={()=>setOpen(false)}>关闭</button></div>
 {error&&<p role="alert">{error}</p>}{!error&&!rows.length&&(loaded?<p>暂无任务动态</p>:<RecordPlaceholder layout="list" label="正在读取任务动态"/>)}
 {rows.map(row=>{const project=projects.find(p=>p.id===row.project_id),node=project?.nodes.find(n=>n.id===row.node_id);
 const dos=!!project&&calculationKind(node,project)==='dos'&&row.action==='查看结果';
 const chain=!!row.chain_id&&row.action==='查看计算链',result=['查看结果','查看收敛摘要'].includes(row.action);
 return <article key={row.id}><strong>{row.title}</strong><small>{[project?.name,node?.data.label,new Date(row.at).toLocaleString()].filter(Boolean).join(' · ')}</small>
 <p>{row.detail}</p><button className="text-button" disabled={!project||!node} onClick={()=>{setOpen(false);navigate({page:result?'results':'run',subpage:dos?'post':undefined,projectId:row.project_id,nodeId:row.node_id,attemptId:chain?'':row.attempt_id||'',runScope:chain?'chain':'node',chainId:chain?row.chain_id:undefined});}}>{dos?"查看 DOS":row.action}</button>{row.results?.map(r=><button className="text-button" key={r.attempt} disabled={!project?.nodes.some(n=>n.id===r.node)} onClick={()=>{setOpen(false);navigate({page:"results",subpage:project&&calculationKind(project.nodes.find(n=>n.id===r.node),project)==="dos"?"post":undefined,projectId:row.project_id,nodeId:r.node,attemptId:r.attempt,runScope:"node"});}}>查看 {r.label} 结果</button>)}</article>;})}</section>}</div>;
}
