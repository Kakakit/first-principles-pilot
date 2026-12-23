import {useEffect,useRef,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {openSettings} from './submissionDefaults';
import {statusLabel} from './statusLabels';
import {GrantMonitor} from './AutoRecovery';
import TaskRecovery from './TaskRecovery';
import {autoLabel,type AutoStatus,describeRule,groupRows,type Plan,type MatchRow,type Library} from './failureRules';
import './failure-rules.css';

const path='/api/failure-rules';
type Report={automatic?:AutoStatus;recent:{label:string;state:string;attempt_id:string;history:{name:string;attempt_id:string}[]}[];rows:MatchRow[];plan?:Plan;frozen?:{version:string;plan:Plan}};
type Props={assigned?:boolean;kind:'attempts'|'chains'|'scans';projectId:string;targetId:string;signature:string;onChanged:()=>void|Promise<void>};

export function PlanPicker({value,onChange}:{value?:Plan;onChange:(p?:Plan)=>void}){
 const [plans,setPlans]=useState<Plan[]>([]),[error,setError]=useState('');
 useEffect(()=>{
  let active=true;
  void requestJson(path).then((lib:Library)=>{if(active)setPlans(lib.plans);}).catch(e=>{if(active)setError(errorMessage(e));});
  return ()=>{active=false;};
 },[]);
 return <div className="fr fr-picker">
  <label>失败处理方案<select value={value?.id||''} onChange={e=>onChange(plans.find(p=>p.id===e.target.value))}>
   <option value="">不使用规则</option>{plans.map(p=><option key={p.id} value={p.id}>{p.name} · {p.rules.filter(r=>r.enabled).length} 条启用</option>)}
  </select></label>
  <button className="text-button" onClick={()=>openSettings('failure-rules')}>管理规则</button>
  {error&&<p role="alert">{error}</p>}
  {value&&<small>单项最多 {value.limit} 次，默认逐项确认。</small>}
 </div>;
}

export function FailureReview({assigned,kind,projectId,targetId,signature,onChanged}:Props){
 const lastReceipts=useRef<string|null>(null);
 const [open,setOpen]=useState(false),[plan,select]=useState<Plan>(),[data,setData]=useState<Report>();
 const [error,setError]=useState(''),[pending,setPending]=useState(false),[version,setVersion]=useState(0),[filter,setFilter]=useState('');
 useEffect(()=>{
  if(!open&&!assigned)return;
  const controller=new AbortController();
  setPending(true);setError('');
  void requestJson(path+'/report',{kind,project_id:projectId,target_id:targetId,selection:plan},undefined,{signal:controller.signal})
   .then(async(value:Report)=>{
    if(controller.signal.aborted)return;
    setData(value);
    if(value.automatic){
     const latest=JSON.stringify(value.automatic.reservations.map(t=>[t.attempt,t.state]));
     const changed=lastReceipts.current!==null&&lastReceipts.current!==latest;
     lastReceipts.current=latest;
     if(changed)await onChanged();
    }
   })
   .catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e));})
   .finally(()=>{if(!controller.signal.aborted)setPending(false);});
  return ()=>controller.abort();
 },[open,assigned,plan,version,kind,projectId,targetId,signature]);
 useEffect(()=>{
  if(!open||pending||data?.automatic?.state!=='ACTIVE')return;
  const timer=setTimeout(()=>setVersion(n=>n+1),15000);
  return ()=>clearTimeout(timer);
 },[open,pending,data?.automatic?.state]);
 const rows=data?.rows||[],review=rows.filter(row=>row.decision==='review').length;
 return <details className="fr fr-report" onToggle={e=>{if(e.target===e.currentTarget)setOpen(e.currentTarget.open);}}>
  <summary>失败处理{data?' · '+rows.length+' 项异常 · '+review+' 项可预览':''}{data?.automatic&&' · 自动恢复'+autoLabel[data.automatic.state]}</summary>
  {open&&<>
   {data?.frozen?<p>冻结方案 · {data.frozen.plan.name} · 版本 {data.frozen.version.slice(0,8)}</p>:
    <PlanPicker value={plan} onChange={p=>{select(p);setData(undefined);setFilter('');}}/>}
   {data?.automatic&&<GrantMonitor plan={data.plan} status={data.automatic} projectId={projectId} kind={kind} targetId={targetId} onUpdate={()=>setVersion(n=>n+1)}/>}
   <div className="fr-actions">
    <button className="button" disabled={pending} onClick={()=>setVersion(n=>n+1)}>{pending?'匹配中…':'重新匹配'}</button>
    <select aria-label="按处理方式筛选" value={filter} onChange={e=>setFilter(e.target.value)}>
     <option value="">全部异常</option><option value="review">可预览</option><option value="notify">仅提醒</option><option value="manual">需核查</option>
    </select>
   </div>
   {error&&<p role="alert">{error}</p>}
   {!!data?.recent?.length&&<details><summary>规则恢复记录 · {data.recent.length} 项</summary>
    {data.recent.map(item=><div key={item.attempt_id} className="fr-note"><strong>{item.label} · {statusLabel(item.state)}</strong>
      {item.history.map(h=><p key={h.attempt_id}>{h.name} · 来源 {h.attempt_id}</p>)}
      <small>当前运行 {item.attempt_id}</small></div>)}
   </details>}
   {!error&&data&&!pending&&!rows.length&&<p>暂无可识别的异常。等待资源和等待上游的任务不参与重算。</p>}
   {!error&&data&&groupRows(rows.filter(r=>!filter||r.decision===filter)).map(([title,group])=>
    <article className="fr-rule" key={title}><strong>{title} · {group.length} 项</strong>
     {group.map(r=><div className="fr-item" key={r.item_id}>
      <div><b>{r.label}</b> · {r.stage?.toUpperCase()} {r.job_id&&' · '+r.job_id}
       {r.rule&&<p>{describeRule(r.rule)}{r.decision==='review'&&' · 已用 '+r.used+'/'+r.rule.limit+' 次'}</p>}
       {r.attempt_id&&data.automatic?.blocked[r.attempt_id]&&<p>转人工 · {data.automatic.blocked[r.attempt_id]}</p>}
       {r.stop&&<p>{r.stop}</p>}
       {r.attempt_id&&<details><summary>证据与历史</summary>
        <small>原运行 {r.attempt_id}</small>
        <p>{Object.entries(r.facts||{}).filter(([,v])=>v!=null).map(([k,v])=>k+' = '+String(v)).join(' · ')}</p>
        {!!r.matches?.length&&<p>按顺序命中 {r.matches.join('、')}</p>}
        {r.history?.map(h=><p key={h.attempt_id}>{h.name} · {h.attempt_id}</p>)}
       </details>}
      </div>
      {r.decision==='review'&&r.rule&&r.attempt_id&&data.plan&&
       <TaskRecovery key={r.attempt_id+r.rule.id} projectId={projectId} targetId={targetId} kind={kind} itemId={r.item_id}
        suggestion={{selection:data.plan,rule_id:r.rule.id,item_id:r.item_id,attempt_id:r.attempt_id}}
        onChanged={async()=>{await onChanged();setVersion(n=>n+1);}}/>}
     </div>)}
    </article>)}
  </>}
 </details>;
}
