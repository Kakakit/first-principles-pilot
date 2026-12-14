import {useEffect,useRef,useState,type ReactNode} from 'react';
import {Download,Pause,Play} from 'lucide-react';
import {errorMessage} from './apiClient';
import {useProjectTransfers} from './useProjectTransfers';
import type {TransferJob} from './projectTransfers';
import {downloadFiles,fileKey,inlineTransfers,transferAction,transferSize,transferStatus,type ListedFile} from './fileTransferDisplay';
import TransferRing from './TransferRing';
import DownloadDirectory,{useDownloadDirectory} from './DownloadDirectory';
import './file-collection.css';

export type Artifact=ListedFile&{name:string;category:string;previewable:boolean};
export const categories:Record<string,string>={input:'输入',output:'日志与结果',checkpoint:'续算文件',evidence:'执行证据',other:'其他'};
type Props={files:Artifact[];projectId:string;attemptId:string;kind?:'attempt'|'analysis';previewBusy?:boolean;onPreview?:(path:string)=>void;onDelete?:(path:string)=>void;structure?:(path:string)=>ReactNode};
const active=(job?:TransferJob)=>job?.state==='RUNNING'||job?.state==='PENDING';

function FileProgress({job,file}:{job?:TransferJob;file:Artifact}){
 const name=file.name!==file.path&&file.name!==file.path.split('/').pop()?file.name+' · '+file.path:file.path;
 if(!job)return <>{name}</>;
 const location=job.output_path||job.download_dir;
 const saved=job.output_path?.split(/[\\/]/).pop();
 return <div className="file-transfer-summary" title={location}>
  <TransferRing job={job}/>
  <div>{name}
   <small>{transferStatus(job)}{job.state!=='COMPLETED'?' · '+transferSize(job.bytes_transferred)
    :saved&&saved!==file.path.split('/').pop()?' · '+saved:''}</small>
   {job.state==='FAILED'&&<small className="transfer-error" role="alert">{job.error}</small>}
  </div>
 </div>;
}

