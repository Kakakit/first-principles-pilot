import {useLayoutEffect,useRef,useState} from 'react';
import {ListFilter,RefreshCw} from 'lucide-react';
import {taskLabels,taskFilters,type TaskFilter,type taskTimeline} from './recentTasks';
import type {TaskDestination} from './taskNavigation';
import type {Project} from './model';
import type {ResultAttempt} from './resultWorkspace';
import {jobLocation} from './jobSearch';
import CanvasStatus from './CanvasStatus';
import RecordPlaceholder from './RecordPlaceholder';
import './recent-tasks.css';

type Groups=ReturnType<typeof taskTimeline>;
export function WorkflowTaskStrip({groups,active,choose}:{groups:Groups;active?:TaskFilter;choose:(filter:TaskFilter)=>void}){
 if(!groups.recent.length&&!groups.draft.length)return null;
 return <div className="workflow-task-strip" role="group" aria-label="筛选项目任务">
  {taskFilters.map(key=>(groups[key].length>0||key==='recent'||key===active)&&<button key={key} data-group={key}
    aria-pressed={active===key} onClick={()=>choose(key)}>{key==='recent'&&<ListFilter size={15}/>}{taskLabels[key]}<b>{groups[key].length}</b></button>)}
 </div>;
}
const timeFormat=new Intl.DateTimeFormat('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
export default function RecentTasks({project,filter,rows,reset,selected,open,refresh,loading,error}:{
 project:Project;filter:TaskFilter;rows:ResultAttempt[];reset:()=>void;selected:string;open:(route:TaskDestination)=>void;
 refresh:()=>void;loading:boolean;error:boolean;
}){
 const [limit,setLimit]=useState(25);
 const [fromLatest,setFromLatest]=useState(false);
 const current=useRef<HTMLButtonElement>(null);
 const selectedIndex=rows.findIndex(row=>row.id===selected);
 // A search can land hundreds of attempts back. Keep the initial DOM bounded.
 const start=fromLatest||selectedIndex<25?0:selectedIndex;
 const visible=start+limit;
 useLayoutEffect(()=>{
  const card=current.current;
  const scroller=card?.closest('.workflow-inspector-scroll');
  if(card&&scroller&&card.getBoundingClientRect().bottom>scroller.getBoundingClientRect().bottom){
   scroller.scrollTop+=card.getBoundingClientRect().top-scroller.getBoundingClientRect().top-60;
  }
 },[selected,selectedIndex>=0]);
 return <section className="recent-project-tasks" aria-label="项目计算记录">
  <div className="recent-tasks-heading"><strong>{taskLabels[filter]} · {rows.length}</strong>
   {filter!=='recent'&&<button className="text-button" onClick={reset}>清除筛选</button>}
   <button className="icon-btn" aria-label="刷新本机项目记录" title="刷新本机项目记录" disabled={loading} onClick={refresh}><RefreshCw size={15}/></button>
  </div>
  {error&&<p role="alert" className="summary-warning">本机记录暂不可读，请重试刷新。</p>}
  {!rows.length&&(loading?<RecordPlaceholder layout="list" label="正在读取计算记录"/>:!error&&<p className="summary-muted">{filter==='recent'?'本项目暂无已提交的计算。':'当前筛选下没有记录。'}</p>)}
  {start>0&&<button className="text-button" onClick={()=>{setFromLatest(true);setLimit(25);}}>返回最新提交（前面还有 {start} 条）</button>}
  {rows.slice(start,visible).map(row=>{
   const target=jobLocation([project],row.project_id?row:{...row,project_id:project.id});
   const name=project.nodes.find(n=>n.id===target?.route.nodeId)?.data.label||row.stage_slug||'原节点已移除';
   const note=row.parameter_summary?'Case '+(Number(row.case_index??0)+1)+' · '+row.parameter_summary:row.input_note?.trim()||'';
   const at=new Date(row.dispatch_started_at||row.created_at||'');
   const host=[row.job_id?'#'+row.job_id:'',row.config?.alias].filter(Boolean).join(' · ');
   return <button className="recent-task" key={row.id} ref={selected===row.id?current:null} disabled={!target} aria-current={selected===row.id?'true':undefined}
     title={target?[target.path,note,host,target.route.page==='run'?'打开运行记录':'查看计算结果'].filter(Boolean).join(' · '):'原节点已移除，无法跳转'}
     onClick={()=>target&&open(target.route)}>
    <span><strong>{note||name}</strong><CanvasStatus state={row.state}/></span>
    {(selected===row.id||note&&name!==note)&&<small>{selected===row.id&&<b>当前查看</b>}{note&&name!==note&&name}</small>}
    <span><small>{host||'暂无作业号'}</small>{Number.isFinite(at.getTime())&&<time title={(row.dispatch_started_at?'提交于 ':'创建于 ')+at.toLocaleString()}>{timeFormat.format(at)}</time>}</span>
   </button>;
  })}
  {rows.length>visible&&<button className="text-button" onClick={()=>setLimit(n=>n+25)}>显示更多（剩余 {rows.length-visible} 条）</button>}
 </section>;
}
