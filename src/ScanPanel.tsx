import {createPortal} from 'react-dom';
import {restoredHost} from './submissionDefaults';
import DisclosureLabel from './DisclosureLabel';
import ManifestExport from './ManifestExport';
import ContinueScan from './ContinueScan';
import type {ContinuationCreated} from './scanContinuation';
import {taskSummary} from './taskSummary';
import {FailureReview,PlanPicker} from './FailureReview';
import {AutoForm,GrantSummary} from './AutoRecovery';
import {grantError,type Selection} from './failureRules';
import TaskRecovery from './TaskRecovery';
import {independentScan,calculationKind,splitScanValues,scanRequestDimension,meshDraftText,type ScanDimension as Dimension} from './scanNodes';
import CancelTask from './CancelTask';
import ProgramAdaptation from './ProgramAdaptation';
import {useContext} from 'react';
import {RunPreferenceContext,useSubmissionDraft} from './useSubmissionDraft';
import {sameCapacityTarget} from './executionUi';
import WannierScanPanel from './WannierScanPanel';
import type {WindowDraft,WindowAdoption} from './windowScan';
import CandidateNodePool from './CandidateNodePool';
import {poolNodes,fullNodeCandidates,capacityWait} from './candidatePool';
import {openSettings} from './submissionDefaults';
import SourcePanel from './SourcePanel';
import type {SourceDraft} from './SourcePanel';
import SubmitConfirmation from './SubmitConfirmation';
import HistoryList from './HistoryList';
import {DeleteRecord,RecycleBin} from './RecordCleanup';
import {errorMessage,requestJson} from './apiClient';
import RemoteProgress from './RemoteProgress';
import {statusLabel} from './statusLabels';
import {scanCasePhase} from './scanDispatch';
import type {ScanProgress} from './scanDispatch';
import {useScanProgress} from './useScanProgress';
import {useEffect,useRef,useState} from 'react';
import ServerPanel from './ServerPanel';
import type {ServerConfig,RegisteredProfile,ServerProbe,ServerPreview} from './executionUi';
import type {Project,Step} from './model';
import {definitions,knownTags} from './parameters';

type Geometry={volume_before_A3:number;volume_A3:number;volume_ratio:number;length_factor:number;scale:number[];baseline_source?:{job_id?:string;file:string}};
type Case={continued_from?:{index:number;job_id?:string};structure_source?:{volume_A3:number};geometry?:Geometry;id?:string;index:number;parameters:{kind:string;key:string;value:string}[];input_hashes:Record<string,string>;input_diff?:Record<string,string>;errors:string[];warnings:string[];state?:string;attempt_id?:string|null;job_id?:string|null;note?:string;retry_count?:number};
type Batch=ScanProgress&{failure_policy?:unknown;source_config?:ServerConfig;reason?:string;requires_ncl?:boolean;waiting_reason?:string;scan_node_id:string;base_node_id:string;stage:string;case_table_hash:string;cases:Case[];authorization?:{config:ServerConfig;node?:string;reason:string;candidates?:{node:string;cores:number}[];max_parallel?:number;preview_profile?:Record<string,unknown>};blocker?:string};
type Preview={case_count:number;ready:boolean;cases:Case[];definition_hash:string};
const api=requestJson;
const tagLabels=new Map(definitions.map(d=>[d.tag,d.label]));
const incarTags=[...new Set([...knownTags,...tagLabels.keys()])].filter(tag=>tag!=='XC_FUNCTIONAL').sort();
const empty=():Dimension=>({kind:'incar',tag:'ENCUT',start:'400',end:'600',step:'50'});
const stateLabel=(state?:string)=>state?statusLabel(state):'预览';

