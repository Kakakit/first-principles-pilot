import {comparisonEvidence} from './contentEvidence';
import DisclosureLabel from './DisclosureLabel';
import {attemptLabel} from './humanLabels';
import {errorMessage,requestJson} from './apiClient';
import {trendSegments} from './resultTrend';
import LatticeComparison from './LatticeComparison';
import {latticeMetrics,isLatticeMetric,latticeVerified} from './latticeMetrics';
import type {LatticeMetrics} from './latticeMetrics';
import {statusLabel} from './statusLabels';
import {lazy,Suspense,useEffect,useRef,useState} from 'react';
import {inputDifferences,comparisonModel,formatValue} from './resultWorkspace';
import type {FrozenInput} from './resultWorkspace';
import RemoteProgress from './RemoteProgress';
import AttemptNotes from './AttemptNotes';
import type {Project} from './model';
const AnalysisDatasetRegister=lazy(()=>import('./AnalysisDatasetRegister'));
const ExtensionPanel=lazy(()=>import('./ExtensionPanel'));

type Attempt={kind?:string;path_schema?:string;id:string;node_id:string;owner_node_id?:string;execution_scope?:string;parameter_summary?:string;state:string;job_id?:string;config?:{alias?:string;name?:string};input_note?:string|null;chain_run_id?:string;created_at?:string};
type Case={id:string;index:number;state:string;attempt_id?:string|null;parameters:{key:string;value:string}[]};
type Batch={id:string;scan_node_id:string;stage:string;state:string;cases:Case[];promotion?:{case_id:string;attempt_id:string}};
type Scalar={value:number;unit:string;source:{file:string;sha256:string;host:string;method:string;line?:number}}|null;
type Row={input?:FrozenInput;attempt_id:string;node_id:string;stage?:string;potcar_sha256?:string;model_sha256?:string;cell_composition_sha256?:string;geometry_sha256?:string;state:string;job_id?:string;scheduler_state?:string;program_done:boolean;ediff_reached?:boolean;scientific_validation:string;metrics?:LatticeMetrics&{energy:Scalar;energy_per_atom:Scalar;magnetization:Scalar;elapsed:Scalar;ionic_converged?:boolean|null;atoms?:number}|null;error?:string|null};
type Analysis={id:string;state:string;created_at:string;same_branch_status?:string;error?:string};
const api=requestJson;
const scalarMetrics=[['energy','总能 / eV/cell'],['energy_per_atom','每原子能 / eV/atom'],['magnetization','晶胞磁矩 / μB/cell'],['elapsed','运行时间 / s']] as const;
const metrics=[...scalarMetrics,...latticeMetrics.map(([key,name,unit])=>[key,name+' / '+unit] as const)];

