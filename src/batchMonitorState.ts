import {chainStepPhase} from './chainDispatch';
import {statusLabel} from './statusLabels';

export type MonitoredStep = {
  node_id:string; member_id?:string; parent_id?:string; stage:string; label:string;
  state:string; attempt_state?:string; job_id?:string|null;
  attempt_id?:string|null; final_attempt_id?:string|null;
  waiting_kind?:string; waiting_reason?:string|null; blocker?:string|null; blocker_kind?:string;
};

export const groups = {
  attention:'需人工处理', running:'运行中', queue:'提交与排队', quota:'等待额度',
  resource:'等待资源', upstream:'等待上游', pending:'待推进', done:'已完成',
};
export type MonitorGroup = keyof typeof groups;
type Phase = {group:MonitorGroup; phase:string; reason?:string|null};

// One step contributes to one count. A scheduler exit alone does not complete a step.
function classify(step:MonitoredStep, parent:MonitoredStep|undefined, paused:boolean, initial:boolean):Phase {
  const current=step.attempt_state||step.state;
  const reason=step.blocker||step.waiting_reason;
  if(current==='UNKNOWN'||step.blocker_kind==='SUBMISSION_UNKNOWN'&&!step.attempt_state)
    return {group:'attention',phase:'回执待核查',reason:reason||'先核查原作业，避免重复提交'};
  if(step.state==='DONE')return {group:'done',phase:'已完成'};
  if(['FAILED','CANCELLED','HELD'].includes(current))
    return {group:'attention',phase:statusLabel(current),reason:step.blocker};
  if(!step.attempt_id&&parent?.state==='BLOCKED'&&['PENDING','BLOCKED'].includes(step.state))
    return {group:'upstream',phase:'上游阻塞',reason:parent.label+' 尚未通过核查'};
  if(step.state==='BLOCKED')return {group:'attention',phase:'待核查',reason};
  if(['COMMAND_RUNNING','RUNNING','EXITING'].includes(current))
    return {group:'running',phase:statusLabel(current)};
  if(['SUBMITTED','QUEUED','DISPATCHING'].includes(current))
    return {group:'queue',phase:statusLabel(current)};
  if(current==='COMPLETED')return {group:'pending',phase:'待审核',reason:'作业已结束，等待计算链核验'};
  if(paused)return {group:'pending',phase:'已暂停',reason:'后续派发已暂停'};
  if(step.waiting_kind==='DEPENDENCY'||(step.state==='PENDING'&&parent&&parent.state!=='DONE'))
    return {group:'upstream',phase:'等待上游',reason:step.waiting_kind==='DEPENDENCY'?step.waiting_reason:parent?.label};
  if(step.waiting_kind==='QUOTA')return {group:'quota',phase:'等待额度',reason};
  // Candidate pools in existing runs may only record waiting_reason.
  if(step.waiting_kind==='CAPACITY'||step.waiting_kind==='CONNECTION'||(step.waiting_reason&&!step.attempt_state))
    return {group:'resource',phase:step.waiting_kind==='CONNECTION'?'等待连接':'等待资源',reason};
  if(step.state==='RETRY_PENDING')return {group:'pending',phase:'等待续算',reason};
  return {group:'pending',phase:step.waiting_reason?'等待推进':chainStepPhase(step,initial),reason};
}

export function batchOverview<T extends MonitoredStep>(steps:T[], members:Record<string,string>, state:string, initial=false){
  const byId=new Map(steps.map(s=>[s.node_id,s]));
  const counts:Record<MonitorGroup,number>={attention:0,running:0,queue:0,quota:0,resource:0,upstream:0,pending:0,done:0};
  const rows=steps.map(step=>{
    const status=classify(step,byId.get(step.parent_id||''),state==='PAUSED',initial);
    counts[status.group]++;
    const name=members[step.member_id||'']||step.label;
    return {step,name,...status};
  });
  return {rows,counts};
}

export function matchesMonitor(row:Phase&{step:MonitoredStep;name:string},group:MonitorGroup|'all',stage:string,query:string){
  if(group!=='all'&&row.group!==group||stage&&row.step.stage!==stage)return false;
  const key=query.trim().toLowerCase();
  return !key||[row.name,row.step.label,row.step.stage,row.step.job_id,row.reason,row.phase]
    .some(value=>value?.toLowerCase().includes(key));
}
