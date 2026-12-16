import {ConfigurationGuide,FirstCalculation} from './FirstCalculation';
import FrozenInputPreview from './FrozenInputPreview';
import {difference} from './contentEvidence';
import {inputVersionLabel} from './humanLabels';
import {createPortal} from 'react-dom';
import DisclosureLabel from './DisclosureLabel';
import {actionCheckKey,showActionIssues,issueFromError} from './actionIssues';
import type {ActionIssue} from './actionIssues';
import {useActionCheck} from './useActionCheck';
import {inputReportIssues} from './inputActionIssues';
import {calculationKind} from './scanNodes';
import HistoryList from './HistoryList';
import {DeleteRecord,RecycleBin} from './RecordCleanup';
import {useContext,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {ApiError,requestJson,errorMessage,requestTimeouts} from './apiClient';
import {useRequestScope} from './useRequestScope';
import RemoteProgress from './RemoteProgress';
import PotcarLibrary from './PotcarLibrary';
import SymmetryAnalysis from './SymmetryAnalysis';
import KpointsSuggestion from './KpointsSuggestion';
import {upstreamStructure,effectiveParameters} from './parameters';
import type {Project} from './model';
export type Draft={poscar_edit?:string;poscar_text?:string;poscar_base?:string;poscar_edit_base?:string;weighted_kpoints?:string;kpoints_edit?:string;mesh_shift?:string;selective_base?:string;selective_flags?:string;sampling?:string;kspacing?:string;kgamma?:string;grid?:string;center?:string;path?:string;line_points?:string;potcar_id?:string;potcar_provenance_id?:string;reason?:string;projections?:string;path_structure_hash?:string;path_source_attempt_id?:string;path_source_file?:string;kmesh_info?:string};
type ScfAttempt={id:string;node_id:string;owner_node_id?:string;execution_scope?:string;state:string;job_id?:string;parameter_summary?:string;config:{alias:string};evidence?:{ediff_reached?:boolean}};
type Report={definition_hash:string;reviewed_source?:string|null;restart_required?:boolean;file_requirements?:{file:string;trigger:string;source:string;status:string}[];sampling_note?:string;issues?:ActionIssue[];errors:string[];warnings:string[];dependencies:{node_id:string;file:string;check:string}[];files:Record<string,string>;ready:boolean;incar_tags?:Record<string,{value:string;source:string;validation:string}>;parameter_catalog?:{revision:string;source:string;retrieved:string};species?:string[];potcar?:{sha256:string;records:{element:string;titel:string;enmax?:number}[]};potcar_source?:string};
const post=requestJson;
function ReasonField({value,onSave}:{value:string;onSave:(text:string)=>void}){
 const composing=useRef(false);
 const [draft,setDraft]=useState<string|null>(null);
 return <textarea data-action-field="input.reason" required aria-required="true" maxLength={2000}
  value={draft??value} placeholder="说明参数、k 点及赝势选择；冻结时必填"
  onCompositionStart={()=>{composing.current=true;}}
  onCompositionEnd={e=>{composing.current=false;setDraft(null);onSave(e.currentTarget.value);}}
  onChange={e=>{if(composing.current)setDraft(e.target.value);else onSave(e.target.value);}}
  onBlur={e=>{if(composing.current){composing.current=false;setDraft(null);onSave(e.currentTarget.value);}}}/>;
}
function PreviewStructureAnalysis({poscar,projectId}:{poscar:string;projectId:string}){
 const [open,setOpen]=useState(false);
 return <details className="preview-structure-analysis" onToggle={e=>setOpen(e.currentTarget.open)}><DisclosureLabel>可选：分析当前预览结构</DisclosureLabel>{open&&<SymmetryAnalysis poscar={poscar} projectId={projectId}/>}</details>;
}
export default function InputPanel({project,initialNodeId,onDraft,onSharedPotcar,embedded=false,onReview,batchBaseline=false,reviewFooter}:{reviewFooter?:HTMLDivElement|null;batchBaseline?:boolean;embedded?:boolean;onReview?:(bundleId:string)=>void;project:Project;initialNodeId:string|null;onDraft:(nodeId:string,update:(draft:Draft)=>Draft)=>void;onSharedPotcar:(id:string,provenanceId?:string)=>void}){
 const nodes=project.nodes.filter(n=>['relax','scf','bands','dos','vasp-wannier'].includes(calculationKind(n,project)||''));
 const [selected,setSelected]=useState(initialNodeId||nodes[0]?.id||'');const node=nodes.find(n=>n.id===selected)||nodes[0];
 const spacingAvailable=['relax','scf'].includes(calculationKind(node,project)||'');
 const draft=(node?.data.inputDraft||{}) as Draft;
 const [report,setReport]=useState<Report|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[bundle,setBundle]=useState<{id:string;download:string;reason?:string}|null>(null);
 const [reviewed,setReviewed]=useState(false);
 const guide=useContext(FirstCalculation);
 const [frozenReview,setFrozenReview]=useState<{key:string;reason?:string}>();
 const [frozenDifferences,setFrozenDifferences]=useState<{field:string;frozen:unknown;draft:unknown}[]>([]);
 const [potcarScope,setPotcarScope]=useState<'shared'|'node'>('shared');
 const isBands=calculationKind(node,project)==='bands';
 const parentIds=project.edges.filter(edge=>edge.target===node?.id).map(edge=>edge.source).sort();
 const pinnedScf=isBands?(node?.data.sourceDraft as {attempt_id?:string}|undefined)?.attempt_id:undefined;
 const sourceKey=JSON.stringify([project.id,node?.id,isBands,parentIds,pinnedScf]);
 const requests=useRequestScope(sourceKey);
 const [scfRead,setScfRead]=useState<{key:string;attempts:ScfAttempt[];error?:string}|null>(null);
 const scfAttempts=scfRead?.key===sourceKey?scfRead.attempts:[];
 const scfError=scfRead?.key===sourceKey?scfRead.error:undefined;
 const [pathChoice,setPathChoice]=useState<{key:string;id:string}|null>(null);
 const [pathBusy,setPathBusy]=useState(false);
 const chosenPath=pinnedScf||(pathChoice?.key===sourceKey?pathChoice.id:draft.path_source_attempt_id);
 const pathAttemptId=scfAttempts.some(attempt=>attempt.id===chosenPath)?chosenPath||'':'';
 const [history,setHistory]=useState<{id:string;download:string;reason:string;created_at?:string;status:string;node_id:string;execution_scope?:string}[]>([]);
 const loadHistory=async()=>{if(!node)return;const ticket=requests.start('history');let rows;try{rows=await post(`/api/inputs/history?project_id=${encodeURIComponent(project.id)}&node_id=${encodeURIComponent(node.id)}`,undefined,undefined,{signal:ticket.signal});}catch(error){if(ticket.current())throw error;return;}if(ticket.current())setHistory(rows);};
 const inputRemoved=async(id:string)=>{if(bundle?.id===id)setBundle(null);await loadHistory();};
 useEffect(()=>{const changed=(event:Event)=>{const {kind,id,action}=(event as CustomEvent).detail;if(kind!=='inputs')return;if(action!=='restore'&&bundle?.id===id)setBundle(null);void loadHistory().catch(e=>setError(errorMessage(e)));};window.addEventListener('fpilot:history-changed',changed);return()=>window.removeEventListener('fpilot:history-changed',changed);},[project.id,bundle?.id]);
 const reviewKey=useMemo(()=>{
  const ancestors=new Set<string>();
  const include=(id:string)=>{
   if(ancestors.has(id))return;
   ancestors.add(id);
   project.edges.filter(e=>e.target===id).forEach(e=>include(e.source));
  };
  if(node)include(node.id);
  return JSON.stringify([project.id,node?.id,project.parameters,project.sharedPotcar,
   project.edges.filter(e=>ancestors.has(e.target)).map(e=>[e.source,e.target]),
   project.nodes.filter(n=>ancestors.has(n.id)).map(({id,data})=>{
    const {note,structure,inputDraft,...fields}=data;
    const {reason,...options}=(inputDraft||{}) as Draft;
    return [id,fields,options,structure?.source.sha256,structure?.lattice,structure?.atoms,structure?.poscarText];
   })]);
 },[project,node?.id]);
 const [comparisonStatus,setComparisonStatus]=useState('');
 const epoch=useRef(0);
 useLayoutEffect(()=>()=>{epoch.current++;requests.cancel('band-path');},[reviewKey,requests]);
 useLayoutEffect(()=>{setReport(null);setReviewed(false);setError('');setPathBusy(false);},[reviewKey,requests]);
 useEffect(()=>{setBundle(null);setHistory([]);setFrozenDifferences([]);void loadHistory().catch(e=>setError(errorMessage(e)));},[project.id,node?.id]);
 const comparedBundle=bundle?.id||history.find(h=>h.node_id===node?.id&&(!h.execution_scope||h.execution_scope===node?.id))?.id;
 useEffect(()=>{
  setFrozenDifferences([]);setComparisonStatus('');
  if(!comparedBundle||!node)return;
  const controller=new AbortController();
  const timer=setTimeout(()=>{void post('/api/inputs/'+comparedBundle+'/draft-differences',{project,node_id:node.id},'POST',{signal:controller.signal})
   .then(r=>{if(!controller.signal.aborted){setFrozenDifferences(r.differences);setComparisonStatus(r.errors?.length?'当前输入有错误，差异可能不完整。':r.differences.length?'':'已生成的文件和来源设置与冻结版本一致。');}}).catch(e=>{if(!controller.signal.aborted)setComparisonStatus('差异读取失败：'+errorMessage(e));});},180);
  return()=>{clearTimeout(timer);controller.abort();};
 },[comparedBundle,reviewKey]);
 const loadScfAttempts=async()=>{
  const request=requests.start('scf');
  setScfRead(null);
  try{
   const rows:ScfAttempt[]=parentIds.length?await requestJson(`/api/execution?project_id=${encodeURIComponent(project.id)}`,undefined,undefined,{signal:request.signal}):[];
   const parents=new Set(parentIds);
   if(request.current())setScfRead({key:sourceKey,attempts:rows.filter(attempt=>
    parents.has(attempt.owner_node_id||attempt.execution_scope||attempt.node_id)&&attempt.state==='COMPLETED'&&attempt.evidence?.ediff_reached)});
  }catch(error){if(request.current())setScfRead({key:sourceKey,attempts:[],error:errorMessage(error)});}
 };
 useEffect(()=>{if(isBands)void loadScfAttempts();},[sourceKey]);
 const change=(key:keyof Draft,value:string)=>onDraft(node.id,current=>({...current,...(key==='potcar_id'?{potcar_provenance_id:undefined}:{}),...(['grid','center','path','line_points','sampling'].includes(key)?{kpoints_edit:undefined,weighted_kpoints:undefined}:{}),...(['grid','center'].includes(key)?{kmesh_info:undefined}:{}),[key]:value}));
 const checkKey=actionCheckKey('inputs',project.id,node?.id||'');
 const freezeKey=actionCheckKey('freeze',project.id,node?.id||'');
 const previewCurrent=async()=>{
  if(!node)return [];
  const token=epoch.current;const data=await post('/api/inputs/preview',{project,node_id:node.id,reason:draft.reason||''});
  if(token===epoch.current){setReport(data);setReviewed(false);}
  return inputReportIssues(data,project.id,node.id);
 };
 useActionCheck(checkKey,previewCurrent);
 const freezeIssues=(issues:ActionIssue[],confirmed:boolean)=>{
   if(!node)return issues;
   if(!draft.reason?.trim())issues.push({code:'input.reason',message:'请填写本次选择或修改理由',target:{page:'config',projectId:project.id,nodeId:node.id,subpage:'files',field:'input.reason'}});
   if(!confirmed)issues.push({code:'input.review',message:'请先核对文件、赝势映射和提示',target:{page:'config',projectId:project.id,nodeId:node.id,subpage:'files',field:'input.review'}});
   return issues;
 };
 useActionCheck(freezeKey,async()=>report?freezeIssues(inputReportIssues(report,project.id,node.id),reviewed):freezeIssues(await previewCurrent(),false));
 const run=async(frozen=false)=>{
  if(!node)return;
  if(frozen){
   const issues=freezeIssues(report?inputReportIssues(report,project.id,node.id):[],Boolean(report)&&reviewed);
   if(issues.some(issue=>issue.level!=='warning')){showActionIssues(issues,freezeKey);return;}
  }
  setBusy(true);setError('');const token=epoch.current;
  try{if(frozen){const data=await post('/api/inputs/freeze',{project,node_id:node.id,reason:draft.reason||'',expected_definition_hash:report!.definition_hash});if(token===epoch.current){setBundle({...data,reason:data.manifest?.reason??data.reason});setFrozenReview({key:reviewKey,reason:draft.reason});}}
   else{const issues=await previewCurrent();if(token===epoch.current){showActionIssues(issues,checkKey);if(reviewFooter&&!issues.some(issue=>issue.level!=='warning'))requestAnimationFrame(scrollReview);}}
  }catch(error){if(token===epoch.current){if(error instanceof ApiError&&error.status===409){setReport(null);setReviewed(false);}setError(errorMessage(error));showActionIssues(issueFromError(error),frozen?freezeKey:checkKey);}}
  finally{setBusy(false);}
 };
 const generatePath=async()=>{
  if(!node||!pathAttemptId)return;
  const token=epoch.current;
  const request=requests.start('band-path');
  setPathBusy(true);
  setError('');
  try{
   const data=await post(`/api/execution/${encodeURIComponent(pathAttemptId)}/band-path`,{project_id:project.id},undefined,{signal:request.signal,timeoutMs:requestTimeouts.remote});
   if(!request.current()||token!==epoch.current)return;
   onDraft(node.id,current=>({...current,kpoints_edit:undefined,weighted_kpoints:undefined,path:data.path,path_structure_hash:data.structure_hash,
    path_source_attempt_id:pathAttemptId,path_source_file:data.source_file,line_points:current.line_points||'40'}));
  }catch(error){if(request.current()&&token===epoch.current)setError(errorMessage(error));}
  finally{if(request.current())setPathBusy(false);}
 };
 const species:string[]=[];if(node)upstreamStructure(project,node)?.atoms.forEach(a=>{if(species.at(-1)!==a.element)species.push(a.element);});
 const reviewHeading=useRef<HTMLHeadingElement>(null);
 const scrollReview=()=>reviewHeading.current?.scrollIntoView({block:'start',behavior:'instant'});
 const blockers=report&&node?inputReportIssues(report,project.id,node.id).filter(item=>item.level!=='warning'):[];
 const upload=async(files:File[])=>{if(!files.length||!node)return;setBusy(true);setError('');const token=epoch.current;try{if(files.reduce((n,f)=>n+f.size,0)>32*1024*1024)throw new Error('POTCAR 总上限 32 MiB');const encoded=[];for(const file of files){const bytes=new Uint8Array(await file.arrayBuffer());let binary='';for(const b of bytes)binary+=String.fromCharCode(b);encoded.push(btoa(binary));}const structure=upstreamStructure(project,node);const species:string[]=[];structure?.atoms.forEach(a=>{if(species.at(-1)!==a.element)species.push(a.element);});const data=files.length===1?await post('/api/potcars',{base64:encoded[0]}):await post('/api/potcars/assemble',{files:encoded,species});if(token===epoch.current){if(potcarScope==='shared')onSharedPotcar(data.id);else change('potcar_id',data.id);}}catch(e){if(token===epoch.current)setError(errorMessage(e));}finally{setBusy(false);}};
 const matchesFreeze=frozenReview?.key===reviewKey&&frozenReview.reason===draft.reason;
 return <section className="input-workspace">
 {guide?.panel&&reviewFooter!==undefined&&!batchBaseline&&<ConfigurationGuide potcar={!!(draft.potcar_id||project.sharedPotcar?.id)}
   reason={!!draft.reason?.trim()} report={!!report} ready={!!report?.ready} blocked={!!blockers.length} reviewed={reviewed} frozen={!!bundle&&matchesFreeze}/>}
 <h2 data-config-section={reviewFooter!==undefined?"k 点与赝势":undefined}>{reviewFooter!==undefined?"k 点与赝势":embedded?"k 点、赝势与输入审查":"生成与冻结输入 · "+project.name}</h2><fieldset disabled={busy||pathBusy||!node}>{!embedded&&<label className="workbench-field-line prominent-node-choice"><span className="field-line-name"><strong>当前计算节点：{node?.data.label||'未选择'}</strong></span><select value={node?.id||''} onChange={e=>setSelected(e.target.value)}>{nodes.map(n=><option key={n.id} value={n.id}>{n.data.label}</option>)}</select></label>}{draft.weighted_kpoints&&<p>当前采用显式带权点表。编辑下方采样设置可切换回生成模式。</p>}{isBands?<><label className="workbench-field-line prominent-node-choice"><span className="field-line-name">路径来源 · {pinnedScf?'跟随指定 SCF 结果':'已完成的上游 SCF'}</span><select value={pathAttemptId} disabled={!!pinnedScf||!scfAttempts.length} onChange={e=>setPathChoice({key:sourceKey,id:e.target.value})}><option value="">请选择</option>{scfAttempts.map(a=><option key={a.id} value={a.id}>{a.parameter_summary&&a.parameter_summary+' · '}{a.config.alias} · {a.job_id||'未提交'}</option>)}</select></label>
 {scfRead?.key!==sourceKey?<p role="status">正在读取上游 SCF 记录…</p>:scfError?<div><p role="alert" className="structure-error">上游 SCF 记录读取失败。{scfError}</p><button className="button" type="button" onClick={()=>void loadScfAttempts()}>重试读取 SCF 记录</button></div>:!scfAttempts.length?<p>当前上游没有已完成且电子收敛的 SCF 记录。 <button className="text-button" type="button" onClick={()=>void loadScfAttempts()}>刷新记录</button></p>:null}
 {pinnedScf&&draft.path_source_attempt_id&&pinnedScf!==draft.path_source_attempt_id&&<p className="handoff-warning">已更换 SCF 来源，请重新生成路径。</p>}
 <p>路径结构：{draft.path_source_attempt_id? `SCF 实际 POSCAR · ${scfAttempts.find(a=>a.id===draft.path_source_attempt_id)?.job_id||'来源已记录'}`:'尚未读取 SCF 实际 POSCAR'}</p><button className="button primary" type="button" disabled={!pathAttemptId} onClick={()=>void generatePath()}>{pathBusy?'正在读取 SCF 并生成路径…':'读取 SCF 实际 POSCAR 并生成路径'}</button><p>路径来自所选 SCF 的最终结构，可在下方删改；更换 SCF attempt 后需重新生成和冻结。</p><label className="workbench-field-line"><span className="field-line-name">每段点数</span><input value={draft.line_points||''} onChange={e=>change('line_points',e.target.value)} placeholder="明确设置"/></label><label className="workbench-field-line"><span className="field-line-name">路径端点（倒空间分数坐标；每两行一段，可附标签）</span><textarea data-action-field="input.path" rows={6} value={draft.path||''} onChange={e=>change('path',e.target.value)} placeholder="由当前晶胞确定路径，不自动套用 Si 路径"/></label></>:<>{spacingAvailable&&<label className="workbench-field-line"><span className="field-line-name">k 点采样方式</span><select value={draft.sampling||'explicit'} onChange={e=>change('sampling',e.target.value)}><option value="explicit">显式 KPOINTS 网格</option><option value="spacing">INCAR 间距 · KSPACING</option></select></label>}{spacingAvailable&&draft.sampling==='spacing'?node?.data.parameters?.incarMode==='complete'?<p data-action-field="input.grid">采用完整 INCAR 中的 KSPACING 和 KGAMMA，请在物理参数页编辑原文。</p>:<><div className="input-mesh-fields"><label>KSPACING（Å⁻¹）<input data-action-field="input.grid" value={draft.kspacing||''} placeholder="已有 INCAR 设置时可留空" onChange={e=>change('kspacing',e.target.value)}/></label><label>KGAMMA<select value={draft.kgamma||'.TRUE.'} onChange={e=>change('kgamma',e.target.value)}><option>.TRUE.</option><option>.FALSE.</option></select></label></div><p>已有 INCAR 参数优先；预览显示最终间距和中心设置。</p></>:<><div className="input-mesh-fields"><label>规则网格（沿三个倒格矢方向）<input data-action-field="input.grid" value={draft.grid||''} onChange={e=>change('grid',e.target.value)} placeholder="例如 6 6 6；需要收敛测试"/></label><label>网格中心<select value={draft.center||''} onChange={e=>change('center',e.target.value)}><option value="">请选择</option><option>Gamma</option><option value="Monkhorst-Pack">Monkhorst-Pack（MP）</option></select></label></div>{node&&<KpointsSuggestion key={project.id+node.id} project={project} node={node} onApply={(grid,center,kmesh_info)=>onDraft(node.id,current=>({...current,grid,center,kmesh_info,kpoints_edit:undefined,weighted_kpoints:undefined,mesh_shift:undefined}))}/>}</>}</>}{calculationKind(node,project)==='vasp-wannier'&&<p>Wannier 元素与轨道投影请在本页“物理参数与继承”中设置；当前选择：{draft.projections||'尚未设置'}。</p>}<label className="workbench-field-line"><span className="field-line-name">POTCAR 保存范围</span><select value={potcarScope} onChange={e=>setPotcarScope(e.target.value as 'shared'|'node')}><option value="shared">项目共享默认</option><option value="node">仅当前节点覆盖</option></select></label><p>实际使用：{draft.potcar_id?'节点覆盖':project.sharedPotcar?.id?'项目共享':'未选择'}</p>{project.sharedPotcar&&<button className="button" type="button" onClick={()=>onSharedPotcar('')}>清除项目共享 POTCAR</button>}{node&&<div data-action-field="input.potcar"><PotcarLibrary key={node.id+JSON.stringify(species)+(effectiveParameters(project,node).XC_FUNCTIONAL?.value||'')} species={species} functional={effectiveParameters(project,node).XC_FUNCTIONAL?.value||null} parameterLayers={{shared:project.parameters?.shared||{values:{}},node:node.data.parameters||{values:{}}}} onApply={(id,receiptId)=>potcarScope==='shared'?onSharedPotcar(id,receiptId):onDraft(node.id,current=>({...current,potcar_id:id,potcar_provenance_id:receiptId}))}/></div>}<details className="workbench-disclosure"><summary>手动导入 POTCAR</summary><label>可多选不同元素，自动按结构顺序装配<input type="file" multiple onChange={e=>{void upload(Array.from(e.target.files||[]));e.target.value='';}}/></label></details>{draft.potcar_id&&<button className="button" type="button" onClick={()=>onDraft(node.id,current=>({...current,potcar_id:undefined,potcar_provenance_id:undefined}))}>清除节点 POTCAR 覆盖</button>}{reviewFooter!==undefined&&<h2 ref={reviewHeading} data-config-section="最终输入">最终输入</h2>}<label className="workbench-field-line"><span className="field-line-name">本次选择 / 修改理由<span className="required-mark">必填</span></span><ReasonField key={node.id} value={draft.reason||''} onSave={text=>change('reason',text)}/></label>{(batchBaseline||reviewFooter===undefined)&&<button data-action-check={checkKey} data-action-field="input.preview" className="button primary" onClick={()=>void run()}>审查并预览</button>}</fieldset>{comparedBundle&&comparisonStatus&&<p role="status">{comparisonStatus}</p>}{frozenDifferences.length>0&&<div className="handoff-warning" role="status"><strong>与冻结版本 {comparedBundle&&inputVersionLabel(comparedBundle,bundle?.reason||history.find(item=>item.id===comparedBundle)?.reason)} 相比 · {frozenDifferences.length} 项差异</strong>{frozenDifferences.map(d=><p key={d.field}>{d.field}：{difference(d.frozen,d.draft)}</p>)}<p>准备运行仍使用已选冻结版本；请审查当前草稿并重新冻结以应用这些修改。</p></div>}{busy&&<RemoteProgress label="正在生成并审查当前节点输入"/>}{error&&<p role="alert" className="structure-error">{error}</p>}{report&&<><h3>{report.errors.length?'需要修正':report.ready?'输入已装配 · 尚需执行前审查':report.restart_required?'输入配方 · 待选择续算来源':'输入配方 · 等待上游产物'}</h3>{report.reviewed_source&&<p>本次预览绑定的上游运行 · {report.reviewed_source}</p>}{Boolean(report.file_requirements?.length)&&<details><DisclosureLabel>续算所需文件 · {report.file_requirements?.length}</DisclosureLabel><table><thead><tr><th>文件</th><th>INCAR 设置</th><th>预计来源</th><th>预览状态</th></tr></thead><tbody>{report.file_requirements?.map(row=><tr key={row.file}><td>{row.file}</td><td>{row.trigger}</td><td>{row.source}</td><td>{row.status}</td></tr>)}</tbody></table></details>}{report.sampling_note&&<p role="status">{report.sampling_note}</p>}{report.errors.map((e,i)=><p className="structure-error" key={i}>{e}</p>)}{report.warnings.map((w,i)=><p key={i}>提示：{w}</p>)}{report.dependencies.map((d,i)=><p key={i}>待接入 {d.file}（{project.nodes.find(n=>n.id===d.node_id)?.data.label}）：{d.check}</p>)}{report.potcar&&<><h3>物种与赝势映射 · {report.potcar_source}</h3><p>POSCAR 物种块顺序：{report.species?.join(' → ')}</p><table><thead><tr><th>物种</th><th>TITEL</th><th>ENMAX / eV</th></tr></thead><tbody>{report.potcar.records.map((r,i)=><tr key={i}><td>{r.element}</td><td>{r.titel}</td><td>{r.enmax??'未知'}</td></tr>)}</tbody></table></>}{report.incar_tags&&<details><DisclosureLabel>INCAR tag 来源与校验级别 · 目录 {report.parameter_catalog?.retrieved}</DisclosureLabel><p><a href={report.parameter_catalog?.source} target="_blank" rel="noreferrer">VASP 官方目录</a> · <details><summary>目录核验</summary>{report.parameter_catalog?.revision}</details></p><table><thead><tr><th>tag</th><th>实际写入值</th><th>来源</th><th>校验级别</th></tr></thead><tbody>{Object.entries(report.incar_tags).map(([tag,row])=><tr key={tag}><td>{tag}</td><td>{row.value}</td><td>{row.source}</td><td>{row.validation}</td></tr>)}</tbody></table></details>}{Object.entries(report.files).map(([name,text])=><details key={name} open={reviewFooter===undefined&&!comparedBundle}><DisclosureLabel>{name}{name==='POSCAR.reference'?'（参考结构，不能替代上游最终结构）':''}</DisclosureLabel><pre className="input-text">{text}</pre>{(name==='POSCAR'||name==='POSCAR.reference')&&<PreviewStructureAnalysis poscar={text} projectId={project.id}/>}</details>)}{batchBaseline&&<p>基础设置无需单独冻结；请在下方预览全部 case 并准备整批测试。</p>}<div className="input-review-actions"><label className="confirmation"><input data-action-field="input.review" type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/><span>我已核对以上文件、赝势映射和提示，确认冻结当前节点的输入。</span></label>{reviewFooter===undefined&&<button className="button primary" data-action-check={freezeKey} disabled={batchBaseline||busy} onClick={()=>void run(true)}>{report.ready?'冻结输入包':'冻结待依赖配方'}</button>}</div></>}{bundle&&<div className="frozen-next" role="status"><div><strong>当前节点输入已冻结 · {inputVersionLabel(bundle.id,bundle.reason)}</strong>{node&&<FrozenInputPreview projectId={project.id} nodeId={node.id} id={bundle.id}/>}<a href={bundle.download}>下载冻结输入包</a></div>{onReview&&(!reviewFooter||!matchesFreeze)&&<button className="button" onClick={()=>onReview(bundle.id)}>{matchesFreeze?"用此版本准备运行":"使用此前冻结版本"}</button>}</div>}<details onToggle={e=>{if(e.currentTarget.open)void loadHistory().catch(e=>setError(errorMessage(e)));}}><DisclosureLabel>当前节点冻结记录</DisclosureLabel><button className="text-button" onClick={()=>void loadHistory().catch(e=>setError(errorMessage(e)))}>刷新记录</button><HistoryList rows={history.filter(h=>h.node_id===node?.id)} context={project.id+node?.id} render={h=><div className="history-row" key={h.id}>
 <FrozenInputPreview projectId={project.id} nodeId={h.node_id} id={h.id} label={inputVersionLabel(h.id,h.reason,h.created_at)}/>
 <p>{h.status==='pending-dependencies'?'待上游产物':h.status==='pending-restart'?'待选择续算来源':'待执行前审查'}　<a href={h.download}>下载输入包</a></p>
 <DeleteRecord kind="inputs" id={h.id} label={inputVersionLabel(h.id,h.reason,h.created_at)} onChanged={()=>inputRemoved(h.id)}/></div>}/></details><RecycleBin key={project.id} kind="inputs" projectId={project.id} title="冻结输入回收区" onChanged={loadHistory}/>
 {!batchBaseline&&reviewFooter&&createPortal(<>
  {bundle&&onReview&&matchesFreeze?<><span role="status">输入已冻结</span>
   <button type="button" className="button primary" data-first="use-input" onClick={()=>onReview(bundle.id)}>用此版本准备运行</button></>:<>
  <span role="status">{busy?'正在处理输入…':!report?'当前草稿待审查':blockers.length?'输入审查有阻塞':reviewed?'已核对当前输入':'等待核对文件和赝势'}</span>
  <button type="button" className="button primary" disabled={busy||pathBusy||!node}
   data-action-check={report&&!blockers.length?freezeKey:checkKey} data-action-field="input.preview"
   onClick={()=>{if(!report)void run();else if(blockers.length)showActionIssues(blockers,checkKey);else void run(true);}}>
   {!report?'审查输入':blockers.length?'查看 '+blockers.length+' 个问题':report.ready?'冻结已审查输入':'冻结待依赖配方'}
  </button></>}
 </>,reviewFooter)}
 </section>;
}
