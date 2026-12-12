import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {inputVersionLabel} from './humanLabels';
import './frozen-input.css';

type Props={projectId:string;nodeId:string;id:string;wannier?:boolean;label?:string};
type Snapshot={
 files:Record<string,string>;stage:string;created_at?:string;reason?:string;
 sources?:string[];sampling_note?:string;potcar_titles?:string[];warnings?:string[];
};
const stages:Record<string,string>={relax:'结构优化',scf:'SCF',bands:'能带',dos:'DOS','vasp-wannier':'VASP → Wannier90',wannier90:'Wannier90'};

export default function FrozenInputPreview(props:Props){
 const [open,setOpen]=useState(false);
 return <>
  <button className="text-button frozen-input-trigger" type="button" aria-haspopup="dialog"
   onClick={e=>{e.currentTarget.focus({preventScroll:true});setOpen(true);}}>{props.label&&<span>{props.label}</span>}{props.label?'查看':'查看冻结输入'}</button>
  {open&&<SnapshotDialog key={props.id} {...props} close={()=>setOpen(false)}/>}
 </>;
}

function SnapshotDialog({projectId,nodeId,id,wannier,close}:Props&{close:()=>void}){
 const ref=useRef<HTMLDialogElement>(null);
 const [snapshot,setSnapshot]=useState<Snapshot>(),[error,setError]=useState(''),[retry,setRetry]=useState(0);
 const [selected,select]=useState('');
 const path=wannier?'wannier90/configurations':'inputs';
 const url='/api/'+path+'/'+encodeURIComponent(id)+'/preview?'+new URLSearchParams({project_id:projectId,node_id:nodeId});
 // Close before React detaches the dialog so native focus restoration can reach its trigger.
 useLayoutEffect(()=>{
  const dialog=ref.current!;
  dialog.showModal();
  return ()=>dialog.close();
 },[]);
 useEffect(()=>{
  const controller=new AbortController();
  setError('');
  void requestJson(url,undefined,'GET',{signal:controller.signal}).then((result:Snapshot)=>{
   if(!controller.signal.aborted)setSnapshot(result);
  }).catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e));});
  return ()=>controller.abort();
 },[url,retry]);
 const names=Object.keys(snapshot?.files??{});
 const file=selected||names[0];
 return <dialog ref={ref} className="frozen-input-dialog" aria-label="查看冻结输入" onCancel={e=>{e.preventDefault();close();}}>
  <div className="frozen-input-heading">
   <div><h2>冻结输入{snapshot?' · '+(stages[snapshot.stage]||snapshot.stage):''}<small>只读</small></h2>
    {snapshot&&<p>{inputVersionLabel(id,snapshot.reason,snapshot.created_at)}</p>}</div>
   <button type="button" className="button" onClick={close}>关闭</button>
  </div>
  {error?<p role="alert">{error} <button type="button" className="text-button" onClick={()=>setRetry(n=>n+1)}>重试</button></p>:
   !snapshot?<p role="status">正在读取冻结记录…</p>:<>
    <div className="frozen-input-meta">
     {!!snapshot.sources?.length&&<span>来源文件　{snapshot.sources.join('、')}</span>}
     {snapshot.sampling_note&&!names.includes('KPOINTS')&&<span>{snapshot.sampling_note}</span>}
     {!!snapshot.warnings?.length&&<details><summary>冻结时的提示 · {snapshot.warnings.length}</summary>
      <ul>{snapshot.warnings.map((w,i)=><li key={i}>{w}</li>)}</ul></details>}
    </div>
    <div role="group" aria-label="冻结文件" className="frozen-input-tabs">
     {names.map(name=><button type="button" key={name} aria-pressed={file===name} onClick={()=>select(name)}>
      {name==='POSCAR.reference'?'POSCAR · 参考结构':name}</button>)}
    </div>
    {file==='POSCAR.reference'&&<p className="handoff-warning">这是冻结时的参考结构。{names.includes('POSCAR')?'本次保存的结构见 POSCAR。':'实际运行结构需由上游提供。'}</p>}
    {file==='POTCAR'&&!!snapshot.potcar_titles?.length&&<p>{snapshot.potcar_titles.join(' → ')}</p>}
    <FileText key={file} name={file} text={snapshot.files[file]}/>
   </>}
 </dialog>;
}

function FileText({name,text}:{name:string;text:string}){
 const [notice,setNotice]=useState('');
 const copy=async()=>{
  try{await navigator.clipboard.writeText(text);setNotice('已复制');}
  catch{setNotice('无法访问剪贴板，请选中原文复制');}
 };
 return <>
  <pre tabIndex={0} aria-label={name+' 冻结原文'}>{text}</pre>
  <div className="frozen-input-footer">
   <span>仅查看冻结时保存的输入，当前草稿保持不变。</span>
   <span role="status">{notice}</span>
   <button className="text-button" type="button" onClick={()=>void copy()}>复制 {name}</button>
  </div>
 </>;
}
