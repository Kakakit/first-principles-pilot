import {useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {chainStepPhase} from './chainDispatch';
export type CanvasChain={id:string;state:string;awaiting_original?:Record<string,string>;steps:{node_id:string;state:string;parent_id?:string;label?:string;attempt_state?:string;waiting_kind?:string;waiting_reason?:string;blocker?:string}[]};
export default function CanvasChainProgress({run,projectId,onOpen,reload}:{run:CanvasChain;projectId:string;onOpen:(id:string)=>void;reload:()=>void}){
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 const done=run.steps.filter(s=>s.state==='DONE').length;
 const current=run.steps.find(s=>s.state==='BLOCKED')||run.steps.find(s=>!['PENDING','DONE'].includes(s.state))||run.steps.find(s=>s.state==='PENDING');
 if(!current)return null;
 const next=run.steps.find(s=>s.state==='PENDING'&&s.parent_id===current.node_id);
 async function pause(){setBusy(true);try{await requestJson('/api/chains/'+run.id+'/pause',{project_id:projectId});reload();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}}
 return <div className="canvas-chain-progress"><button className="text-button" onClick={()=>onOpen(current.node_id)}>计算链 {done}/{run.steps.length} · {current.label} · {run.state==='PAUSED'?'后续已暂停':chainStepPhase(current)}</button>
 <span>{current.blocker||current.waiting_reason||(next&&run.state==='ACTIVE'?current.label+' 通过检查后自动开始 '+next.label:'')}</span>
 {(run.state==='ACTIVE'||run.awaiting_original)&&<button className="text-button" disabled={busy} onClick={()=>void pause()}>暂停后续步骤</button>}{error&&<small role="alert">{error}</small>}</div>;
}