export default function CompareResults({project,initialAttemptId,comparisonNodes,baselineId,consumeComparison}:{consumeComparison?:(base:string,run:string)=>boolean;baselineId?:string;project:Project;comparisonNodes?:string;initialAttemptId?:string}){
 const canvasIds=comparisonNodes?.split(',').filter(Boolean).slice(0,64)||[];
 const [canvasRows,setCanvasRows]=useState<Attempt[]>([]);
 const initialized=useRef(false);
 const owner=(r:Attempt)=>r.owner_node_id||r.execution_scope||r.node_id;
 const options=(nodeId:string,records:Attempt[])=>records.filter(r=>owner(r)===nodeId&&r.kind!=='wannier90'&&r.kind!=='program');
 const [cursor,setCursor]=useState<string|null>(null);
 const [attempts,setAttempts]=useState<Attempt[]>([]),[batches,setBatches]=useState<Batch[]>([]),[selected,setSelected]=useState<string[]>([]),[rows,setRows]=useState<Row[]>([]);
 const [metric,setMetric]=useState<(typeof metrics)[number][0]>('energy_per_atom'),[reference,setReference]=useState(''),[analyses,setAnalyses]=useState<Analysis[]>([]);
 const [search,setSearch]=useState(''),[filterState,setFilterState]=useState('all'),[rowsFor,setRowsFor]=useState('');
 const identity=JSON.stringify([project.id,selected]),current=useRef(identity),live=useRef(true),reading=useRef(false),projectCurrent=useRef(project.id);current.current=identity;projectCurrent.current=project.id;
 const [retry,setRetry]=useState<(()=>void)|null>(null);
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 const load=async()=>{const projectId=project.id;const [a,b,c]=await Promise.all([api(`/api/execution?project_id=${encodeURIComponent(project.id)}&view=summary&limit=50`),api(`/api/scans?project_id=${encodeURIComponent(project.id)}&view=summary`),api(`/api/local-analyses?project_id=${encodeURIComponent(project.id)}`)]);if(!live.current||projectId!==projectCurrent.current)return;const items:Attempt[]=a.items.filter((item:Attempt)=>item.node_id);
 if(comparisonNodes){
   const data=await api('/api/projects/'+encodeURIComponent(projectId)+'/task-summary');
   if(!live.current||projectId!==projectCurrent.current)return;
   const records=(data.attempts as Attempt[]).filter(r=>canvasIds.includes(owner(r))).sort((a,b)=>(b.created_at||'').localeCompare(a.created_at||''));
   setCanvasRows(records);
   for(const row of records)if(!items.some(r=>r.id===row.id))items.push(row);
   if(!initialized.current){
     initialized.current=true;
     if(baselineId){
       const exact=[baselineId,initialAttemptId];
       setSelected(canvasIds.flatMap((id,i)=>options(id,records).find(r=>r.id===exact[i]&&r.state==='COMPLETED')?.id||[]));
     }else setSelected(canvasIds.flatMap(id=>options(id,records).find(r=>r.state==='COMPLETED')?.id||[]));
   }
 }
 if(!comparisonNodes&&initialAttemptId&&!items.some(item=>item.id===initialAttemptId)){
  const row=await api('/api/execution/'+encodeURIComponent(initialAttemptId)+'?project_id='+encodeURIComponent(projectId));
  if(!live.current||projectId!==projectCurrent.current)return;
  items.unshift(row);
 }
 setAttempts(items);setCursor(a.next_cursor);setBatches(b.batches);setAnalyses(c.analyses);};
 const refresh=()=>{const projectId=project.id;void load().catch(e=>{if(live.current&&projectId===projectCurrent.current){setError(errorMessage(e));setRetry(()=>refresh);}});};
 useEffect(()=>{live.current=true;if(!comparisonNodes)setSelected(initialAttemptId?[initialAttemptId]:[]);setAttempts([]);setBatches([]);setAnalyses([]);setReference('');refresh();return()=>{live.current=false;};},[project.id,comparisonNodes,comparisonNodes?undefined:initialAttemptId]);
 useEffect(()=>{setRows([]);setRowsFor('');setError('');setRetry(null);},[identity]);
 const toggle=(id:string)=>setSelected(old=>old.includes(id)?old.filter(x=>x!==id):old.length>=64?old:[...old,id]);
 const compare=async()=>{if(reading.current)return;reading.current=true;const signature=identity;setBusy(true);setError('');setRetry(null);try{const data=await api('/api/results/compare',{project_id:project.id,attempt_ids:selected});if(live.current&&signature===current.current){setRows(data.rows);setRowsFor(signature);}}catch(e){if(live.current&&signature===current.current){setError(errorMessage(e));setRetry(()=>()=>void compare());}}finally{reading.current=false;if(live.current)setBusy(false);}};
 useEffect(()=>{
   if(baselineId&&initialAttemptId&&selected.length===2&&selected[0]===baselineId&&selected[1]===initialAttemptId&&consumeComparison?.(baselineId,initialAttemptId)){
     void compare();
   }
 },[identity,baselineId,initialAttemptId]);
 const displayed=rowsFor===identity?rows:[];
 const differences=inputDifferences(displayed.map(r=>r.input||{parameters:{},files:{},warning:'未记录冻结输入'}));
 const changedTags=['GGA','METAGGA','LHFCALC','AEXX','HFSCREEN','ISPIN','MAGMOM','LSORBIT','LNONCOLLINEAR','SAXIS','LDAU','LDAUTYPE','LDAUL','LDAUU','LDAUJ','ENCUT','EDIFF','EDIFFG','ISIF','IBRION','NSW','ISMEAR','SIGMA'].filter(tag=>new Set(displayed.map(r=>r.input?.parameters[tag]||'未设置')).size>1);
 const active=displayed.map((r,index)=>({index,value:r.metrics?.[metric]?.value,row:r})).filter((r):r is {index:number;value:number;row:Row}=>typeof r.value==='number'&&Number.isFinite(r.value));
 const segments=trendSegments(displayed.map(row=>({...row,model_sha256:comparisonModel(row.input,row.model_sha256,row.metrics?.atoms)})),metric);
 const min=active.length?Math.min(...active.map(r=>r.value)):0,max=active.length?Math.max(...active.map(r=>r.value)):1,span=max-min||1;
 return <section className="node-results compare-results"><div className="handoff-heading"><div><h2>多个计算结果比较</h2></div><button className="button" onClick={refresh}>刷新列表</button>{cursor&&<button className="button" onClick={async()=>{try{const value=await api(`/api/execution?project_id=${encodeURIComponent(project.id)}&view=summary&limit=50&cursor=${encodeURIComponent(cursor)}`);setAttempts(old=>[...old,...value.items.filter((item:Attempt)=>item.node_id&&!old.some(a=>a.id===item.id))]);setCursor(value.next_cursor);}catch(e){setError(errorMessage(e));}}}>再加载 50 条记录</button>}</div>
  <section className="input-submit-card"><h3>1. 选择结果</h3>{comparisonNodes&&<div className="canvas-compare-records">{canvasIds.map(id=>{
   const records=options(id,canvasRows),completed=records.filter(r=>r.state==='COMPLETED'),chosen=completed.find(r=>selected.includes(r.id));
   const exact=baselineId?(id===canvasIds[0]?baselineId:initialAttemptId):undefined;
   return <label key={id}>{baselineId?(id===canvasIds[0]?'原计算 · ':'对照计算 · '):''}{project.nodes.find(n=>n.id===id)?.data.label||'历史节点'}
     <select value={chosen?.id||''} onChange={e=>{const next=e.target.value;setSelected(old=>[...old.filter(key=>!records.some(r=>r.id===key)),...(next?[next]:[])]);}}>
       <option value="">{completed.length?'跳过此节点':'没有可比较的已完成运行'}</option>
       {completed.map(r=><option key={r.id} value={r.id}>{attemptLabel(r,project)} · {r.created_at?.slice(0,16).replace('T',' ')}</option>)}
     </select>{exact&&initialized.current&&!completed.some(r=>r.id===exact)&&<small>原选运行已不可用，请手动选择。</small>}{records[0]&&records[0].state!=='COMPLETED'&&<small>最近一次：{statusLabel(records[0].state)}</small>}
   </label>;
 })}</div>}<div className="filter-bar"><label>搜索结果<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="备注、作业名称、节点、主机、job ID"/></label><label>运行状态<select value={filterState} onChange={e=>setFilterState(e.target.value)}><option value="all">全部状态</option>{[...new Set(attempts.map(a=>a.state))].map(state=><option key={state} value={state}>{statusLabel(state)}</option>)}</select></label></div>{batches.map(batch=><details key={batch.id}><DisclosureLabel>参数迭代 {project.nodes.find(n=>n.id===batch.scan_node_id)?.data.label||'参数迭代'} · {statusLabel(batch.state)} · {batch.cases.length} case</DisclosureLabel><button className="button" onClick={()=>setSelected(batch.cases.map(c=>c.attempt_id).filter((id):id is string=>Boolean(id)).slice(0,64))}>选择本批次已有记录</button>{batch.cases.map(item=><p key={item.id}>case {item.index+1} · {item.parameters.map(p=>`${p.key}=${p.value}`).join('，')} · {statusLabel(item.state)}{item.attempt_id&&<label><input type="checkbox" checked={selected.includes(item.attempt_id)} onChange={()=>toggle(item.attempt_id!)}/>加入比较</label>}{batch.promotion?.case_id===item.id&&<strong> · 历史采用记录</strong>}</p>)}</details>)}<details open={comparisonNodes?undefined:true} className="comparison-picker"><DisclosureLabel>普通计算与扫描记录</DisclosureLabel>{attempts.filter(item=>item.kind!=='wannier90'&&(filterState==='all'||filterState===item.state)&&`${project.nodes.find(n=>n.id===(item.owner_node_id||item.execution_scope||item.node_id))?.data.label} ${item.job_id||item.id} ${item.config?.alias} ${item.config?.name||''} ${attemptLabel(item,project,true)}`.toLowerCase().includes(search.toLowerCase())).map(item=><label key={item.id} title={attemptLabel(item,project,true)}><input type="checkbox" aria-label={'加入比较 '+(item.job_id||item.id)} checked={selected.includes(item.id)} onChange={()=>toggle(item.id)}/><span>{attemptLabel(item,project)}{item.config?.alias&&<> · {item.config.alias}</>}</span></label>)}</details><div className="comparison-actions"><span>已选 {selected.length} / 64 项</span><button className="button" disabled={!selected.length} onClick={()=>setSelected([])}>清空选择</button><button className="button primary" disabled={busy||!selected.length} onClick={compare}>读取并比较指标</button></div>{error&&<div role="alert" className="action-error"><p>{error}</p>{retry&&<button className="button" onClick={retry}>重试当前读取</button>}</div>}{busy&&<RemoteProgress label="正在读取比较指标"/>}</section>
  {displayed.length>0&&<section className="input-submit-card"><h3>2. 核对实际输入差异</h3>{differences.length?differences.map((note,i)=><p className="handoff-warning" key={i}>{note}</p>):<p>已记录字段未见差异；这不替代物理可比性判断。</p>}{changedTags.length>0&&<div className="atoms-scroll"><table><thead><tr><th>字段</th>{displayed.map(r=><th key={r.attempt_id}>{r.job_id||'未提交'}</th>)}</tr></thead><tbody>{changedTags.map(tag=><tr key={tag}><th>{tag}</th>{displayed.map(r=><td key={r.attempt_id}>{r.input?.parameters[tag]||'未设置'}</td>)}</tr>)}</tbody></table></div>}<h3>3. 状态与指标</h3><div className="atoms-scroll"><table><thead><tr><th>结果</th><th>阶段</th><th>调度</th><th>程序</th><th>电子收敛</th><th>科学审核</th>{scalarMetrics.map(([key,label])=><th key={key}>{label}</th>)}</tr></thead><tbody>{displayed.map(row=><tr key={row.attempt_id}><td>{row.job_id||'未提交'}</td><td>{row.stage||'未知'}</td><td>{statusLabel(row.scheduler_state||row.state)}</td><td>{row.program_done?'结束':'未确认'}</td><td>{row.ediff_reached===true?'已见':row.ediff_reached===false?'未见':'未检查'}</td><td>{statusLabel(row.scientific_validation)}</td>{scalarMetrics.map(([key])=><td key={key}>{formatValue(row.metrics?.[key]?.value)}</td>)}</tr>)}</tbody></table></div>{new Set(displayed.map(r=>r.stage)).size>1&&<p role="note">所选结果跨计算阶段，能量差不能直接解释为参数收敛。</p>}{displayed.length>1&&<p>所选运行的输入比较：结构 {comparisonEvidence(displayed.map(r=>r.geometry_sha256))} · 赝势 {comparisonEvidence(displayed.map(r=>r.potcar_sha256))} · 物理模型 {comparisonEvidence(displayed.map(r=>r.model_sha256))}</p>}{comparisonEvidence(displayed.map(r=>r.potcar_sha256))==='有差异'&&<p role="note">所选结果的 POTCAR 不同，请先核对可比性。</p>}{comparisonEvidence(displayed.map(r=>r.model_sha256))==='有差异'&&<p role="note">所选结果采用不同的泛函、磁性或 U/J 模型；不自动排序物理优劣。</p>}{displayed.map(row=><details key={row.attempt_id}><DisclosureLabel>{row.job_id||'未提交'} · 来源与备注 {row.error&&'· 指标读取失败'}</DisclosureLabel>{row.error&&<p role="alert">{row.error}</p>}{metrics.map(([key,label])=>{const value=row.metrics?.[key];return value&&<p key={key}>{label}：{value.value} {value.unit} · {value.source.host}/{value.source.file}{value.source.line&&` · 晶格头第 ${value.source.line} 行`}{isLatticeMetric(key)&&` · ${value.source.method}`}</p>;})}<AttemptNotes id={row.attempt_id}/></details>)}<LatticeComparison rows={displayed} labels={Object.fromEntries(project.nodes.map(node=>[node.id,node.data.label]))}/><label>趋势指标<select value={metric} onChange={e=>setMetric(e.target.value as typeof metric)}>{metrics.map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>{active.length>0&&<svg viewBox="0 0 720 230" role="img" aria-label="所选结果指标趋势" className="comparison-chart"><text x="10" y="25" fontSize="13">最大 {formatValue(max)} · 最小 {formatValue(min)} · {metrics.find(m=>m[0]===metric)?.[1]}</text><line x1="45" y1="190" x2="700" y2="190" stroke="currentColor"/>{active.map(({index,value,row})=>{const x=55+index*630/Math.max(displayed.length-1,1),y=180-(value-min)/span*150;return <g key={row.attempt_id}><circle cx={x} cy={y} r="5" fill={(isLatticeMetric(metric)?latticeVerified(row):row.program_done&&row.ediff_reached===true)?"#347ac1":"#b56c4c"}/><text x={x} y="210" textAnchor="middle" fontSize="13">{index+1}</text><title>{row.job_id||'未提交'} · {value}</title></g>;})}{segments.map((segment,index)=><polyline key={index} fill="none" stroke="#347ac1" strokeWidth="2" points={segment.map(point=>`${55+point.index*630/Math.max(displayed.length-1,1)},${180-(point.value-min)/span*150}`).join(' ')}/>)}</svg>}<p>横轴为所选结果顺序，序号对应上表；下拉框可选择 a、b、c、夹角或体积。缺失值不补零，收敛尚未确认的点用棕色表示。{isLatticeMetric(metric)?'晶格趋势允许比较不同 U/J 等参数；仅连接相邻、同阶段、同晶胞化学组成和赝势且收敛证据完整的结果。请确认晶胞表示与轴序一致；优化任务还须有离子收敛证据。':'不同 U/J 对应不同模型；能量曲线只连接同模型的已收敛结果，不自动判定最优 U。'}</p></section>}
  <section className="input-submit-card"><h3>多个结果后处理</h3><label>第一个来源<select aria-label="后处理第一个来源" value={reference} onChange={e=>setReference(e.target.value)}><option value="">请选择</option>{attempts.filter(a=>a.path_schema==='fpilot.remote-attempt-path'||a.path_schema==='fpilot.external-vasp.v1').map(a=><option key={a.id} value={a.id} title={attemptLabel(a,project,true)}>{attemptLabel(a,project)} · {a.config?.alias}</option>)}</select></label>{reference&&<Suspense fallback={<RemoteProgress label="正在载入多结果后处理"/>}><ExtensionPanel key={reference} source={{kind:'attempt',attempt_id:reference}} projectId={project.id}/></Suspense>}</section>
  {analyses.length>0&&<section className="input-submit-card"><h3>历史极化报告（旧协议）</h3>{analyses.map(a=><div key={a.id}>{a.created_at} · {a.state} · 同分支证明 {a.same_branch_status||'未建立'} {a.state==='COMPLETED'&&<a href={`/api/local-analyses/${a.id}/files/polarization.json`}>查看 JSON</a>}<AnalysisDatasetRegister kind="local" sourceId={a.id} state={a.state}/>{a.error}</div>)}</section>}
 </section>;
}
