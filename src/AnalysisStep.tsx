import {useEffect,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {pollSerial} from './pollSerial';
import {runningAnalysis,type Analysis} from './extensionModel';

export default function AnalysisStep({record,watch=true}:{record:Analysis;watch?:boolean}){
 const {id,state,progress_detail}=record;
 const [observed,setObserved]=useState<{label:string;at:string}|null>(null);
 const [error,setError]=useState('');
 useEffect(()=>{
   let live=true;
   setObserved(null);setError('');
   if(!watch||!runningAnalysis(state)&&state!=='UNKNOWN')return;
   const read=async()=>{
     if(document.hidden)return;
     const result=await requestJson('/api/extension-host/analyses/'+id+'/progress');
     if(live){setObserved({label:result.label,at:new Date().toLocaleTimeString()});setError('');}
   };
   const stop=pollSerial(read,e=>{if(live)setError(errorMessage(e));},12000,0);
   return ()=>{live=false;stop();};
 },[id,state,watch]);
 if(state==='COMPLETED')return null;
 const label=observed?.label||progress_detail||({QUEUED:'等待分析开始',WAIT_RESOURCE:'等待可用资源',DISPATCHING:'准备运行目录'} as Record<string,string>)[state];
 return <div className="analysis-step" role="status">{label&&<strong>最近步骤 · {label}</strong>}{observed&&<small>　核对于 {observed.at}</small>}{error&&<p>进度读取失败 · {error}</p>}</div>;
}
