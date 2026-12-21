import {useEffect,useRef,useState} from 'react';
import {CircleAlert,Terminal} from 'lucide-react';
import {errorMessage,requestJson} from './apiClient';

type Stage={state:string;message:string};
type Session={session:string;alias:string;temporary:boolean};
export function useSshAssistant(onReady:(alias:string,temporary:boolean)=>void){
 const [session,setSession]=useState<Session|null>(null),[stage,setStage]=useState<Stage|null>(null);
 const [launching,setLaunching]=useState(false);
 const ready=useRef(onReady);
 ready.current=onReady;
 async function start(payload:object){
  setLaunching(true);setStage({state:'opening',message:'正在打开系统终端…'});
  try{
   const result=await requestJson('/api/sites/first-login',payload);
   if(!result.session)throw new Error('请更新并重启工作台后重新打开登录助手。');
   setSession({...result,temporary:'reauth' in payload});
  }catch(e){setStage({state:'failed',message:errorMessage(e)});}
  finally{setLaunching(false);}
 }
 useEffect(()=>{
  if(!session)return;
  const controller=new AbortController();
  let timer:number;
  const started=Date.now();
  async function update(current:Session){
   try{
    const result:Stage=await requestJson('/api/sites/first-login/'+current.session,undefined,'GET',{signal:controller.signal});
    if(controller.signal.aborted)return;
    if(result.state==='ready'){
     setSession(null);setStage(null);ready.current(current.alias,current.temporary);return;
    }
    if(result.state==='opening'&&Date.now()-started>20000)throw new Error('未收到终端回应。请检查系统终端是否打开，关闭未启动的窗口后重试。');
    setStage(result);
    if(result.state==='failed'||result.state==='cancelled'){setSession(null);return;}
    timer=window.setTimeout(()=>void update(current),1500);
   }catch(e){
    if(!controller.signal.aborted){setSession(null);setStage({state:'failed',message:errorMessage(e)});}
   }
  }
  void update(session);
  return ()=>{controller.abort();clearTimeout(timer);};
 },[session]);
 const waiting=launching||!!session;
 const clear=()=>{setSession(null);setStage(null);};
 const feedback=stage&&<div className="ssh-progress" data-error={stage.state==='failed'} role={stage.state==='failed'?'alert':'status'}>
  {waiting?<Terminal size={18} aria-hidden/>:<CircleAlert size={18} aria-hidden/>}
  <div><strong>{waiting?'请切换到系统终端':stage.state==='cancelled'?'已取消':'连接尚未完成'}</strong>
   <p>{stage.message}</p>
   {session&&<><small>若已关掉终端，可停止等待后重试。停止等待不会关闭终端。</small>
    <button type="button" className="text-button" onClick={clear}>停止等待</button></>}
  </div>
 </div>;
 return {waiting,start,clear,feedback};
}