function VaspScanPanel({reviewFooter,project,scanNode,onDraft,view,onReview,onConfigure,onSource,onContinuationCreated}:{reviewFooter?:HTMLDivElement|null;onContinuationCreated?:(result:ContinuationCreated)=>void;onSource?:(value:SourceDraft)=>void;view?:'config'|'run';onReview?:()=>void;onConfigure?:()=>void;project:Project;scanNode:Step;onDraft:(dimensions:Dimension[],reason:string)=>void}){
 const parentId=independentScan(scanNode)?scanNode.id:project.edges.find(e=>e.target===scanNode.id)?.source||'';
 const parent=project.nodes.find(n=>n.id===parentId);
 const continuationId=typeof scanNode.data.continuationBatchId==='string'?scanNode.data.continuationBatchId:'';
 const saved=scanNode.data.scanDraft as {dimensions?:Dimension[];reason?:string}|undefined;
 const [selection,setSelection]=useState<Selection>();
 const [confirmOpen,setConfirmOpen]=useState(false);
 const [dimensions,setDimensions]=useState<Dimension[]>(saved?.dimensions?.length?saved.dimensions:[empty()]);
 const [reason,setReason]=useState(saved?.reason||''),[checked,setPreview]=useState<{result:Preview;project:Project;dimensions:Dimension[];reason:string}|null>(null),[batch,setBatch]=useSubmissionDraft<Batch|null>('scan:'+project.id+':'+scanNode.id+':batch',null),[batches,setBatches]=useState<Batch[]>([]);
 // A late response from an earlier baseline cannot enable freezing the new inputs.
 const preview=checked?.project===project&&checked.dimensions===dimensions&&checked.reason===reason?checked.result:null;
 const caseHeading=useRef<HTMLHeadingElement>(null);
 useEffect(()=>{if(preview)caseHeading.current?.scrollIntoView({block:'start'});},[preview]);
 const progress=useScanProgress(project.id,scanNode.id,batch,setBatch,setBatches);
 const draftKey='scan:'+project.id+':'+scanNode.id;
 const preferences=useContext(RunPreferenceContext);
 const [config,setConfig]=useSubmissionDraft<ServerConfig|null>(draftKey+':config',null),[profiles,setProfiles]=useState<RegisteredProfile[]>([]),[probe,setProbe]=useSubmissionDraft<ServerProbe|null>(draftKey+':probe',null),[resource,setResource]=useState<ServerPreview|null>(null);
 const [pool,setPool]=useSubmissionDraft<string[]>(draftKey+':pool',[]),[maxParallel,setMaxParallel]=useSubmissionDraft<number|''>(draftKey+':maxParallel',1),[scripts,setScripts]=useState<Record<string,ServerPreview>>({});
 const [limits,setLimits]=useState<{max_inflight_total:number;max_inflight_per_host:number;max_cores_per_host:number|null}|null>(null);
 const [busy,setBusy]=useState(false),[busyStep,setBusyStep]=useState(''),[error,setError]=useState(''),[status,setStatus]=useState('');
 const [loadError,setLoadError]=useState('');
 const load=async()=>{
  const [server,history,control]=await Promise.all([api('/api/server'),api(`/api/scans?project_id=${encodeURIComponent(project.id)}`),api('/api/execution-control')]);
  setLoadError('');
  const continued=history.batches.find((item:Batch)=>item.id===continuationId);
  setLimits(control.settings);setConfig(old=>{
   return old||continued?.source_config||restoredHost(server.config,server.registered_profiles||[],preferences?.get(draftKey+':alias',''));});setProfiles(server.registered_profiles||[]);
  setBatches(history.batches.filter((item:Batch)=>item.scan_node_id===scanNode.id));
  setBatch(old=>old?history.batches.find((item:Batch)=>item.id===old.id)||null:continued||null);
 };
 useEffect(()=>{void load().catch(e=>setLoadError(errorMessage(e)));},[project.id,scanNode.id]);
 const persist=(next:Dimension[],text=reason)=>{setDimensions(next);setError('');onDraft(next,text);setPreview(null);setBatch(null);setStatus('');};
 const mutate=(index:number,patch:Partial<Dimension>)=>persist(dimensions.map((d,i)=>i===index?{...d,...patch}:d));
 const switchKind=(index:number,kind:Dimension['kind'])=>persist(dimensions.map((d,i)=>i!==index?d:kind==='kmesh'?{kind,meshes:[[4,4,4],[6,6,6]]}:kind==='incar'?empty():kind==='poscar'?{kind,mode:'volume_ratio',start:'0.9',end:'1.1',step:'0.02'}:{kind,element:'',start:'0',end:'2',step:'0.5'}));
 const call=async(fn:()=>Promise<void>,step='正在处理参数迭代请求')=>{setBusy(true);setBusyStep(step);setError('');try{await fn();}catch(e){setError(errorMessage(e));}finally{setBusy(false);setBusyStep('');}};
 const sourceProject={...project,nodes:project.nodes.map(n=>n.id===parentId?{...n,data:{...n.data,sourceDraft:scanNode.data.sourceDraft||n.data.sourceDraft}}:n)};
 const request=()=>({project:sourceProject,scan_node_id:scanNode.id,base_node_id:parentId,dimensions:dimensions.map(scanRequestDimension),reason});
 const inspect=()=>call(async()=>{setPreview({result:await api('/api/scans/preview',request()),project,dimensions,reason});setBatch(null);},'正在生成并检查全部 case 输入');
 const freeze=()=>call(async()=>{const result=await api('/api/scans/freeze',{...request(),expected_definition_hash:preview?.definition_hash});setBatch(result);setPreview(null);setBatches(old=>[result,...old]);window.dispatchEvent(new CustomEvent('fpilot:history-changed',{detail:{kind:'scans',id:result.id,action:'freeze'}}));setStatus('已冻结全部 case；请审核服务器、脚本与来源后授权。');},'正在冻结 case 表与输入文件');
 const probeServer=(save=false)=>call(async()=>{if(!config)return;const effective=save?(await api('/api/server',{config},'PUT')).config||config:config;setConfig(effective);const report=await api('/api/server/probe',{config:effective});setProbe(report);setResource(null);setPool(old=>old.filter(name=>poolNodes(report,effective.alias).some(n=>n.NODE===name)));setScripts({});},'正在连接主机并诊断运行时与节点资源');
 const nodes=poolNodes(probe,config?.alias);
 const candidates=fullNodeCandidates(nodes,pool.filter(name=>nodes.some(n=>n.NODE===name)));
 const prepareSubmission=()=>call(async()=>{if(!batch||!config||!candidates.length)return;const value=await api(`/api/scans/${batch.id}/resources-preview`,{project_id:project.id,config,candidates});for(const c of candidates){const v=value.previews[c.node];if(!v||!(v.resource_ready||capacityWait(v))||!v.script||!v.profile)throw new Error(c.node+'：'+(v?.blockers.join('；')||'资源或运行时不可用'));}setScripts(value.previews);setConfirmOpen(true);},'正在审查候选节点与扫描批次脚本');
 const authorize=()=>call(async()=>{if(!batch||!config)return;const id=batch.id;progress.track(id);try{const result:Batch=await api(`/api/scans/${id}/authorize`,{project_id:project.id,case_table_hash:batch.case_table_hash,config,candidates,max_parallel:maxParallel,approved_previews:scripts,failure_plan:selection?.id===id?selection.plan:undefined,auto_recovery:selection?.id===id?selection.automatic:undefined});progress.accept(result);const submitted=result.cases.filter(c=>c.job_id).length;setStatus(submitted?`首批已提交 ${submitted} 个作业；其余按并行上限和原监控周期推进。`:'授权已保存并立即尝试派发；请查看资源等待或核查原因。');}catch(e){try{const result=await progress.read(id);progress.accept(result);if(result.authorization){setStatus('授权已保存，已读取原批次状态；请查看作业号及等待或核查原因。');return;}}catch{/* Keep the original batch; never retry authorization automatically. */}throw e;}finally{progress.track(null);}},'正在准备并提交首批 case');
 const action=(verb:'pause'|'resume')=>call(async()=>{if(!batch)return;setBatch(await api(`/api/scans/${batch.id}/${verb}`,{project_id:project.id}));});

 const refresh=()=>call(async()=>{if(!batch)return;progress.accept(await progress.read(batch.id));});
 const authorizationBlockers=[...(!config?['选择服务器']:[]),...(!pool.length?['选择候选计算节点']:[]),...(!probe?['检测节点']:[]),...(maxParallel===''||!Number.isInteger(maxParallel)||maxParallel<1||maxParallel>100000?['填写有效的同时运行上限']:[])];
 const currentCases=batch?.cases||preview?.cases||[];
 const geometryWarnings=[...new Set(currentCases.filter(c=>c.geometry).flatMap(c=>c.warnings.filter(w=>w.includes('固定体积 EOS'))))];
 const actions=<>
  <button className="button primary" disabled={busy||!parent} onClick={inspect}>预览全部组合与输入</button>{preview&&<span role="status">共 {preview.case_count} 个 case · {preview.ready?'输入检查通过':'有输入错误'}</span>}{preview?.ready&&<button className="button primary" disabled={busy} onClick={freeze}>冻结 case 表</button>}
 </>;
 return <section className="input-workspace scan-panel"><h2 data-config-section={continuationId?"接续批次":"迭代维度"}>{view==='run'?'参数迭代运行审阅':'参数迭代配置'}{scanNode.data.label!=='参数迭代'&&` · ${scanNode.data.label}`}</h2><p>基础计算：{parent?.data.label||'请先连接 relax 或 SCF 节点'}。每个 case 使用独立冻结输入与 attempt；当前版本最多 4 维、64 个 case。</p>
  {!(view==='run')&&!continuationId&&<div >{parent&&onSource&&<SourcePanel allowSelf={false} project={sourceProject} nodeId={parentId} scopeId={scanNode.id} onChange={onSource}/>}<section className="input-submit-card"><h3>定义与预览</h3>{dimensions.map((d,i)=><div className="scan-dimension" key={i}><label>维度 {i+1}<select value={d.kind} onChange={e=>switchKind(i,e.target.value as Dimension['kind'])}><option value="incar">INCAR tag</option><option value="u">元素 U</option><option value="j">元素 J</option><option value="kmesh">规则 k 网格</option><option value="poscar">POSCAR · 晶胞缩放 / 体积</option></select></label>{d.kind==='incar'?<label>INCAR tag<input aria-label={`INCAR tag ${i+1}`} list={`scan-incar-tags-${scanNode.id}-${i}`} value={d.tag||''} placeholder="搜索 tag / 中文名称，或直接填写" onChange={e=>mutate(i,{tag:e.target.value.toUpperCase()})}/><datalist id={`scan-incar-tags-${scanNode.id}-${i}`}>{incarTags.filter(tag=>!d.tag||tag.includes(d.tag.toUpperCase())||(tagLabels.get(tag)||'').includes(d.tag)).slice(0,40).map(tag=><option key={tag} value={tag}>{tagLabels.get(tag)||tag}</option>)}</datalist></label>:d.kind==='u'||d.kind==='j'?<label>元素<input value={d.element||''} placeholder="例如 Cr" onChange={e=>mutate(i,{element:e.target.value})}/></label>:d.kind==='poscar'?<label>缩放方式<select value={d.mode||'volume_ratio'} onChange={e=>{const mode=e.target.value as Dimension['mode'];mutate(i,{mode,...(mode==='volume'?{start:'',end:'',step:''}:{start:'0.9',end:'1.1',step:'0.02'})});}}><option value="volume_ratio">体积比 V/V₀（输出负 scale）</option><option value="volume">目标体积 / Å³（输出负 scale）</option><option value="length_scale">长度缩放因子 s</option></select></label>:null}{d.kind==='kmesh'?<label>网格列表，每行三个整数<textarea rows={4} spellCheck={false} value={meshDraftText(d)} onChange={e=>mutate(i,{meshText:e.target.value,meshes:undefined})}/></label>:<>
 <label>取值方式<select aria-label={`取值方式 ${i+1}`} value={d.sampling||'step'} onChange={e=>mutate(i,{sampling:e.target.value as Dimension['sampling'],...(e.target.value==='count'?{point_count:d.point_count??11}:{})})}><option value="step">起点 / 终点 / 步长</option>{d.kind==='poscar'&&<option value="count">起点 / 终点 / 点数</option>}<option value="list">逗号分隔列表</option></select></label>
 {d.sampling==='list'?<label>迭代值列表<input aria-label={`迭代值列表 ${i+1}`} value={(d.values||[]).join(',')} placeholder={d.kind==='incar'?'例如 400, 520 或 Normal, Fast 或 0 0 1, 1 0 0':d.kind==='poscar'?'0.9, 1, 1.1':'0, 1, 2'} onChange={e=>mutate(i,{values:splitScanValues(e.target.value)})}/></label>:<>
 {(['start','end'] as const).map(key=><label key={key}>{{start:'起点',end:'终点'}[key]}<input value={d[key]||''} onChange={e=>mutate(i,{[key]:e.target.value})}/></label>)}
 {d.kind==='poscar'&&d.sampling==='count'?<label>取样点数<input type="number" min={2} max={64} step={1} value={d.point_count??11} onChange={e=>mutate(i,{point_count:e.target.value===''?'':Number(e.target.value)})}/><small>包含起点和终点；等间隔 = (终点 − 起点) / (点数 − 1){d.start&&d.end&&Number.isFinite(Number(d.start))&&Number.isFinite(Number(d.end))&&d.point_count!==''&&(d.point_count??11)>1?` ≈ ${((Number(d.end)-Number(d.start))/((d.point_count??11)-1)).toPrecision(8)}`:''}</small></label>:<label>步长<input value={d.step||''} onChange={e=>mutate(i,{step:e.target.value})}/></label>}
 </>}
 </>} <button className="button" onClick={()=>persist(dimensions.filter((_,index)=>index!==i))} disabled={dimensions.length===1}>移除</button></div>)}<div className="submit-help">{dimensions.some(d=>d.kind==='poscar')&&<p>所有 case 从同一份生效结构独立缩放，保留原子顺序、分数坐标和约束。体积比 0.9 表示 V=0.9V₀；长度因子 0.9 表示 V=0.729V₀。目标体积填写正数，POSCAR 中写为负 scale。负 scale 指定初始体积，优化时是否保持体积仍由基础节点的 ISIF 决定。</p>}</div><button className="button" disabled={dimensions.length>=4} onClick={()=>persist([...dimensions,empty()])}>添加维度</button><label className="workbench-field-line"><span className="field-line-name">备注（选填）</span><textarea value={reason} onChange={e=>{setReason(e.target.value);onDraft(dimensions,e.target.value);setBatch(null);}}/></label>{reviewFooter?createPortal(actions,reviewFooter):reviewFooter===undefined&&actions}</section>
  </div>}
  {continuationId&&<p className="submit-help">各 case 的结构、参数与来源已逐项冻结。请在运行审阅中核对来源服务器、资源及提交范围。</p>}
  {batch?.stage==='relax'&&onContinuationCreated&&<ContinueScan key={batch.id} project={project} batchId={batch.id} onCreated={onContinuationCreated}/>}
  {geometryWarnings.map(message=><p className="submit-help" role="status" key={message}>{message}</p>)}
  {currentCases.length>0&&<section hidden={view==='run'&&batch?.state==='FROZEN'&&!continuationId} className="input-submit-card"><h3 ref={caseHeading} data-config-section="Case 表">Case 表 · {currentCases.length} 项</h3>{batch&&<ManifestExport key={batch.id} projectId={project.id} kind="batch" id={batch.id}/> }<p role="status">{taskSummary(currentCases)}</p><div className="atoms-scroll"><table><thead><tr><th>Case</th><th>扫描值</th><th>实际晶胞体积</th><th>状态</th><th>输入来源</th><th>操作</th></tr></thead><tbody>{currentCases.map(c=><tr key={c.id||c.index}><td>{c.index+1}</td><td>{c.parameters.map(p=>`${p.key}=${p.value}`).join(' · ')}</td><td>{c.geometry?<><strong>{c.geometry.volume_A3.toFixed(6)} Å³</strong><br/>V/V₀ = {c.geometry.volume_ratio.toFixed(6)}<br/>scale = {c.geometry.scale.join(' ')}<br/><small>基准 {c.geometry.volume_before_A3.toFixed(6)} Å³{c.geometry.baseline_source&&` · ${c.geometry.baseline_source.file} · ${c.geometry.baseline_source.job_id||'所选上游任务'}`}</small></>:c.structure_source?.volume_A3!==undefined?`${c.structure_source.volume_A3.toFixed(6)} Å³`:'—'}</td><td>{scanCasePhase(c.state,batch)}{c.job_id&&<div>作业号 {c.job_id}</div>}{c.note&&<p role="alert">{c.note}</p>}{c.errors.length>0&&<strong> · {c.errors.join('；')}</strong>}</td><td>{c.continued_from&&<p>来源 Case {c.continued_from.index+1} · {c.continued_from.job_id||'原运行'} · CONTCAR</p>}<details><summary>输入差异与警告（含 POSCAR）</summary>{Object.entries(c.input_diff||{}).map(([name,diff])=><pre key={name}>{diff}</pre>)}<details><summary>文件身份核验详情</summary>{Object.keys(c.input_hashes).map(name=><p key={name}>{name} · 已记录输入内容</p>)}</details>{c.warnings.map((w,j)=><p key={j}>{w}</p>)}</details></td><td>{c.attempt_id&&<span>任务已登记</span>}{batch&&batch.state!=='FROZEN'&&<CancelTask key={c.id} projectId={project.id} attemptId={c.attempt_id} batchId={batch.id} caseId={c.id} state={c.state} label={`Case ${c.index+1}`} onChanged={async()=>progress.accept(await progress.read(batch.id))}/>}{batch&&c.id&&<TaskRecovery projectId={project.id} kind="scans" targetId={batch.id} itemId={c.id} onChanged={async()=>progress.accept(await progress.read(batch.id))}/>}</td></tr>)}</tbody></table></div></section>}
  {!(view==='run')&&<div >{batch&&onReview&&<div className="configuration-next"><p>已冻结 {batch.cases.length} 个 case；下一步核对来源、资源和授权范围。</p><button className="button primary" onClick={onReview}>继续：整批运行审阅</button></div>}</div>}
  {!(view==='config')&&<div  className="simple-submit">
  {onConfigure&&<div className="run-history"><button className="button" onClick={onConfigure}>返回参数迭代配置</button></div>}
  <section className="input-submit-card"><h3>1 · 输入</h3><label className="workbench-field-line"><span className="field-line-name">冻结扫描批次</span><select value={batch?.id||''} onChange={e=>{setBatch(batches.find(b=>b.id===e.target.value)||null);setResource(null);setScripts({});}}><option value="">请选择已冻结批次</option>{batches.map(b=><option key={b.id} value={b.id}>{b.stage} · {b.cases.length} 项 · {stateLabel(b.state)}</option>)}</select></label>{!batch&&<p>在计算配置中冻结 case 表后选择此处的批次。</p>}{batch?.blocker&&<p role="alert">已暂停派发：{batch.blocker}</p>}</section>
  {batch?.state==='FROZEN'&&<><ServerPanel project={project} scopeId={scanNode.id} purpose="batch" program={batch.requires_ncl?'vasp_ncl':'vasp_std'} progressLabel={busyStep} config={config} profiles={profiles} probe={probe} preview={resource} node="" cores="" reason="" busy={busy} canProbe status={status} error={error} onConfigChange={next=>{setConfig(next);if(!sameCapacityTarget(config,next)){setProbe(null);setPool([]);}setScripts({});setResource(null);setConfirmOpen(false);}} onNodeChange={()=>{}} onCoresChange={()=>{}} onReasonChange={()=>{}} onSaveAndProbe={()=>void probeServer(true)} onProbe={()=>void probeServer()} onPreview={()=>{}} resourceExtra={<><CandidateNodePool queued={config?.resource_policy==='scheduler_queue'} nodes={nodes} selected={pool} busy={busy} onChange={next=>{setPool(next);setMaxParallel(next.length||1);setScripts({});}}/><label className="batch-parallel">本批在途上限<input aria-label="本批在途上限" type="number" min="1" max={100000} value={maxParallel} disabled={busy} onChange={e=>{setMaxParallel(Number(e.target.value));setScripts({});}}/></label><p className="submit-help">已选 {pool.length} 个节点；本批最多 {maxParallel} 项同时在途。{limits&&`当前全局总量 ${limits.max_inflight_total??'不限'} 项，每主机 ${limits.max_inflight_per_host??'不限'} 项${limits.max_cores_per_host?`，核数上限 ${limits.max_cores_per_host}`:''}；实际执行取各项上限允许的数量。`}</p><button className="text-button" onClick={()=>openSettings('operations')}>调整全局在途额度</button></>}/>
  <section className="input-submit-card"><h3>4 · 提交</h3><PlanPicker key={batch.id} value={selection?.id===batch.id?selection.plan:undefined} onChange={plan=>setSelection({id:batch.id,plan})}/>{selection?.id===batch.id&&<AutoForm value={selection} onChange={setSelection}/>}{authorizationBlockers.length>0&&<p className="submit-help" role="status">尚需完成：{authorizationBlockers.join('；')}</p>}<button className="button primary" disabled={busy||authorizationBlockers.length>0||!!grantError(selection,batch.id)} onClick={()=>void prepareSubmission()}>准备提交</button></section></>}
  {batch&&<div className="run-history">{batch.initial_dispatch?.state==='IN_PROGRESS'&&<p role="status">正在准备并提交首批 case</p>}{batch.state!=='FROZEN'&&<FailureReview assigned={!!batch.failure_policy} key={'failure:'+batch.id} projectId={project.id} kind="scans" targetId={batch.id} signature={batch.state+JSON.stringify(batch.cases.map(i=>[i.state,i.attempt_id]))} onChanged={refresh}/>}
  {batch.last_worker_error&&<p role="alert">{batch.last_worker_error}</p>}{batch.waiting_reason&&<p role="status">等待资源：{batch.waiting_reason}</p>}{batch.authorization&&<p>{batch.authorization.config.alias} · 候选节点 {batch.authorization.candidates?.map(c=>c.node).join('、')||batch.authorization.node} · 本批在途上限 {batch.authorization.max_parallel||1}</p>}{batch.state==='ACTIVE'&&<button className="button" onClick={()=>void action('pause')}>暂停未派发 case</button>}<TaskRecovery projectId={project.id} kind="scans" targetId={batch.id} remaining onChanged={async()=>progress.accept(await progress.read(batch.id))}/><button className="button" onClick={refresh}>刷新批次状态</button></div>}
  </div>}
  <section className="input-submit-card"><details><DisclosureLabel>历史批次</DisclosureLabel><HistoryList rows={batches} kind="scans" limit={3} pinnedId={batch?.id} context={project.id+scanNode.id} render={b=><div className="history-row" key={b.id}><button className="text-button" onClick={()=>{setBatch(b);setPreview(null);}}>{b.reason||'参数测试'} · {b.stage} · {stateLabel(b.state)} · {b.cases.length} case</button><DeleteRecord kind="scans" id={b.id} state={b.state} label={b.reason||'参数测试批次'} onChanged={async()=>{if(batch?.id===b.id)setBatch(null);await load();}}/></div>}/><RecycleBin key={project.id+scanNode.id} kind="scans" projectId={project.id} title="批次回收区" onChanged={load}/></details></section>
  {confirmOpen&&batch&&<SubmitConfirmation title="确认扫描批次授权" busy={busy} onClose={()=>setConfirmOpen(false)} onConfirm={()=>{setConfirmOpen(false);void authorize();}}>{selection?.id===batch.id&&selection.plan&&<GrantSummary value={selection}/>} <p>{config?.alias} · {batch.cases.length} 个 case · {pool.length} 个候选节点 · 本批最多 {maxParallel} 项同时在途</p>{pool.map(name=><details key={name} open><DisclosureLabel>{name} · {candidates.find(c=>c.node===name)?.cores} 核</DisclosureLabel><ProgramAdaptation change={scripts[name]?.program_adaptation} diff={scripts[name]?.program_diff}/><pre className="input-text">{scripts[name]?.script}</pre></details>)}</SubmitConfirmation>}
  {progress.error&&<p role="alert">{progress.error}</p>}{busy&&<RemoteProgress label={busyStep}/>}{error&&<p role="alert" className="structure-error">{error}</p>}{loadError&&<p role="alert" className="structure-error">{loadError} <button className="text-button" onClick={()=>void load().catch(e=>setLoadError(errorMessage(e)))}>重试读取页面数据</button></p>}{status&&<p role="status">{status}</p>}
 </section>;
}

export default function ScanPanel(props:Parameters<typeof VaspScanPanel>[0]&{onWindowChange?:(draft:WindowDraft)=>void;onWindowAdopt?:(value:WindowAdoption)=>void}){
 const parent=props.project.nodes.find(n=>n.id===props.project.edges.find(e=>e.target===props.scanNode.id)?.source);
 const base=independentScan(props.scanNode)?props.scanNode:parent;
 return calculationKind(base,props.project)==='wannier90'?<WannierScanPanel {...props} parent={base!} onChange={props.onWindowChange} onAdopt={props.onWindowAdopt}/>:<VaspScanPanel {...props}/>;
}
