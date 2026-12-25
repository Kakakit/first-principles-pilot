import {useEffect,useState} from 'react';
import {Check,ArrowRight,Server,FolderOpen,FileCode2,Library} from 'lucide-react';
import {ApiError,errorMessage,requestJson} from './apiClient';
import type {ScriptRecord} from './scriptChoices';
import type {RegisteredProfile,ServerConfig} from './executionUi';
import type {WorkbenchSettings} from './submissionDefaults';
import {setupItems,type SetupStep,type Verification} from './setupProgress';
import './setup-checklist.css';

const instructions:Record<SetupStep,string>={
 connection:'验证所选服务器的 SSH 连接',
 directory:'确认下方路径，保存为新项目默认目录',
 scripts:'导入并设为默认，或选中已有脚本后保存默认值',
 potcar:'填写本机赝势库目录，点击「保存目录并索引」'
};
const icons={connection:Server,directory:FolderOpen,scripts:FileCode2,potcar:Library};
const key=(workspace:string,alias:string)=>JSON.stringify(['fpilot.setup.v1',workspace,alias]);
export function checkedHost(workspace:string,alias:string):Verification|undefined{
 try{return JSON.parse(localStorage.getItem(key(workspace,alias))||'null')||undefined;}catch{return undefined;}
}
export function forgetCheck(workspace:string,alias:string){
 try{localStorage.removeItem(key(workspace,alias));}catch{/* Storage may be disabled. */}
}
export function rememberCheck(workspace:string,proof:Verification){
 try{localStorage.setItem(key(workspace,proof.alias),JSON.stringify(proof));}catch{/* Session state remains usable. */}
}

export function useSetupData(active:boolean){
 const [scripts,setScripts]=useState<ScriptRecord[]>([]),[count,setCount]=useState(0);
 const [revision,reload]=useState(0),[loading,setLoading]=useState(true);
 const [scriptError,setScriptError]=useState(''),[libraryError,setLibraryError]=useState('');
 useEffect(()=>{
  if(!active)return;
  const controller=new AbortController(),signal=controller.signal;
  let sequence=0,indexed=false;
  setLoading(true);
  const readScripts=async()=>{
   const id=++sequence;
   try{
    const rows=await requestJson('/api/job-templates',undefined,'GET',{signal});
    if(!signal.aborted&&id===sequence){setScripts(rows);setScriptError('');}
   }catch(e){if(!signal.aborted&&id===sequence){setScripts([]);setScriptError(errorMessage(e));}}
  };
  const readLibrary=async()=>{
   try{
    const data=await requestJson('/api/potcar-library',undefined,'GET',{signal,timeoutMs:0});
    if(!signal.aborted&&!indexed){setCount(data.entries.length);setLibraryError('');}
   }catch(e){
    if(!signal.aborted&&!indexed){
     setCount(0);setLibraryError(e instanceof ApiError&&e.status===422&&e.message.includes('请配置存在')?'':errorMessage(e));
    }
   }
  };
  const updateIndex=(event:Event)=>{indexed=true;setLibraryError('');setCount((event as CustomEvent<number>).detail);};
  window.addEventListener('fpilot:potcar-indexed',updateIndex);
  window.addEventListener('fpilot:settings-changed',readScripts);
  void Promise.all([readScripts(),readLibrary()]).then(()=>{if(!signal.aborted)setLoading(false);});
  return ()=>{controller.abort();window.removeEventListener('fpilot:potcar-indexed',updateIndex);window.removeEventListener('fpilot:settings-changed',readScripts);};
 },[active,revision]);
 return {scripts,count,loading,error:scriptError||libraryError,retry:()=>reload(n=>n+1)};
}
type Props={data:ReturnType<typeof useSetupData>;profiles:RegisteredProfile[];alias?:string;base:ServerConfig;settings:WorkbenchSettings;proof?:Verification;
 current?:string;select:(alias:string)=>void;go:(step?:SetupStep)=>void;finish:()=>void;skip:()=>void;busy:boolean};
export default function SetupChecklist({data,profiles,alias,base,settings,proof,current,select,go,finish,skip,busy}:Props){
 const {scripts,count,loading,error,retry}=data;
 const profile=profiles.find(p=>p.alias===alias);
 const items=setupItems(profile,base,settings,proof,scripts,count);
 const next=items.find(item=>!item.done),done=items.filter(item=>item.done).length;
 const action=next?<button className="button primary" disabled={busy||loading} onClick={()=>go(next.id)}>{next.action} <ArrowRight size={16}/></button>:
  <button className="button primary" disabled={busy||loading||!!error} onClick={finish}>新建项目 <ArrowRight size={16}/></button>;
 const feedback=error&&<div role="alert">{error} <button className="text-button" onClick={retry}>重新读取</button></div>;
 if(current)return <div className="setup-next">
  <button className="text-button" onClick={()=>go()} disabled={busy}>‹ 配置清单 · {done}/4</button>
  {feedback||<span role="status">{loading?'正在检查配置…':next?next.id===current?instructions[next.id]:'下一步 · '+next.name:'基础配置已完成'}</span>}
  {!error&&next?.id!==current&&action}
 </div>;
 return <section className="setup-list" aria-label="首次使用配置清单">
  <div className="setup-intro"><span>First Principles Pilot</span><h2>{!loading&&!error&&!next?'基础配置已完成':'准备第一次 VASP 计算'}</h2>
  <p>建议先设置服务器和默认计算目录，再新建项目。也可以先创建项目，稍后继续配置。</p></div>
  {profiles.length>0&&<label>计算服务器 <select value={profile?.alias||''} onChange={e=>select(e.target.value)}>
   {!profile&&<option value="" disabled>选择已登记的服务器</option>}
   {profiles.map(p=><option key={p.alias} value={p.alias}>{p.alias}</option>)}</select></label>}
  <div className="setup-progress"><progress aria-label="基础配置进度" value={done} max={4}/><strong>{loading?'检查中':done+' / 4'}</strong></div>
  {feedback}
  {items.map((item,index)=>{
   const Icon=item.done?Check:icons[item.id];
   const needsHost=!profile&&(item.id==='directory'||item.id==='scripts');
   return <div key={item.id} className="setup-row" data-state={item.done?'done':item===next?'next':'later'}>
    <span className="setup-icon"><Icon size={20}/></span>
    <div><strong>{index+1} · {item.name}</strong><p>{item.detail}</p></div>
    <button className={item===next?'button primary':'text-button'} disabled={busy} onClick={()=>go(needsHost?'connection':item.id)}>
     {item.done?'查看设置':needsHost?'先添加服务器':item.action}</button>
   </div>;
  })}
  <div className="setup-footer"><button className="text-button" onClick={skip}>{next?'暂时跳过':'返回工作区'}</button>
   {next?<><button className="text-button" disabled={loading} onClick={retry}>重新检查</button>
    <button className="button" disabled={busy||loading} onClick={finish}>新建项目</button></>:action}</div>
  <p>这里只检查基础配置。实际提交前还会核对结构所需的赝势、输入文件和计算资源。</p>
 </section>;
}
