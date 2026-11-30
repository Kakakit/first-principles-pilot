type Metric={value:number;source:{file:string;line?:number}}|null;
type Report={project_id:string;batch_id:string;run_id:string;members:{name:string;formula:string|null;steps:{
  label:string;stage:string;plan_state:string;attempt_state:string|null;scheduler_state?:string;host?:string;job_id?:string;
  program_done:boolean|null;electronic:boolean|null;ionic:boolean|null;energy:Metric;energy_per_atom:Metric;
  reason?:string;metrics_error?:string;attempt_id:string|null;node_id:string
}[]}[]};
function field(value:unknown){
  if(value===null||value===undefined)return '';
  if(typeof value==='number')return String(value);
  let text=String(value);
  if(/^[\s]*[=+@-]/.test(text)||/^[\r\t\n]/.test(text))text="'"+text;
  return '"'+text.replaceAll('"','""')+'"';
}
export function batchResultCsv(report:Report){
  const rows:unknown[][]=[['材料','化学式','步骤','阶段','计划状态','运行状态','调度状态','服务器','作业号','程序结束证据','电子收敛证据','离子收敛证据','总自由能 TOTEN (eV/cell)','每原子自由能 (eV/atom)','能量来源文件','等待或异常原因','项目 ID','批次 ID','计划 ID','节点 ID','运行 ID']];
  const evidence=(v:boolean|null)=>v===true?'有':v===false?'未见':'待核验';
  for(const member of report.members)for(const s of member.steps)rows.push([member.name,member.formula,s.label,s.stage,s.plan_state,s.attempt_state,s.scheduler_state,s.host,s.job_id,evidence(s.program_done),evidence(s.electronic),s.stage==='relax'?evidence(s.ionic):'不适用',s.energy?.value,s.energy_per_atom?.value,s.energy?.source?.file,s.reason||s.metrics_error,report.project_id,report.batch_id,report.run_id,s.node_id,s.attempt_id]);
  return '\uFEFF'+rows.map(row=>row.map(field).join(',')).join('\r\n');
}
