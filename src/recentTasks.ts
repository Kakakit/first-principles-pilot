import type {ResultAttempt} from './resultWorkspace';

export const taskLabels={recent:'最近提交',active:'在途',review:'待核查',failed:'失败',done:'已结束',cancelled:'已取消',draft:'待提交'};
export type TaskFilter=keyof typeof taskLabels;
export const taskFilters=Object.keys(taskLabels) as TaskFilter[];
function bucket(state:string):Exclude<TaskFilter,'recent'>{
 switch(state){
  case 'PENDING':case 'PREPARED':case 'RECOVERY_PENDING':return 'draft';
  case 'SUBMITTED':case 'QUEUED':case 'RUNNING':case 'DISPATCHING':case 'HELD':case 'EXITING':case 'COMMAND_RUNNING':return 'active';
  case 'COMMAND_EXITED':case 'COMPLETED':return 'done';
  case 'FAILED':return 'failed';
  case 'CANCELLED':return 'cancelled';
  default:return 'review';
 }
}
export function taskTimeline(attempts:ResultAttempt[]){
 const groups:Record<TaskFilter,ResultAttempt[]>={recent:[],active:[],review:[],failed:[],done:[],cancelled:[],draft:[]};
 const timed=attempts.map(row=>({row,at:Date.parse(row.dispatch_started_at||'')||Date.parse(row.created_at||'')||0}));
 for(const {row} of timed.sort((a,b)=>b.at-a.at)){
  const group=bucket(row.state);
  groups[group].push(row);
  if(group!=='draft')groups.recent.push(row);
 }
 return groups;
}
