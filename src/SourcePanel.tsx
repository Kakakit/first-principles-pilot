import {useEffect,useRef,useState} from 'react';
import type {Project} from './model';
import {requestJson,errorMessage} from './apiClient';
import {electronicFiles,restartSettings,type SourceDraft} from './restart';
export type {SourceDraft} from './restart';

type Candidate={
 id:string;external?:boolean;node_id:string;node_label?:string;alias:string;state:string;job_id:string;created_at:string;remote_path?:string;
 parameter_summary?:string;case_index?:number;batch_reason?:string;scan_batch_id?:string;scan_case_id?:string;
 eligible:boolean;electronic_converged?:boolean;can_acknowledge?:boolean;scientific_warnings?:string[];
 blockers:string[];differences:string[];warnings:string[];verification_status:string;verified_at?:string;
 observed_files:{path:string;size_bytes:number}[];suggest_charge_only?:boolean;
 checks?:{field:string;before?:string;after?:string;status:string}[];
};
type Resolved={parameter_source?:{parameter_summary:string};selected_attempt_id?:string;candidates:Candidate[];blockers:string[]};
type Props={scopeId?:string;allowSelf?:boolean;project:Project;nodeId:string;onChange:(value:SourceDraft)=>void;
 values?:Record<string,{value:string|null;source:string}>;onRestore?:()=>void};
