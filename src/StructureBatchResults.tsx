import {batchResultCsv} from './batchResultCsv';
import {useEffect,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {catalog,type Kind} from './model';
import {statusLabel} from './statusLabels';
import {saveBytes} from './structure';
import {formatValue,type Scalar} from './resultWorkspace';
import {useDialogFocus} from './useDialogFocus';

type Step={node_id:string;stage:Kind;label:string;plan_state:string;attempt_id:string|null;attempt_state:string|null;scheduler_state?:string;reason?:string;program_done:boolean|null;electronic:boolean|null;ionic:boolean|null;energy:Scalar;energy_per_atom:Scalar;metrics_error?:string;lineage_error?:boolean;job_id?:string;host?:string};
type Member={member_id:string;name:string;formula:string|null;steps:Step[]};
type Report={project_id:string;batch_id:string;run_id:string;members:Member[]};
type Plan={id:string;state:string;created_at:string;reason:string};
type Pick={node:string;attempt:string};
const yesNo=(v:boolean|null,yes:string,no:string)=>v===true?yes:v===false?no:'待核验';
function columns(steps:Step[]){
  const counts=new Map<Kind,number>();
  return steps.map(step=>{
    const index=(counts.get(step.stage)||0)+1;counts.set(step.stage,index);
    return {label:catalog[step.stage].label+(index>1?' '+index:''),step};
  });
}
export default function StructureBatchResults({projectId,batches,initial,close,open,compare,monitor}:{monitor:(run:string,node:string)=>void;projectId:string;batches:{id:string;name:string}[];initial:string;close:()=>void;open:(id:string,attempt:string)=>void;compare:(a:Pick,b:Pick)=>void}){
  const [batch,setBatch]=useState(initial),[run,setRun]=useState(''),[plans,setPlans]=useState<Plan[]>([]),[report,setReport]=useState<Report|null>(null);
  const [rev,setRev]=useState(0);
  const [error,setError]=useState(''),[loading,setLoading]=useState(true);
  const path='/api/projects/'+encodeURIComponent(projectId)+'/structure-batches/'+encodeURIComponent(batch)+'/results';
  useDialogFocus(true,'.structure-batch-results',close);
  useEffect(()=>{
    const controller=new AbortController();setLoading(true);setError('');
    async function load(){
      const list=await requestJson(path,undefined,undefined,{signal:controller.signal});
      if(controller.signal.aborted)return;
      setPlans(list.plans);
      if(run&&!list.plans.some((p:Plan)=>p.id===run)){setRun('');setReport(null);return;}
      const id=list.plans.find((p:Plan)=>p.id===run)?.id||list.plans[0]?.id;
      if(!id){setReport(null);return;}
      const result=await requestJson(path+'?run_id='+encodeURIComponent(id),undefined,undefined,{signal:controller.signal});
      if(!controller.signal.aborted)setReport(result);
    }
    void load().catch(e=>{if(!controller.signal.aborted){setError(errorMessage(e));setReport(null);}}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return ()=>controller.abort();
  },[path,run,rev]);
  const data=report?.batch_id===batch&&(!run||report.run_id===run)?report:null;
  return <div className="modal-backdrop"><section className="modal structure-batch-results" role="dialog" aria-modal="true" aria-label="批量结果表">
    <div className="section-action-heading"><h2>批量结果表</h2><button className="button" onClick={close}>关闭</button></div>
    <div className="batch-results-controls"><label>结构批次 <select value={batch} onChange={e=>{setBatch(e.target.value);setRun('');setPlans([]);setReport(null);}}>{batches.map(b=><option value={b.id} key={b.id}>{b.name}</option>)}</select></label>
    <label>冻结计划 <select value={run||data?.run_id||plans[0]?.id||''} onChange={e=>{setRun(e.target.value);}}>{plans.map((p,i)=><option key={p.id} value={p.id}>第 {plans.length-i} 版 · {new Date(p.created_at).toLocaleString()} · {p.reason||statusLabel(p.state)}</option>)}</select></label>
    <button className="button" onClick={()=>setRev(r=>r+1)} disabled={loading}>刷新本地记录</button>
    {data&&!loading&&!error&&plans.some(p=>p.id===data.run_id&&p.state!=='FROZEN')&&data.members[0]?.steps[0]&&
      <button className="button" onClick={()=>monitor(data.run_id,data.members[0].steps[0].node_id)}>任务监控总览</button>}</div>
    {error&&<p role="alert">{error}</p>}{loading&&<p role="status">正在读取本地结果…</p>}{!error&&!loading&&!plans.length&&<p>这个批次还没有冻结计划。可从「批量审查与派发」选择材料并冻结。</p>}
    {data&&<BatchResultTable key={data.run_id} data={data} open={open} compare={compare}/>}
  </section></div>;
}

export function BatchResultTable({data,open,compare}:{data:Report;open:(node:string,attempt:string)=>void;compare:(a:Pick,b:Pick)=>void}){
  const [search,setSearch]=useState(''),[filter,setFilter]=useState('all'),[picks,setPicks]=useState<Pick[]>([]);
  const columnsShown=[...new Set(data.members.flatMap(m=>columns(m.steps).map(c=>c.label)))];
  const visible=filteredMembers(data.members,search,filter);
  const selected=picks.filter(p=>visible.some(m=>m.steps.some(s=>s.attempt_id===p.attempt&&s.attempt_state==='COMPLETED')));
  return <><div className="batch-results-controls"><input aria-label="查找材料" placeholder="文件名或化学式" value={search} onChange={e=>setSearch(e.target.value)}/><select aria-label="结果筛选" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">全部材料</option><option value="issues">异常材料</option><option value="unfinished">含未完成步骤</option></select>
    <button className="button" disabled={selected.length!==2} onClick={()=>compare(selected[0],selected[1])}>比较所选运行（{selected.length}/2）</button>
    <button className="button" disabled={!visible.length} onClick={()=>saveBytes('批量结果清单.csv',batchResultCsv({...data,members:visible}))}>导出 CSV 清单</button></div>
    <p>{visible.length} / {data.members.length} 个材料。自由能 TOTEN 取自该次运行的摘要；尚未采集时显示横线，可打开结果查看采集状态。</p>
    <div className="batch-results-scroll"><table><thead><tr><th>材料</th>{columnsShown.map(c=><th key={c}>{c}</th>)}</tr></thead><tbody>{visible.map(m=>{
      const cells=new Map(columns(m.steps).map(c=>[c.label,c.step]));
      return <tr key={m.member_id}><th scope="row">{m.name}<br/>{m.formula}</th>{columnsShown.map(c=>{
        const s=cells.get(c);if(!s)return <td key={c}>未选入计划</td>;
        return <td key={c}><strong>{statusLabel(s.attempt_state||s.plan_state)}</strong> {s.job_id&&<span>作业 {s.job_id}</span>}
        <div>调度 {s.scheduler_state||'暂无回执'} · 程序 {yesNo(s.program_done,'已结束','未见结束标记')}</div>
        <div>电子 {yesNo(s.electronic,'已收敛','未见收敛证据')}{s.stage==='relax'&&' · 离子 '+yesNo(s.ionic,'已收敛','未见收敛证据')}</div>
        <div>{formatValue(s.energy?.value)} eV/cell · {formatValue(s.energy_per_atom?.value)} eV/atom</div>
        {(s.reason||s.metrics_error)&&<small>{s.reason||s.metrics_error}</small>}
        {s.attempt_id&&<div><button className="text-button" onClick={()=>open(s.node_id,s.attempt_id!)}>打开结果</button>{s.attempt_state==='COMPLETED'&&<label><input type="checkbox" checked={selected.some(p=>p.attempt===s.attempt_id)} disabled={selected.length>=2&&!selected.some(p=>p.attempt===s.attempt_id)} onChange={e=>setPicks(e.target.checked?[...selected,{node:s.node_id,attempt:s.attempt_id!}]:selected.filter(p=>p.attempt!==s.attempt_id))}/>比较</label>}</div>}</td>;
      })}</tr>;
    })}</tbody></table></div></>;

}

export function filteredMembers(members:Member[],search:string,filter:string){
  function matches(step:Step){
    if(filter==='unfinished')return step.plan_state!=='DONE';
    return !!(step.metrics_error||step.lineage_error||['BLOCKED','UNKNOWN','FAILED','CANCELLED'].includes(step.plan_state)||['UNKNOWN','FAILED','CANCELLED'].includes(step.attempt_state||''));
  }
  return members.filter(m=>(m.name+' '+(m.formula||'')).toLowerCase().includes(search.trim().toLowerCase())&&(filter==='all'||m.steps.some(matches)));
}
