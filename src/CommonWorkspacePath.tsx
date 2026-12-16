import {useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {useSettingsDraft} from './useSubmissionDraft';

type Props={initialRoot?:string;alias:string;checkedRoot?:string;suggestion?:string;onSaved:(root:string)=>void;onFailed?:()=>void;onVerified?:(root?:string)=>void;onBusy?:(busy:boolean)=>void};
export default function CommonWorkspacePath({initialRoot,onSaved,alias,checkedRoot,suggestion,onFailed,onVerified,onBusy}:Props){
 const savedRoot=initialRoot||suggestion||'$HOME/fpilot';
 const [draft,setDraft]=useSettingsDraft<string|null>('new-project-root:'+ (alias||''),null);
 const [message,setMessage]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const root=draft??savedRoot;
 const confirmed=!!root&&root===checkedRoot;
 async function save(){
  setBusy(true);onBusy?.(true);setMessage('');setError('');
  try{
   if(!confirmed){
    const check=await requestJson('/api/sites/test-connection',{alias,remote_workspace_root:root,fresh:false}).catch(e=>{onFailed?.();throw e;});
    if(!check.connected||!check.workspace?.ready){
     if(check.connected)onVerified?.();else onFailed?.();
     throw new Error(check.workspace?.note||'请检查服务器连接和目录写入权限');
    }
   }
   const saved=await requestJson('/api/workbench-settings',{workspace_root:root},'PUT');
   onSaved(saved.workspace_root);onVerified?.(saved.workspace_root);setDraft(null);
   window.dispatchEvent(new Event('fpilot:settings-changed'));
   setMessage(alias+' 目录检查通过。'+'已保存为新项目默认目录，已有项目不变。');
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);onBusy?.(false);}
 }
 return <section id="setup-directory" className="input-submit-card"><h3>2 · 新项目默认计算目录</h3>
  <label>远端工作区根目录<input disabled={busy} value={root} onChange={e=>{setDraft(e.target.value);setMessage('');setError('');}} placeholder="/scratch/my-projects"/></label>
  <p>所有服务器上的新项目共用此默认值。填写英文绝对路径或 $HOME 下的英文目录。已有项目请在「项目属性」中修改。</p>
  {suggestion&&suggestion!==root&&<button className="text-button" onClick={()=>{setDraft(suggestion);setError('');setMessage('');}} disabled={busy}>使用 {alias} 登记目录 · {suggestion}</button>}
  {root&&<p>示例路径　<code>{root.replace(/\/+$/,'')}/FeCr2O4</code></p>}
  <div className="action-row"><button className="button primary" disabled={busy||!root.trim()} onClick={()=>void save()}>{busy?'正在检查并保存…':confirmed?'已验证，保存为默认目录':'在 '+alias+' 检查并保存'}</button>
   {draft!==null&&<button className="text-button" disabled={busy} onClick={()=>{setDraft(null);setError('');}}>放弃修改</button>}</div>
  {message&&<p role="status">{message}</p>}{error&&<p role="alert">{error}</p>}
 </section>;
}
