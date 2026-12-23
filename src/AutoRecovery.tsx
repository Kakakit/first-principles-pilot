import {useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {causes,describeRule,grantError,needsFiles,selectedRules,autoLabel,type Plan,type Selection,type AutoOptions,type AutoStatus,type Rule} from './failureRules';

function RuleAction({rule:r}:{rule:Rule}){
 return <span><b>{r.name}</b> · {r.stage==='*'?'VASP':r.stage.toUpperCase()} · {causes[r.cause]}
  {[r.keyword,r.condition,r.server,r.project_id,r.node_id].filter(Boolean).map((s,i)=><span key={i}> · {s}</span>)}
  <br/>{describeRule(r)} · 最多 {r.limit} 次 · {r.exhausted==='next'?'用尽后匹配下一条':'用尽后停止'}</span>;
}

export function AutoForm({value,onChange,windowMode=false}:{value:Selection;onChange:(v:Selection)=>void;windowMode?:boolean}){
 const {plan,automatic:a}=value;
 if(!plan)return null;
 const choices=plan.rules.filter(r=>r.enabled&&r.action==='review'&&(r.stage==='wannier90')===windowMode);
 if(!choices.length)return <p>本方案没有适用的自动重算规则。</p>;
 const update=(patch:Partial<AutoOptions>)=>{if(a)onChange({...value,automatic:{...a,...patch}});};
 const error=grantError(value,value.id);
 return <div className="fr fr-auto">
  <label className="fr-check"><input type="checkbox" checked={!!a} onChange={e=>onChange({...value,automatic:e.target.checked?
    {confirm:true,rule_ids:[],budget:1,threshold:3,priority:'original',allow_restart:false}:undefined})}/>仅为本次计划授权自动恢复</label>
  {a&&<>
   <p>按方案顺序匹配，仅勾选的规则可自动提交。未选中的命中项交由人工处理。单项累计最多 {plan.limit} 次。</p>
   <small>{windowMode?'只允许修改 num_iter 和 dis_num_iter，保持原能窗。':'只允许修改 NELM、ALGO 及 RELAX 的 NSW，保留原扫描坐标。'}节点和核数须在已审阅的资源范围内。</small>
   {choices.map(r=><label key={r.id} className="fr-check"><input type="checkbox" checked={a.rule_ids.includes(r.id)} onChange={e=>update({
     rule_ids:e.target.checked?[...a.rule_ids,r.id]:a.rule_ids.filter(id=>id!==r.id),allow_restart:false})}/><RuleAction rule={r}/></label>)}
   {needsFiles(selectedRules(plan,a))&&<label className="fr-check"><input type="checkbox" checked={a.allow_restart} onChange={e=>update({allow_restart:e.target.checked})}/>允许按所选规则复用未收敛或异常作业的文件，已了解结果需要复核</label>}
   <div className="fr-grid">
    <label>整批最多追加次数<input type="number" min="1" max="1000" value={a.budget||''} onChange={e=>update({budget:Number(e.target.value)})}/></label>
    <label>派发顺序<select value={a.priority} onChange={e=>update({priority:e.target.value as AutoOptions['priority']})}><option value="original">原任务优先</option><option value="recovery">恢复优先</option></select></label>
    <label>10 分钟内同类失败暂停项数<input type="number" min="2" max="1000" value={a.threshold||''} onChange={e=>update({threshold:Number(e.target.value)})}/></label>
   </div>
   {error&&<p role="alert">{error}</p>}
  </>}
 </div>;
}

export function GrantSummary({value}:{value:Selection}){
 const {plan,automatic:a}=value;
 if(!plan)return null;
 return <div className="fr fr-auto"><b>冻结失败处理方案 · {plan.name}</b>
  {a?<><p>授权自动追加最多 {a.budget} 个作业，单项最多 {plan.limit} 次。{a.priority==='original'?'原任务':'恢复'}优先，10 分钟内同类失败达到 {a.threshold} 项时暂停自动恢复。</p>
   {selectedRules(plan,a).map(r=><p key={r.id}><RuleAction rule={r}/></p>)}
   {a.allow_restart&&<p>已授权按以上规则复用异常运行文件。</p>}
   <small>仅本机完整调度模式执行。预留即计次，回执不明不重投。在失败处理中可暂停或撤销。</small></>:<p>仅建议，重算需逐项确认。</p>}
 </div>;
}

export function GrantMonitor({plan,status:s,projectId,kind,targetId,onUpdate}:{plan?:Plan;status:AutoStatus;projectId:string;kind:string;targetId:string;onUpdate:()=>void}){
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 async function change(action:string){
  if(action==='revoke'&&!window.confirm('永久撤销本次自动恢复授权？已进入派发的任务仍会继续。'))return;
  setBusy(true);setError('');
  try{await requestJson('/api/failure-rules/automatic',{action,project_id:projectId,kind,target_id:targetId,grant_id:s.grant.id});onUpdate();}
  catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 }
 return <section className="fr-auto">
  <b>自动恢复 · {autoLabel[s.state]}{s.paused&&' · 原计划暂停'}</b>
  {s.state!=='UNAVAILABLE'&&<p>已预留 {s.used} / {s.grant.budget} 次 · {s.grant.priority==='original'?'原任务':'恢复'}优先 · 10 分钟内同类失败 {s.grant.threshold} 项暂停</p>}
  {plan&&<details><summary>本次授权的规则 · 单项最多 {plan.limit} 次</summary>
   {selectedRules(plan,s.grant).map(r=><p key={r.id}><RuleAction rule={r}/></p>)}
   {s.grant.allow_restart&&<p>允许按规则复用异常运行文件。</p>}
  </details>}
  {s.state==='TRIPPED'&&<p role="alert">{s.events.at(-1)?.message}。请先检查共同输入、服务器和资源配置。</p>}
  {s.used>=s.grant.budget&&<p>预算已用尽，后续失败请人工核查。</p>}
  {s.state!=='REVOKED'&&s.state!=='FINISHED'&&s.state!=='UNAVAILABLE'&&<>
   <div className="fr-actions"><button className="button" disabled={busy||(s.paused&&s.state!=='ACTIVE')} onClick={()=>void change(s.state==='ACTIVE'?'pause':'resume')}>{s.state==='ACTIVE'?'暂停自动恢复':'已核查，继续自动恢复'}</button>
    <button className="button" disabled={busy} onClick={()=>void change('revoke')}>撤销授权</button></div>
   <small>暂停或撤销仅阻止后续自动派发，已开始派发的作业不受影响。</small>
  </>}
  {error&&<p role="alert">{error}</p>}
  {!!s.events.length&&<details><summary>授权与恢复记录</summary>
   {[...s.events].reverse().map((e,i)=><p key={i}><time dateTime={e.at}>{new Date(e.at).toLocaleString()}</time> · {e.message}</p>)}
   {s.reservations.map(t=><p key={t.operation}>{t.rule} · {t.parent.slice(0,10)} → {t.attempt.slice(0,10)} · {t.state} {t.reason}</p>)}
  </details>}
 </section>;
}
