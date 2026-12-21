import {useEffect,useRef,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {pollSerial} from './pollSerial';
import {runningAnalysis,type Analysis} from './extensionModel';
import {usePageVisible} from './usePageVisible';

export default function AnalysisStep({record,watch=true,onChanged}:{record:Analysis;watch?:boolean;onChanged?:()=>void|Promise<void>}){
 const {id,state,progress_detail,location,remote_dir,remote_cleanup_state}=record;
 const [observed,setObserved]=useState(''),[error,setError]=useState('');
 const host=useRef<HTMLDivElement>(null),changed=useRef(onChanged);
 changed.current=onChanged;
 const visible=usePageVisible();
 const follow=!!remote_dir&&['RUNNING','SUBMITTED','UNKNOWN','DISPATCHING'].includes(state);
 const staging=!remote_dir&&state==='DISPATCHING';
 useEffect(()=>{
   setObserved('');setError('');
   if(!visible||!watch||location==='local'||(!follow&&!staging)||['pending','running','waiting','unknown','deleted','already_missing'].includes(remote_cleanup_state||''))return;
   const controller=new AbortController();
   const read=async()=>{
     // Collapsed history rows must not create one SSH probe per old record.
     if(document.hidden||!host.current?.getClientRects().length)return;
     const path='/api/extension-host/analyses/'+id;
     const result=await requestJson(path+(follow?'/observe':'/progress'),follow?{}:undefined,undefined,{signal:controller.signal});
     if(controller.signal.aborted)return;
     setObserved(result.label||'');setError('');
     if(result.state&&result.state!==state)await changed.current?.();
   };
   const stop=pollSerial(read,e=>setError(errorMessage(e)),state==='UNKNOWN'?60000:follow?9000:20000,follow?1200:5000);
   return ()=>{controller.abort();stop();};
 },[id,state,watch,visible,location,follow,staging,remote_cleanup_state]);
 if(!runningAnalysis(state)&&state!=='UNKNOWN'&&!(state==='FAILED'&&progress_detail))return null;
 const label=record.collection_state==='RUNNING'?progress_detail:observed||progress_detail||({QUEUED:'等待分析开始',WAIT_RESOURCE:'等待可用资源',DISPATCHING:'准备运行目录'} as Record<string,string>)[state];
 return <div ref={host} className="analysis-step" role="status">{label&&<strong>最近步骤 · {label}</strong>}{error&&<p>进度读取失败 · {error}</p>}</div>;
}
