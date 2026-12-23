import {useEffect, useRef, useState} from 'react';
import {FolderInput} from 'lucide-react';
import {errorMessage, requestJson} from './apiClient';
import type {Project,Step} from './model';
import type {ResultAttempt} from './resultWorkspace';

type Props={project:Project;node:Step;current?:ResultAttempt;onImported:(id:string)=>void};
export default function ExternalVasp({project,node,current,onImported}:Props){
 const dialog=useRef<HTMLDialogElement>(null);
 const [hosts,setHosts]=useState<string[]>([]);
 const [alias,setAlias]=useState(''),[path,setPath]=useState('');
 const [loading,setLoading]=useState(false);
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 const imported=current?.path_schema==='fpilot.external-vasp.v1';
 useEffect(()=>()=>dialog.current?.close(),[]);
 async function open(){
  setError('');
  setHosts([]);setLoading(true);
  setPath(imported?current.remote_path_absolute||'':'');
  dialog.current?.showModal();
  try{
   const server=await requestJson('/api/server');
   const choices:string[]=server.registered_profiles.map((p:{alias:string})=>p.alias);
   if(!choices.length)throw new Error('请先在服务器设置中登记主机。');
   setHosts(choices);
   setAlias(imported?current.config?.alias||'':server.config.alias);
  }catch(e){setError(errorMessage(e));}finally{setLoading(false);}
 }
 async function register(){
  if(busy||!path.trim()||!hosts.includes(alias))return;
  setError('');setBusy(true);
  try{
   const result=await requestJson('/api/external-vasp',{project,node_id:node.id,alias,path:path.trim()},'POST',{timeoutMs:210000});
   if(dialog.current?.open){
    dialog.current.close();
    onImported(result.id);
   }
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 }
 return <>
  <button className="text-button" onClick={()=>void open()}><FolderInput size={16}/>{imported?'重新核验或登记其他目录':'登记已有计算'}</button>
  <dialog ref={dialog} className="history-confirm external-vasp" aria-label="登记已有计算" onCancel={e=>{if(busy)e.preventDefault();}}>
   <form onSubmit={e=>{e.preventDefault();void register();}}>
    <h3>登记已有计算 · {node.data.label}</h3>
    <p>选择包含 INCAR、POSCAR 和 OUTCAR 的单个 VASP 目录。只读核验，删除节点或记录会保留服务器原文件。</p>
    <label>服务器<select value={alias} disabled={busy} onChange={e=>setAlias(e.target.value)}>
     {!hosts.includes(alias)&&<option value={alias}>{loading?'正在读取服务器…':'请选择服务器'}</option>}
     {hosts.map(host=><option key={host}>{host}</option>)}
    </select></label>
    <label>远端计算目录<input autoFocus disabled={busy} value={path} onChange={e=>setPath(e.target.value)} placeholder="/home/user/project/scf" maxLength={4096}/></label>
    <p className="summary-muted">自动生成本机核验记录。相同目录内容会打开已有记录，文件变化后会保留新旧版本。新计算仍需单独提交。</p>
    {error&&<p role="alert" className="summary-warning">{error}</p>}
    <div className="action-row">
     <button type="button" className="button" disabled={busy} onClick={()=>dialog.current?.close()}>取消</button>
     <button className="button primary" disabled={busy||!path.trim()||!hosts.includes(alias)}>{busy?'正在只读核验…':'登记并自动核验'}</button>
    </div>
   </form>
  </dialog>
 </>;
}
