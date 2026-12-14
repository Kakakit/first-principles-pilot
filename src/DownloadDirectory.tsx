import {useEffect,useState} from 'react';
import {FolderOpen} from 'lucide-react';
import {ApiError,errorMessage,requestJson} from './apiClient';

const changed='fpilot:download-directory';
export function useDownloadDirectory(){
 const [directory,setDirectory]=useState('');
 const [error,setError]=useState('');
 const [attempt,setAttempt]=useState(0);
 useEffect(()=>{
  let revision=0;
  const load=async()=>{
   const ticket=++revision;
   try{
    const result=await requestJson('/api/file-transfers/directory');
    if(ticket===revision){setDirectory(result.directory);setError('');}
   }catch(cause){
    if(ticket!==revision)return;
    // Older services route GET /directory to the transfer ID handler.
    const outdated=cause instanceof ApiError&&(
     cause.status===404||cause.status===405||cause.status===400&&cause.message==='传输任务 ID 无效');
    setError(outdated?'本机服务尚未加载下载接口。请在工作台控制中心重启服务，再重新读取下载路径。':errorMessage(cause));
   }
  };
  const saved=(event:Event)=>{revision++;setDirectory((event as CustomEvent<string>).detail);setError('');};
  void load();
  window.addEventListener(changed,saved);
  window.addEventListener('focus',load);
  return ()=>{revision++;window.removeEventListener(changed,saved);window.removeEventListener('focus',load);};
 },[attempt]);
 return {directory,error,retry:()=>{setError('');setAttempt(n=>n+1);}};
}

export default function DownloadDirectory({directory}:{directory:string}){
 const [draft,setDraft]=useState<string|null>(null);
 const [error,setError]=useState('');
 const [busy,setBusy]=useState(false);
 async function save(browse:boolean){
  setBusy(true);setError('');
  try{
   const path=browse?(await requestJson('/api/file-transfers/choose-directory',{})).directory:draft;
   if(!path)return;
   const result=await requestJson('/api/workbench-settings',{download_directory:path},'PUT');
   if(!result.download_directory)throw new Error('请重启工作台以使用下载目录设置。');
   window.dispatchEvent(new CustomEvent(changed,{detail:result.download_directory}));
   setDraft(null);
  }catch(cause){setError(errorMessage(cause));}
  finally{setBusy(false);}
 }
 return <div className="download-directory">
  <button type="button" className="text-button" aria-expanded={draft!==null} disabled={busy}
    onClick={()=>{setDraft(draft===null?directory:null);setError('');}} title={directory}>
   <FolderOpen size={16}/>下载路径<span>{directory||'设置全局目录'}</span>
  </button>
  {draft!==null&&<div className="download-directory-edit">
   <input aria-label="全局下载路径" value={draft} disabled={busy} placeholder="输入本机文件夹绝对路径" onChange={e=>setDraft(e.target.value)}
    onKeyDown={event=>{if(event.key==='Enter'&&!event.nativeEvent.isComposing){event.preventDefault();if(draft.trim())void save(false);}if(event.key==='Escape')setDraft(null);}}/>
   <button type="button" className="button" disabled={busy} onClick={()=>void save(true)}>选择文件夹</button>
   <button type="button" className="button primary" disabled={busy||!draft.trim()} onClick={()=>void save(false)}>保存路径</button>
   <button type="button" className="text-button" disabled={busy} onClick={()=>setDraft(null)}>取消</button>
   <small>选择文件夹后自动应用到所有项目，也可以输入路径后保存。已排队的下载保留原目录。</small>
   {error&&<p className="structure-error" role="alert">{error}</p>}
  </div>}
 </div>;
}
