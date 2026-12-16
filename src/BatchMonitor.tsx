import {useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import {catalog,type Kind} from './model';
import {batchOverview,groups,matchesMonitor,type MonitoredStep,type MonitorGroup} from './batchMonitorState';

type Props<T> = {
  steps:T[]; members:Record<string,string>; state:string; initial:boolean;
  onOpen?:(node:string,attempt?:string|null)=>void;
  actions:(step:T)=>ReactNode;
};
const stageLabel=(stage:string)=>catalog[stage as Kind]?.label||stage;
const keys=Object.keys(groups) as MonitorGroup[];

export default function BatchMonitor<T extends MonitoredStep>({steps,members,state,initial,onOpen,actions}:Props<T>){
  const [group,setGroup]=useState<MonitorGroup|'all'>('all');
  const [stage,setStage]=useState(''),[query,setQuery]=useState('');
  const [selected,setSelected]=useState('');
  const actionsPanel=useRef<HTMLElement>(null);
  useEffect(()=>{
    if(selected)actionsPanel.current?.focus();
  },[selected]);
  const {counts,rows}=useMemo(()=>batchOverview(steps,members,state,initial),[steps,members,state,initial]);
  const visible=rows.filter(row=>matchesMonitor(row,group,stage,query));
  const stages=[...new Set(steps.map(step=>step.stage))];
  const materials=new Set(visible.map(({step})=>step.member_id||step.node_id)).size;
  const active=rows.find(row=>row.step.node_id===selected);
  const clear=()=>{setGroup('all');setStage('');setQuery('');setSelected('');};
  return <div className="batch-monitor">
    <div className="batch-progress">
      <strong>已完成 {counts.done} / {steps.length} 步</strong>
      <div aria-hidden="true">{keys.map(k=>counts[k]>0&&<span key={k} data-group={k} style={{flex:counts[k]}}/>)}</div>
    </div>
    <div role="group" aria-label="按步骤状态筛选" className="batch-counts">
      {keys.map(k=><button key={k} type="button" aria-pressed={group===k} data-group={k}
        onClick={()=>{setSelected('');setGroup(group===k?'all':k);}}><span>{groups[k]}</span><strong>{counts[k]}</strong></button>)}
    </div>
    <div className="batch-monitor-tools">
      <input type="search" aria-label="搜索批次步骤" placeholder="材料、节点、作业号或原因" value={query} onChange={e=>{setSelected('');setQuery(e.target.value);}}/>
      <select aria-label="计算阶段" value={stage} onChange={e=>{setSelected('');setStage(e.target.value);}}>
        <option value="">全部阶段</option>{stages.map(s=><option key={s} value={s}>{stageLabel(s)}</option>)}
      </select>
      <button className="text-button" disabled={!query&&!stage&&group==='all'} onClick={clear}>清除筛选</button>
      <small role="status">{group==='all'?'全部状态':groups[group]} · {materials} 个材料 · {visible.length} 步</small>
    </div>
    {active&&<section ref={actionsPanel} tabIndex={-1} className="batch-step-actions" aria-label="选中步骤操作">
      <strong>{active.step.label} · {active.phase}</strong>
      {actions(active.step)}<button className="text-button" onClick={()=>setSelected('')}>收起操作</button>
    </section>}
    {visible.length===0?<p>没有符合条件的步骤。<button className="text-button" onClick={clear}>查看全部</button></p>:
      <div className="batch-monitor-list" key={JSON.stringify([group,stage,query])} tabIndex={0} aria-label="批次步骤列表" role="region">
        <div className="batch-monitor-row batch-monitor-heading" aria-hidden="true"><span>材料 / 计算阶段</span><span>步骤状态</span><span>作业号</span><span>说明</span><span>定位与操作</span></div>
        {visible.map(({step,name,group,phase,reason})=>{
          const attempt=step.final_attempt_id||step.attempt_id;
          const label=step.label.startsWith(name+' · ')?step.label.slice(name.length+3):step.label;
          const stageText=stageLabel(step.stage);
          return <div key={step.node_id} className="batch-monitor-row" data-selected={selected===step.node_id}>
            <span><strong>{name}</strong><small>{stageText}{label!==stageText&&label!==name?' · '+label:''}</small></span>
            <span data-group={group} className="batch-phase">{phase}</span>
            <span className="batch-job">{step.job_id||'—'}</span>
            <span className="batch-note">{reason||'—'}</span>
            <span className="batch-links">
              {onOpen&&<button className="text-button" onClick={()=>onOpen(step.node_id,attempt)}>{attempt?'查看运行':'查看配置'}</button>}
              <button className="text-button" aria-expanded={selected===step.node_id}
                onClick={()=>setSelected(selected===step.node_id?'':step.node_id)}>操作</button>
            </span>
          </div>;
        })}
      </div>}
  </div>;
}