const unpinned={attempt_id:undefined,scan_batch_id:undefined,scan_case_id:undefined};
function title(c:Candidate){
 const scan=c.scan_case_id?[c.batch_reason,'Case '+((c.case_index??0)+1),c.parameter_summary]:[];
 return [c.node_label,...scan,c.alias,c.external?'外部登记':c.job_id?'作业 '+c.job_id:'无作业号',c.created_at&&new Date(c.created_at).toLocaleString()].filter(Boolean).join(' · ');
}
function presence(c:Candidate,file:string){
 if(c.verification_status==='UNVERIFIED')return '待核对';
 return c.observed_files.some(f=>f.path===file&&f.size_bytes>0)?'有':'缺失或为空';
}
export default function SourcePanel({project,nodeId,onChange,scopeId,allowSelf=true,values,onRestore}:Props){
 const node=project.nodes.find(n=>n.id===nodeId)!;
 const {value,kind,parent,remote,fixed,structure,structureName,charge,wave,recommended}=restartSettings(project,node,values?.ISIF?.value);
 const mode=value.mode==='new'&&remote&&structure?'upstream':value.mode;
 const hasSource=mode!=='new',active=hasSource&&(structure||charge||wave);
 const auto=mode!=='manual'&&!(mode==='upstream'&&parent?.data.kind==='scan');
 const [data,setData]=useState<{key:string;signature:string;result:Resolved}>(),[error,setError]=useState(''),[refreshing,setRefreshing]=useState(false);
 const [query,setQuery]=useState('');
 const epoch=useRef(0);
 const key=JSON.stringify([project.id,nodeId,scopeId,parent?.id,value]);
 const resolved=data?.key===key?data.result:undefined;
 const signature=JSON.stringify({parameters:project.parameters,sharedPotcar:project.sharedPotcar,nodes:project.nodes.map(n=>({id:n.id,data:n.data})),edges:project.edges});
 const pending=active&&(!resolved||data?.signature!==signature)&&!error;
 const payload={project,node_id:nodeId,execution_scope:scopeId};
 useEffect(()=>{
  const token=++epoch.current,controller=new AbortController();
  setError('');
  if(!active)return;
  const timer=setTimeout(()=>{void requestJson('/api/calculation-sources/resolve',payload,'POST',{signal:controller.signal})
   .then(result=>{if(token===epoch.current)setData({key,signature,result});})
   .catch(e=>{if(token===epoch.current){setData(undefined);setError(errorMessage(e));}});},180);
  return()=>{clearTimeout(timer);controller.abort();epoch.current++;};
 },[signature,key,active]);
 useEffect(()=>{if(!node.data.sourceDraft)onChange(value);},[nodeId]);
 const change=(next:Partial<SourceDraft>)=>onChange({...value,...next,acknowledge_differences:false,acknowledge_unverified:false});
 const chosen=resolved?.candidates.find(c=>c.id===(value.attempt_id||resolved.selected_attempt_id));
 const refresh=async()=>{
  if(!chosen)return;
  const token=epoch.current;
  setRefreshing(true);setError('');
  try{
   const result=await requestJson('/api/calculation-sources/refresh',{...payload,attempt_id:chosen.id});
   if(token===epoch.current)setData({key,signature,result});
  }catch(e){if(token===epoch.current)setError(errorMessage(e));}finally{setRefreshing(false);}
 };
 const setFiles=(s:boolean,c:boolean,w:boolean)=>change({mode,inherit_structure:s,read_charge:c,files:electronicFiles(c,w),...(!s&&!c&&!w?unpinned:{})});
 const switchMode=(next:SourceDraft['mode'])=>{
  setQuery('');
  const start=next==='new',fresh=!hasSource;
  const c=!start&&(fresh?next!=='upstream'||fixed||parent?.data.kind==='scf':charge);
  change({...unpinned,mode:next,purpose:'charge',inherit_structure:!start&&(fresh?next!=='manual':structure),
   files:electronicFiles(c,!start&&!fresh&&wave),read_charge:c});
 };
 const current=(tag:keyof typeof recommended)=>values?.[tag]?values[tag].value:recommended[tag];
 const needWave=['1','2','3'].includes(current('ISTART')??'')&&!wave;
 const needCharge=['1','5','11'].includes(current('ICHARG')??'')&&!charge;
 const differing=(['ISTART','ICHARG'] as const).filter(tag=>current(tag)!==recommended[tag]);
 const candidates=resolved?.candidates.filter(c=>[title(c),c.remote_path,c.state].join(' ').toLowerCase().includes(query.trim().toLowerCase()));
 const kpoints=chosen?.checks?.find(row=>row.field==='k 点');
 const pinned=value.attempt_id;
 return <section className="source-config restart-config" data-action-field="input.source" aria-label="计算来源">
  <label className="workbench-field-line"><span className="field-line-name">计算来源</span>
   <select value={mode} onChange={e=>switchMode(e.target.value as SourceDraft['mode'])}>
    {(!fixed||mode==='new')&&<option value="new">当前结构 · 从头计算</option>}
    {(remote||mode==='upstream')&&<option value="upstream">相连上游 · {parent?.data.label||'待连接'}</option>}
    {(!fixed&&allowSelf||mode==='self')&&<option value="self">本节点历史</option>}
    {(!fixed||mode==='manual')&&<option value="manual">指定其他历史结果</option>}
   </select>
  </label>
  {kind==='relax'&&['self','manual'].includes(mode)&&<label className="workbench-field-line"><span className="field-line-name">优化方式</span>
   <select value={value.purpose} onChange={e=>change({purpose:e.target.value as SourceDraft['purpose']})}>
    <option value="charge">重新优化 · 初始结构</option><option value="continue">接续优化 · 末步结构</option>
   </select></label>}
  {hasSource&&<div className="restart-files" role="group" aria-label="继承文件">
   <strong>继承文件</strong>
   <label><input type="checkbox" checked={structure} onChange={e=>setFiles(e.target.checked,charge,wave)}/>结构 · {structureName}</label>
   <label><input type="checkbox" checked={charge} onChange={e=>setFiles(structure,e.target.checked,wave)}/>电荷 · CHGCAR</label>
   <label><input type="checkbox" checked={wave} onChange={e=>setFiles(structure,charge,e.target.checked)}/>波函数 · WAVECAR</label>
  </div>}
  {active&&<><details className="restart-picker">
   <summary>{pinned?'指定结果':auto?'自动 · 最新合格结果':'选择具体结果'}{chosen?'　'+title(chosen):resolved?' · 暂未选中':' · 查看来源'}</summary>
   <div className="restart-files"><input type="search" placeholder="搜索作业号、服务器、路径、case…" aria-label="搜索历史计算" value={query} onChange={e=>setQuery(e.target.value)}/>
    {auto&&<button type="button" className="text-button" onClick={()=>change(unpinned)}>自动选择最新合格结果</button>}</div>
   <div className="restart-options">{candidates?.map(c=><button type="button" key={c.id} aria-pressed={pinned===c.id}
    disabled={!c.eligible&&!c.can_acknowledge&&c.verification_status!=='MISSING'}
    onClick={e=>{e.currentTarget.closest('details')!.open=false;change({attempt_id:c.id,scan_batch_id:c.scan_batch_id,scan_case_id:c.scan_case_id});}}>
    <strong>{title(c)}</strong>
    <span>{c.state} · {c.electronic_converged?'电子已收敛':'电子收敛未确认'} · CHGCAR {presence(c,'CHGCAR')} · WAVECAR {presence(c,'WAVECAR')}</span>
    <small>{c.remote_path}</small>{c.blockers.length>0&&<span className="handoff-warning">{c.blockers.join('、')}</span>}
   </button>)}{candidates?.length===0&&<p>没有匹配的记录</p>}</div>
  </details>
  {chosen&&<div className="restart-receipt">
   <div>{chosen.remote_path}</div>
   <span>{chosen.electronic_converged?'电子已收敛':'电子收敛未确认'}{structure?' · '+structureName+' '+presence(chosen,structureName):''} · CHGCAR {presence(chosen,'CHGCAR')} · WAVECAR {presence(chosen,'WAVECAR')}
    {chosen.verified_at?' · '+new Date(chosen.verified_at).toLocaleString():''}</span>
   <button type="button" className="text-button" disabled={refreshing} onClick={()=>void refresh()}>{refreshing?'正在读取…':'刷新文件清单'}</button>
  </div>}
  {!!chosen?.scientific_warnings?.length&&pinned&&<label className="checkbox-row"><input type="checkbox" checked={!!value.acknowledge_unverified} onChange={e=>onChange({...value,acknowledge_unverified:e.target.checked})}/>已核对未收敛或结束证据不足的来源，仍要使用</label>}
  {resolved?.blockers.map(b=><p key={b} role="alert" className="structure-error">{b}</p>)}
  {resolved?.parameter_source&&<p>继承 case 参数 · {resolved.parameter_source.parameter_summary}</p>}</>}
  <div className="restart-files">
   <span>{structure?(node.data.inputDraft as {poscar_text?:string}|undefined)?.poscar_text?'以 '+structureName+' 为参考，使用节点编辑的结构':'使用来源 '+structureName:'使用当前结构'} · 推荐 ISTART={recommended.ISTART}，ICHARG={recommended.ICHARG}</span>
   {pending&&<small role="status">核对来源中…</small>}
   {onRestore&&<button type="button" className="text-button" onClick={onRestore}>恢复推荐（清除节点启动参数覆盖）</button>}
  </div>
  {differing.length>0&&<p className="handoff-warning">保留{differing.map(tag=>' '+tag+'='+(current(tag)??'未设置')+'（'+values?.[tag]?.source+'）').join('、')}</p>}
  {(needCharge||needWave)&&<p className="handoff-warning">当前 INCAR 需要 {[needWave&&'WAVECAR',needCharge&&'CHGCAR'].filter(Boolean).join(' 和 ')}。
   {hasSource?<button type="button" className="text-button" onClick={()=>setFiles(structure,charge||needCharge,wave||needWave)}>勾选所需文件</button>:'请先选择计算来源。'}</p>}
  {fixed&&!charge&&<p className="handoff-warning">未继承 SCF 电荷。常规固定电荷计算需要 CHGCAR 和 ICHARG=11。</p>}
  {wave&&current('ISTART')==='0'&&<p className="handoff-warning">已勾选 WAVECAR，但 ISTART=0 会从头初始化波函数。</p>}
  {charge&&['0','2','12'].includes(current('ICHARG')??'')&&<p className="handoff-warning">已勾选 CHGCAR，但当前 ICHARG 不读取该文件。</p>}
  {!pending&&kpoints&&<div className="restart-files"><strong>k 点</strong><span>{kpoints.before} → {kpoints.after} · {kpoints.status}</span>
   {chosen?.suggest_charge_only&&<button type="button" className="text-button" onClick={()=>setFiles(structure,true,false)}>电子文件仅用 CHGCAR</button>}</div>}
  {!pending&&chosen?.warnings.map(w=><p className="handoff-warning" key={w}>{w}</p>)}
  {!pending&&!!chosen?.checks?.length&&<details className="restart-audit"><summary>续算核对 · {chosen.differences.length?'有 '+chosen.differences.length+' 项参数差异':'查看输入对照'} · 仅提醒</summary>
   <table><thead><tr><th>检查项</th><th>来源</th><th>本次</th><th>提示</th></tr></thead><tbody>
    {chosen.checks.map(r=><tr key={r.field}><th>{r.field}</th><td>{r.before??'未设置'}</td><td>{r.after??'未设置'}</td><td>{r.status}</td></tr>)}
   </tbody></table><small>核对的是输入设置。实际不可约 k 点、带数和文件可读性仍需结合运行记录判断。</small>
  </details>}
  {error&&<p role="alert">{error}</p>}
 </section>;
}
