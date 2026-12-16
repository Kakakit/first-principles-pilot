import {useRef,useState} from 'react';
import {errorMessage,requestJson} from './apiClient';
import type {Analysis} from './extensionModel';

export default function AnalysisNoteEditor({record,onChanged}:{record:Analysis;onChanged?:()=>void|Promise<void>}){
 const dialog=useRef<HTMLDialogElement>(null);
 const [draft,setDraft]=useState(''),[previous,setPrevious]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 if(!['FAILED','COMPLETED','NOT_APPLICABLE'].includes(record.state))return null;
 const open=()=>{
  setDraft(record.run_note||'');setPrevious(record.run_note||'');setError('');
  dialog.current?.showModal();
 };
 const save=async()=>{
  setBusy(true);setError('');
  try{
   await requestJson('/api/extension-host/analyses/'+record.id+'/note',
    {project_id:record.project_id,run_note:draft,previous},'PUT');
   dialog.current?.close();
   await onChanged?.();
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 };
 return <>
  <button type="button" className="text-button" onClick={open}>{record.run_note?'编辑备注':'添加备注'}</button>
  <dialog ref={dialog} className="history-confirm" aria-label="编辑运行备注" onCancel={e=>{if(busy)e.preventDefault();}}>
   <h3>编辑运行备注</h3>
   <p>{record.manifest.name} · {new Date(record.created_at).toLocaleString()}</p>
   <label className="field analysis-run-note">运行备注
    <textarea autoFocus rows={3} maxLength={2000} value={draft} disabled={busy} onChange={e=>setDraft(e.target.value)}/>
   </label>
   {error&&<p role="alert">{error}</p>}
   <div className="action-row"><button className="button" disabled={busy} onClick={()=>dialog.current?.close()}>取消</button>
    <button className="button primary" disabled={busy} onClick={()=>void save()}>{busy?'正在保存…':'保存备注'}</button></div>
  </dialog>
 </>;
}
