import {useEffect,useRef,useState} from 'react';
import {errorMessage,readJson} from './apiClient';

type Props={projectId:string;kind:'batch';id:string};

export default function ManifestExport({projectId,id}:Props){
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState('');
 const active=useRef<AbortController|null>(null);
 useEffect(()=>()=>{active.current?.abort();},[]);
 const download=async()=>{
  if(active.current)return;
  const controller=new AbortController();active.current=controller;
  let expired=false;
  const timer=setTimeout(()=>{expired=true;controller.abort();},30_000);
  setBusy(true);setMessage('');setError('');
  try{
   const query=new URLSearchParams({project_id:projectId});
   const path=`/api/scans/${encodeURIComponent(id)}/manifest?${query}&format=zip`;
   const response=await fetch(path,{signal:controller.signal});
   if(response.status===404)throw new Error('当前后端尚未加载清单接口，请重启工作台后重试。');
   if(!response.ok)await readJson(response);
   const blob=await response.blob();
   if(controller.signal.aborted)return;
   const url=URL.createObjectURL(blob),link=document.createElement('a');
   link.href=url;link.download=`batch-manifest-${id}.zip`;
   document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),5000);
   setMessage('已生成清单包，含 batch.json、cases.csv 和字段说明。');
  }catch(caught){
   if(!controller.signal.aborted||expired)setError(expired?'清单生成超时，请重试。':errorMessage(caught));
  }finally{
   clearTimeout(timer);active.current=null;
   if(!controller.signal.aborted||expired)setBusy(false);
  }
 };
 return <div className="manifest-export"><button className="button" disabled={busy} onClick={()=>void download()}>{busy?'正在生成清单…':'导出数据清单'}</button>{message&&<p role="status">{message}</p>}{error&&<p role="alert">{error}</p>}</div>;
}
