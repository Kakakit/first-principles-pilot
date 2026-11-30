import {memberOf} from './structureBatch';
import type {Step} from './model';

export default function BatchChainSelection({nodes,ids,limit,locked,onLimit,onChange}:{
  nodes:Step[];ids:string[];limit:number;locked:boolean;onLimit:(n:number)=>void;onChange:(ids:string[])=>void
}){
  const groups=new Map<string,Step[]>();
  for(const node of nodes){
    const member=memberOf(node);
    if(member)groups.set(member.member,[...(groups.get(member.member)||[]),node]);
  }
  const selected=new Set(ids);
  const toggle=(items:Step[],checked:boolean)=>{
    for(const node of items){if(checked)selected.add(node.id);else selected.delete(node.id);}
    onChange([...selected]);
  };
  return <fieldset disabled={locked}><legend>批量审查范围</legend>
    <label>本次最多同时在途作业数 <input type="number" min={1} max={500} value={limit||''} onChange={e=>onLimit(Number(e.target.value))}/></label>
    <p>按材料勾选整条流程，或展开选择从首步开始的连续步骤。每步授权一次，回执未知的作业继续占用名额。</p>
    <div className="batch-row-list">{Array.from(groups,([id,steps])=><details key={id}><summary>{memberOf(steps[0])?.name} · {steps.filter(n=>selected.has(n.id)).length}/{steps.length} 步</summary>
      <label><input type="checkbox" checked={steps.every(n=>selected.has(n.id))} onChange={e=>toggle(steps,e.target.checked)}/>整条成员流程</label>
      {steps.map(n=><label key={n.id}><input type="checkbox" checked={selected.has(n.id)} onChange={e=>toggle([n],e.target.checked)}/>{n.data.label}</label>)}</details>)}</div>
  </fieldset>;
}