export default function RunFileTable({files,projectId,attemptId,kind='attempt',previewBusy,onPreview,onDelete,structure}:Props){
 const {jobs,refresh,error:statusError}=useProjectTransfers(projectId);
 const {directory,error:directoryError,retry:retryDirectory}=useDownloadDirectory();
 const [selected,setSelected]=useState<Set<string>>(new Set());
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const selectAll=useRef<HTMLInputElement>(null);
 const byPath=inlineTransfers(files,jobs,attemptId,kind);
 const hiddenJobs=jobs.filter(job=>job.producer_id===attemptId&&job.producer_kind===kind&&
  byPath.get(job.name)!==job&&(active(job)||job.state==='FAILED')&&(job.download_dir||job.reference));
 const available=files.filter(f=>!active(byPath.get(f.path)));
 const chosen=available.filter(f=>selected.has(fileKey(f)));
 const all=available.length>0&&chosen.length===available.length;
 useEffect(()=>{
  if(selectAll.current)selectAll.current.indeterminate=chosen.length>0&&!all;
 },[chosen.length,all]);
 // Never include a hidden file or a refreshed version in the next batch.
 useEffect(()=>{
  setSelected(old=>{
   if(!old.size)return old;
   const visible=new Set(files.map(fileKey));
   const next=new Set([...old].filter(key=>visible.has(key)));
   return next.size===old.size?old:next;
  });
 },[files]);
 const check=(file:Artifact,checked:boolean)=>setSelected(old=>{
  const next=new Set(old);
  if(checked)next.add(fileKey(file));else next.delete(fileKey(file));
  return next;
 });
 async function perform(action:()=>Promise<void>,completed:Artifact[]=[]){
  setBusy(true);setError('');
  try{
   await action();
   setSelected(old=>{const next=new Set(old);for(const f of completed)next.delete(fileKey(f));return next;});
  }catch(cause){setError(errorMessage(cause));}
  finally{await refresh();setBusy(false);}
 }
 const start=(items:Artifact[])=>perform(()=>downloadFiles(projectId,kind,attemptId,items,directory),items);
 return <>
  <div className="file-download-bar">
   <DownloadDirectory directory={directory}/>
   <div className="file-select-actions">
    <button type="button" className="text-button" disabled={busy||all||!available.length} onClick={()=>setSelected(new Set(available.map(fileKey)))}>全选</button>
    <button type="button" className="text-button" disabled={busy||!chosen.length} onClick={()=>setSelected(new Set())}>清空</button>
    {chosen.length>0&&<button type="button" className="button primary" disabled={busy||!directory} onClick={()=>void start(chosen)}>
     <Download size={15}/>{chosen.length>1?'批量下载':'下载所选'} · {chosen.length}
    </button>}
   </div>
  </div>
  {directoryError&&<p role="alert" className="structure-error">{directoryError} <button type="button" className="text-button" onClick={retryDirectory}>重新读取下载路径</button></p>}
  {(error||statusError)&&<p role="alert" className="structure-error">{error||statusError}</p>}
  {hiddenJobs.length>0&&<details className="other-downloads">
   <summary>列表外的下载 · {hiddenJobs.length}</summary>
   {hiddenJobs.map(job=><div key={job.id}>
    <TransferRing job={job}/><span>{job.name} · {transferStatus(job)} {job.error}</span>
    <button type="button" className="text-button" disabled={busy} onClick={()=>void perform(()=>transferAction(job.id,'cancel'))}>{active(job)?'暂停':'取消'}</button>
   </div>)}
  </details>}
  <div className="atoms-scroll" data-visit-scroll="result-files"><table className="download-table">
   <thead><tr>
    <th><input ref={selectAll} type="checkbox" aria-label="全选当前可下载文件" checked={all} disabled={busy||!available.length}
     onChange={e=>setSelected(new Set(e.target.checked?available.map(fileKey):[]))}/></th>
    <th>类别</th><th>文件</th><th>大小</th><th>修改时间</th><th>操作</th>
   </tr></thead>
   <tbody>{files.map(file=>{
    const job=byPath.get(file.path);
    const running=active(job);
    const resume=(job?.state==='CANCELLED'||job?.state==='FAILED')&&job.download_dir===directory;
    const checked=!running&&selected.has(fileKey(file));
    return <tr key={file.path} data-selected={checked||undefined}>
     <td><input type="checkbox" aria-label={'选择文件 · '+file.path} checked={checked} disabled={busy||running} onChange={e=>check(file,e.target.checked)}/></td>
     <td>{categories[file.category]||file.category}</td>
     <td><FileProgress file={file} job={job}/></td><td>{transferSize(file.size_bytes)}</td>
     <td>{file.modified_at?new Date(file.modified_at).toLocaleString():'时间未记录'}</td>
     <td><div className="artifact-actions">
      {structure?.(file.path)}
      {file.previewable&&onPreview&&<button className="text-button" disabled={previewBusy} onClick={()=>onPreview(file.path)}>预览</button>}
      {job&&(running||resume)
       ?<button type="button" className="text-button" disabled={busy} aria-label={(running?'暂停下载':'继续下载')+' · '+file.path}
         onClick={()=>void perform(()=>transferAction(job.id,running?'cancel':'retry'),[file])}>
         {running?<><Pause size={14}/>暂停</>:<><Play size={14}/>继续</>}
        </button>
       :<button type="button" className="text-button" disabled={busy||!directory} title={'下载到 '+directory}
         aria-label={'下载 · '+file.path} onClick={()=>void start([file])}><Download size={14}/>下载</button>}
      {job?.state==='FAILED'&&<button type="button" className="text-button" disabled={busy}
       onClick={()=>void perform(()=>transferAction(job.id,'cancel'))}>取消</button>}
      {onDelete&&<button className="button danger" disabled={running} aria-label={'删除远端文件 · '+file.path} onClick={()=>onDelete(file.path)}>删除</button>}
     </div></td>
    </tr>;
   })}</tbody>
  </table></div>
 </>;
}
