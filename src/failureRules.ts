// A completed SCF can still miss electronic convergence. Ionic convergence
// only applies to relaxation, even if a static run reports a false marker.
export function needsFailureReview(run:{state:string;path_schema?:string;job_id?:string|null;evidence?:Record<string,unknown>},stage?:string){
 if(run.path_schema==='fpilot.external-vasp.v1')return false;
 if(run.state==='FAILED'||run.state==='UNKNOWN')return true;
 if(run.state!=='COMPLETED'||!run.job_id||(stage!=='scf'&&stage!=='relax'))return false;
 const e=run.evidence;
 return (e?.ediff_source==='OSZICAR_NUMERIC'&&e.ediff_reached===false)||
  (stage==='relax'&&e?.ediff_reached===true&&(e.ionic_converged??e.ionic_accuracy)===false);
}

export const causes={disentangle:'解纠缠达到迭代上限',localize:'局域化达到迭代上限',nelm:'电子未收敛，达到 NELM',nsw:'离子未收敛，达到 NSW',zbrent:'ZBRENT 致命错误',timeout:'调度器确认超时',node:'节点故障',memory:'内存不足',failed:'其他执行失败',keyword:'指定日志关键词'};
export const restarts={checkpoint:'从本次 .chk 副本续算',keep:'沿用原输入来源',new:'从原结构重算电子态',structure:'仅继承结构',charge:'结构 + CHGCAR',both:'结构 + CHGCAR + WAVECAR'};
export type Rule={
 id:string;name:string;enabled:boolean;stage:string;server:string;project_id:string;node_id:string;
 cause:keyof typeof causes;keyword:string;condition:string;action:'review'|'notify';patch:string;
 restart:keyof typeof restarts;walltime:string;node:string;cores:number;limit:number;exhausted:'stop'|'next';
};
export type Plan={id:string;name:string;limit:number;rules:Rule[]};
export type Library={plans:Plan[];revision:string};
export type MatchRow={
 cause?:string;
 item_id:string;attempt_id?:string;job_id?:string;label:string;state:string;stage:string;reason:string;
 matches?:string[];rule?:Rule;used?:number;decision:'manual'|'notify'|'review';stop?:string;
 facts?:Record<string,string|boolean|number|null>;history?:{name:string;attempt_id:string}[];
};
export type RulePreview={selection:Plan;rule_id:string;attempt_id:string;item_id:string};
export const newPlan=():Plan=>({id:crypto.randomUUID(),name:'新方案',limit:2,rules:[]});
export const newRule=():Rule=>({id:crypto.randomUUID(),name:'新规则',enabled:true,stage:'*',server:'',project_id:'',node_id:'',cause:'nelm',keyword:'',condition:'',action:'review',patch:'',restart:'keep',walltime:'',node:'',cores:0,limit:1,exhausted:'stop'});
export function describeRule(rule:Rule){
 if(rule.action==='notify')return '仅提醒';
 return [restarts[rule.restart],rule.patch,rule.node,rule.cores?rule.cores+' 核':'',rule.walltime].filter(Boolean).join(' · ');
}
export function moveRule(rules:Rule[],from:number,to:number){
 if(from<0||to<0||from>=rules.length||to>=rules.length||from===to)return rules;
 const ordered=rules.slice();
 ordered.splice(to,0,...ordered.splice(from,1));
 return ordered;
}
export function groupRows(rows:MatchRow[]){
 const groups=new Map<string,MatchRow[]>();
 for(const row of rows){
  const key=row.reason+' · '+(row.rule?.name||'需核查');
  const group=groups.get(key)??[];
  group.push(row);groups.set(key,group);
 }
 return Array.from(groups);
}

export type AutoOptions={confirm:true;rule_ids:string[];budget:number;threshold:number;priority:'original'|'recovery';allow_restart:boolean};
export type Selection={id:string;plan?:Plan;automatic?:AutoOptions};
export type AutoStatus={grant:AutoOptions&{id:string};state:'ACTIVE'|'FINISHED'|'PAUSED'|'TRIPPED'|'REVOKED'|'UNAVAILABLE';used:number;paused?:boolean;
 events:{at:string;message:string}[];blocked:Record<string,string>;reservations:{parent:string;operation:string;attempt:string;rule:string;state:string;reason?:string}[]};
export const autoLabel={ACTIVE:'已授权',FINISHED:'已结束',PAUSED:'已暂停',TRIPPED:'同类失败过多，已暂停',REVOKED:'已撤销',UNAVAILABLE:'本机无有效授权'};
export function selectedRules(plan:Plan,options:AutoOptions){
 return plan.rules.filter(r=>options.rule_ids.includes(r.id));
}
export function needsFiles(rules:Rule[]){return rules.some(r=>!['keep','new'].includes(r.restart));}
export function grantError(value:Selection|undefined,id:string){
 if(!value||value.id!==id||!value.automatic)return '';
 const a=value.automatic;
 if(!value.plan||!a.rule_ids.length)return '请勾选至少一条重算规则。';
 const rules=selectedRules(value.plan,a);
 if(rules.length!==a.rule_ids.length||rules.some(r=>!r.enabled||r.action!=='review'))return '请重新选择已启用的重算规则。';
 if(!Number.isInteger(a.budget)||a.budget<1||a.budget>1000)return '整批追加次数应为 1–1000 的整数。';
 if(!Number.isInteger(a.threshold)||a.threshold<2||a.threshold>1000)return '暂停阈值应为 2–1000 的整数。';
 if(needsFiles(rules)&&!a.allow_restart)return '复用异常运行文件需要额外确认。';
 return '';
}
