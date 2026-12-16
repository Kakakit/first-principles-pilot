import {useEffect,useRef,useState} from 'react';
import {errorMessage,requestJson} from './apiClient';
import {assetState,cleanupRisk,type RemoteAsset} from './LifecycleDialog';
import type {Analysis} from './extensionModel';
import {pollSerial} from './pollSerial';

type Plan=RemoteAsset&{remote_only:string[];incomplete:boolean};
export const cleaned=(state?:string)=>state==='deleted'||state==='already_missing';
const pending=(state?:string)=>state==='pending'||state==='running';
export default function AnalysisRemoteCleanup({record,onChanged}:{record:Analysis;onChanged?:()=>void|Promise<void>}){
 const dialog=useRef<HTMLDialogElement>(null);
 const [plan,setPlan]=useState<Plan>(),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [receipt,setReceipt]=useState<RemoteAsset>();
 const url='/api/extension-host/analyses/'+record.id+'/remote-cleanup';
 const state=receipt?.state||record.remote_cleanup_state;
 const read=():Promise<Plan>=>requestJson(url+(record.project_id?'?project_id='+encodeURIComponent(record.project_id):''));
 const notify=useRef(onChanged);
 notify.current=onChanged;
 useEffect(()=>{
  if(!pending(state))return;
  let live=true;
  const stop=pollSerial(async()=>{
   const next=await read();
   if(!live)return;
   setReceipt(next);setError('');
   if(!pending(next.state))await notify.current?.();
  },e=>setError(errorMessage(e)),2200);
  return ()=>{live=false;stop();};
 },[record.id,state]);
 if(record.location==='local'||!(record.remote_dir||record.remote_dir_planned))return null;
 if(cleaned(state))return <small>远端分析目录已清理 · 本机记录保留</small>;
 async function preview(){
  setError('');setBusy(true);setPlan(undefined);
  dialog.current?.showModal();
  try{const value=await read();setPlan(value);}
  catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 }
 async function confirm(){
  if(!plan||busy)return;
  setBusy(true);setError('');
  try{
   const response=await requestJson(url,{project_id:record.project_id,id:plan.id,remote_only:plan.remote_only,incomplete:plan.incomplete});
   setReceipt(response.assets[0]);dialog.current?.close();setPlan(undefined);
   await onChanged?.();
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 }
 const blocked=plan&&(plan.blocked||plan.recovery_required&&'请到回收站的远端文件中核对原操作。'||
   !['retained','blocked','failed'].includes(plan.state)&&assetState[plan.state]);
 return <div className="analysis-cleanup">
  {state&&state!=='retained'&&<small role="status">远端目录 · {assetState[state]} {receipt?.error}</small>}
  {!pending(state)&&<button type="button" className="text-button cleanup-permanent" onClick={()=>void preview()}>删除远端目录</button>}
  {error&&!dialog.current?.open&&<p role="alert">{error}</p>}
  <dialog ref={dialog} className="history-confirm lifecycle-dialog" onCancel={e=>{if(busy&&plan)e.preventDefault();}} aria-label="删除远端分析目录">
   <h3>删除本次分析的远端目录？</h3>
   {busy&&!plan&&<p>正在核对目录和本机副本…</p>}
   {error&&<p role="alert">{error}</p>}
   {plan&&<><strong>{plan.alias} · {plan.label}</strong><code style={{display:'block',overflowWrap:'anywhere'}}>{plan.path}</code>
    <p>整个目录及其中的文件将永久删除。保留本机运行记录、已回传的结果和上游计算目录。</p>
    <p className="handoff-warning">运行状态 · {plan.owner_state||record.state}。{cleanupRisk}</p>
    {plan.incomplete&&<p className="handoff-warning">结果尚未收齐，清理后无法继续回收原结果。</p>}
    {!!plan.remote_only.length&&<div className="handoff-warning">以下文件没有完整的本机副本，请先下载。{plan.remote_only.map(name=><div key={name}>{name}</div>)}</div>}
    {blocked&&<p role="alert">{blocked}</p>}</>}
   <div className="action-row"><button autoFocus className="button" disabled={busy&&!!plan} onClick={()=>dialog.current?.close()}>取消</button>
    <button className="button danger" disabled={!plan||busy||!!blocked} onClick={()=>void confirm()}>确认永久删除远端目录</button></div>
  </dialog>
 </div>;
}
