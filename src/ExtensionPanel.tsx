import {analysisRunTitle,awaitingPresentation} from './extensionModel';
import {optionIssue} from './extensionFormErrors';
import DisclosureLabel from './DisclosureLabel';
import validator from '@rjsf/validator-ajv8';
import {actionCheckKey,showActionIssues,issueFromError,runtimeIssueField} from './actionIssues';
import type {ActionIssue} from './actionIssues';
import {useActionCheck} from './useActionCheck';
import {useSubmissionDraft} from './useSubmissionDraft';
import {analysisChoices,choiceInputs,analysisRequest,analysisSources,analysisOptions,analysisFormSchema,reportRequirement,extensionDrafts,extensionDraftKey,type AnalysisPreset} from './analysisPreset';
import HistoryList from './HistoryList';
import {useVisibleRefresh} from './useVisibleRefresh';
import {DeleteRecord,RecycleBin} from './RecordCleanup';
import {lazy,Suspense,useEffect,useRef,useState} from 'react';
import {readJson,errorMessage,requestJson} from './apiClient';
import {pollSerial} from './pollSerial';
import RemoteProgress from './RemoteProgress';
import ExtensionResult from './ExtensionResult';
import ExtensionSourcePicker from './ExtensionSourcePicker';
import {sourceCaption,retainedSourceFiles} from './extensionSourceSelection';
import type {SourceCandidate} from './extensionSourceSelection';
import {intervalIssues,manageExtensions,runningAnalysis,analysisLabel,supportedLocation,sourceRuntime,readableSource,runtimeChoice,environmentVersion} from './extensionModel';
import type {Analysis,ExtensionSource,ExtensionManifest,ResolvedSource,EnvironmentData,EnvironmentDoctor} from './extensionModel';
const ExtensionForm=lazy(()=>import('./ExtensionForm'));
const api=async(path:string,body?:unknown)=>readJson(await fetch('/api/extension-host'+path,body===undefined?undefined:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}));
export default function ExtensionPanel({page,cardRuns,source,projectId,defaultNote='',title='运行后处理',contextVersion='',cardId,preset,initialExtension='',onResult,onExtensionChange}:{cardRuns?:Analysis[];page?:'config'|'run';defaultNote?:string;cardId?:string;preset?:AnalysisPreset;initialExtension?:string;onResult?:(record:Analysis)=>void;onExtensionChange?:(id:string)=>void;contextVersion?:string;source:ExtensionSource;projectId?:string;title?:string}){
 const draftKey=extensionDraftKey(projectId,source,cardId,initialExtension);
 const [runNote,setRunNote]=useSubmissionDraft(draftKey+':note',defaultNote,extensionDrafts);
 const [savedOptions,saveOptions]=useSubmissionDraft<Record<string,Record<string,unknown>>>(draftKey,{},extensionDrafts);
 const [extensions,setExtensions]=useState<ExtensionManifest[]>([]),[resolved,setResolved]=useState<ResolvedSource[]>([]),[draftExtension,setSelected]=useSubmissionDraft(draftKey+':selected',initialExtension,extensionDrafts),[options,setOptions]=useState<Record<string,unknown>>({}),[extra,setExtra]=useSubmissionDraft<string[]>(draftKey+':extra',[],extensionDrafts),[roleFiles,setRoleFiles]=useSubmissionDraft<Record<string,Record<string,string>>>(draftKey+':files',{},extensionDrafts);
 const [attempts,setAttempts]=useState<SourceCandidate[]>([]),[records,setRecords]=useState<Analysis[]>([]),[runtimes,setRuntimes]=useState<Record<string,any>>({}),[location,setLocation]=useSubmissionDraft(draftKey+':location',source.kind==='attempt'?'ssh':'local',extensionDrafts),[alias,setAlias]=useSubmissionDraft(draftKey+':alias','',extensionDrafts);
 const [busy,setBusy]=useState(''),[loading,setLoading]=useState(false),[error,setError]=useState(''),[check,setCheck]=useState<{key:string;status:string;reason:string;preview_id?:string;files?:string[];script?:string}|null>(null);
 const [historySearch,setHistorySearch]=useState(''),[historyState,setHistoryState]=useState('all'),[uncertain,setUncertain]=useState<{id?:string}|null>(null);
 const [environmentData,setEnvironmentData]=useState<EnvironmentData>({local:{python:'',inherited:true},runtimes:{},overrides:{}}),[environmentDoctor,setEnvironmentDoctor]=useState<EnvironmentDoctor|null>(null),[environmentRevision,setEnvironmentRevision]=useState(0);
 const creating=useRef(false);
 const historySequence=useRef(0);
 const locationPreference=useRef(location);
 const identity=source.kind==='attempt'?source.attempt_id:source.poscar;
 const currentSource=useRef('');currentSource.current=JSON.stringify([identity,projectId]);
 const sources=analysisSources(source,extra,roleFiles);
 const selected=cardId?initialExtension:draftExtension;
 const currentRequest=useRef('');
 const selectionKey=JSON.stringify(sources),manifest=extensions.find(e=>e.id===selected);
 const choices=analysisChoices(manifest);
 const choice=choices?.items.find(item=>item.value===options[choices.field]);
 const chooseAnalysis=(next:string)=>{
   if(!choices)return;
   const value={...options,[choices.field]:next};
   setOptions(value);saveOptions(old=>({...old,[selected]:value}));
 };
 const chosenRuntime=runtimeChoice(selected,location,alias,environmentData);
 const formSchema=manifest?analysisFormSchema(manifest,resolved):{};
 const requirement=manifest?reportRequirement(manifest):'';
 const {runtime_python,...request}=analysisRequest(projectId,selected,sources,options,location,alias,chosenRuntime?.python||manifest?.runtime?.python);
 const payload=runtime_python?{...request,runtime_python}:request;
 currentRequest.current=JSON.stringify(payload);
 const history=():Promise<void>=>{
  const signature=JSON.stringify([identity,projectId]);
  const sequence=++historySequence.current;
  return requestJson('/api/extension-host/analyses'+(projectId?`?project_id=${encodeURIComponent(projectId)}`+(source.kind==='attempt'?'&attempt_id='+encodeURIComponent(source.attempt_id):''):source.kind==='attempt'?`?attempt_id=${source.attempt_id}`:'?project_id=geometry'),undefined,undefined,{timeoutMs:15000})
   .then(data=>{if(sequence===historySequence.current&&signature===currentSource.current)setRecords(data.analyses.filter((r:Analysis)=>source.kind==='attempt'?r.sources.some(s=>s.attempt_id===source.attempt_id):r.sources.some((s:any)=>s.sha256===resolved[0]?.sha256||s.poscar===source.poscar)));})
   .catch(error=>{if(sequence===historySequence.current&&signature===currentSource.current)throw error;});
 };
 const historyCallback=useRef(history);historyCallback.current=history;
 useEffect(()=>()=>{historySequence.current++;},[identity,projectId]);
 useEffect(()=>{setAttempts([]);setRecords([]);},[identity,projectId]);
 useEffect(()=>{let live=true;void api('/runtimes').then(data=>{if(live){setRuntimes(data.runtimes);setEnvironmentData(data);}}).catch(e=>{if(live)setError(errorMessage(e));});return()=>{live=false;};},[identity,projectId]);
 useEffect(()=>{let live=true;if(source.kind==='attempt'&&projectId)void api(`/sources?project_id=${encodeURIComponent(projectId)}`).then(data=>{if(live)setAttempts(data.attempts);}).catch(e=>{if(live)setError(errorMessage(e));});return()=>{live=false;};},[identity,projectId]);
 useEffect(()=>{let live=true;setLoading(extensions.length===0);void api('/context',{selection_only:true,project_id:projectId,sources,location,alias}).then(data=>{if(live){setExtensions(data.extensions);setResolved(data.sources);setSelected(old=>data.extensions.some((e:ExtensionManifest)=>e.id===old)?old:'');setError('');}}).catch(e=>{if(live)setError(errorMessage(e));}).finally(()=>{if(live)setLoading(false);});return()=>{live=false;};},[selectionKey,location,alias,projectId,contextVersion,environmentRevision]);
 useEffect(()=>{
   setOptions(manifest?analysisOptions(manifest,preset,savedOptions[selected],resolved[0]?.stage):{});
 },[selected,manifest?.id,manifest?.version,preset,resolved[0]?.stage]);
 useEffect(()=>{if(manifest)setLocation(supportedLocation(manifest,locationPreference.current));},[selected,JSON.stringify(manifest?.execution)]);
 useEffect(()=>{setAlias(old=>old&&runtimes[old]?old:sourceRuntime(resolved[0]?.alias,runtimes));},[resolved[0]?.alias,JSON.stringify(Object.keys(runtimes))]);
 useEffect(()=>{void history().catch(e=>setError(errorMessage(e)));},[identity,projectId,JSON.stringify(resolved.map(s=>s.id))]);
 useEffect(()=>{setEnvironmentDoctor(null);},[selected,location,alias,chosenRuntime?.python]);
 const refreshEnvironment=async()=>{setBusy('environment');setError('');try{const data=await api('/runtimes');setRuntimes(data.runtimes);setEnvironmentData(data);setEnvironmentDoctor(null);setEnvironmentRevision(v=>v+1);}catch(e){setError(errorMessage(e));}finally{setBusy('');}};
 const refreshSources=async()=>{const signature=currentRequest.current;setBusy('sources');setError('');try{const data=await api('/context',{selection_only:true,project_id:projectId,sources,location,alias,refresh_sources:true});if(signature===currentRequest.current){setExtensions(data.extensions);setResolved(data.sources);}}catch(e){if(signature===currentRequest.current)setError(errorMessage(e));}finally{setBusy('');}};
 const inheritSite=async()=>{
  const host=resolved[0]?.alias;
  if(!host)return;
  setBusy('environment');setError('');
  try{
   await api('/runtimes/'+encodeURIComponent(host)+'/use-site',{});
   await refreshEnvironment();
  }catch(e){setError(errorMessage(e));}finally{setBusy('');}
 };
 const inspectEnvironment=async()=>{const before=currentRequest.current;setBusy('environment');setError('');try{const response=await api('/packages/'+selected+'/doctor',{location,alias});if(before===currentRequest.current){setEnvironmentDoctor(response.doctor);setEnvironmentRevision(v=>v+1);}}catch(e){if(before===currentRequest.current)setError(errorMessage(e));}finally{setBusy('');}};
 const refreshMetadata=async()=>{
  const before=currentRequest.current;
  try{
   let data=await api('/context',{selection_only:true,project_id:projectId,sources,location,alias});
   if(before!==currentRequest.current)return;
   if(data.sources.some((item:ResolvedSource)=>item.needs_refresh&&!item.refreshing&&item.host_state==='READY'))data=await api('/context',{selection_only:true,project_id:projectId,sources,location,alias,refresh_sources:true});
   if(before===currentRequest.current){setExtensions(data.extensions);setResolved(data.sources);}
  }catch(e){if(before===currentRequest.current)setError(errorMessage(e));}
 };
 const {element:metadataElement,visible:panelVisible}=useVisibleRefresh(source.kind==='attempt',selectionKey+'|'+location+'|'+alias,refreshMetadata);
 // The card already follows its visible runs. Only poll history for runs outside it.
 const externalRun=records.some(r=>r.extension_id===selected&&runningAnalysis(r.state)&&!cardRuns?.some(row=>row.id===r.id));
 const runningHere=externalRun||!!cardRuns?.some(r=>r.extension_id===selected&&runningAnalysis(r.state)&&r.sources.some(s=>s.attempt_id===identity));
 const historyRunning=page==='run'?externalRun:!page&&records.some(r=>runningAnalysis(r.state)||r.presentation?.status==='GENERATING'||awaitingPresentation(r));
 useEffect(()=>{if(!panelVisible||!historyRunning)return;return pollSerial(()=>historyCallback.current(),e=>setError(errorMessage(e)),page?8000:3000);},[historyRunning,panelVisible,identity,projectId,page]);
 const perform=async()=>{
  if(page==='config'||creating.current||uncertain||!ready)return;
  const signature=currentRequest.current;let receiptId='';
  creating.current=true;setBusy('run');setError('');
  try{
    const receipt=await api('/analyses',{...payload,run_note:runNote.trim(),preview_id:activeCheck?.preview_id});
    if(typeof receipt.analysis_id!=='string'||!receipt.analysis_id)throw new Error('无法读取分析创建回执；先核对分析历史。');
    receiptId=receipt.analysis_id;const record=await api('/analyses/'+receiptId);
    if(signature!==currentRequest.current)return;
    setRunNote(defaultNote);onResult?.(record);
    historySequence.current++;
    setRecords(old=>[record,...old.filter(r=>r.id!==record.id)]);
  }catch(e){if(signature===currentRequest.current){setError(errorMessage(e));showActionIssues(issueFromError(e),checkKey);if(receiptId||e instanceof TypeError||/无法连接|空响应|无法读取|HTTP (5\d\d|408)/.test(errorMessage(e)))setUncertain({id:receiptId||undefined});}}
  finally{creating.current=false;setBusy('');}
 };
 const verifyReceipt=async()=>{
  const signature=currentSource.current;setBusy('receipt');
  try{
   if(uncertain?.id){const record=await api('/analyses/'+uncertain.id);if(signature!==currentSource.current)return;setRunNote(defaultNote);onResult?.(record);setRecords(old=>[record,...old.filter(r=>r.id!==record.id)]);setUncertain(null);}
   else await history();
   if(signature===currentSource.current)setError('');
  }catch(e){if(signature===currentSource.current)setError(errorMessage(e));}finally{setBusy('');}
 };
 const shownRecords=records.filter(r=>(historyState==='all'||r.state===historyState)&&`${analysisRunTitle(r)} ${r.manifest.name} ${r.id} ${r.job_id||''}`.toLowerCase().includes(historySearch.toLowerCase()));
 const checkKey=actionCheckKey('extension',projectId||'geometry',identity);
 const contextual=(issues:ActionIssue[])=>issues.map(issue=>({...issue,target:issue.target?{projectId,nodeId:source.kind==='attempt'?(resolved[0]?.owner_node_id||resolved[0]?.node_id):undefined,...issue.target,...(cardId&&issue.target.page!=='settings'&&issue.target.field!=='run.history'?{page:issue.target.field==='extension.location'?'run':'config',nodeId:cardId,subpage:undefined}:{}),...(['extension.runtime','extension.environment'].includes(issue.code)&&manifest?{field:issue.code==='extension.runtime'&&location!=='local'&&!runtimes[alias]?'extension.remote-default':runtimeIssueField(manifest.id,location,alias)}:{})}:undefined}));
 const issues=contextual([
  ...(requirement?[{code:'extension.legacy-reports',message:requirement,target:{page:'settings',section:'extensions',field:'settings.extensions'}}]:[]),
  ...(manifest?.blocking_issues||manifest?.blockers?.map(message=>({code:'extension.legacy',message,target:{page:'results',subpage:'post',field:'extension.options'}}))||[]),
  ...(manifest?intervalIssues(manifest,options):[]),
  ...(manifest?validator.validateFormData(options,formSchema).errors.map(error=>optionIssue(error,formSchema)):[]),
  ...(!selected?[{code:'extension.choice',message:'请选择适用的扩展',target:{page:'results',subpage:'post',field:'extension.choice'}}]:[]),
  ...(location!=='local'&&!alias?[{code:'extension.runtime',message:'请登记并选择来源服务器的 Python 环境',target:{page:'settings',section:'extensions',field:'settings.extensions'}}]:[]),
  ...(environmentDoctor&&!environmentDoctor.ready?[{code:'extension.environment',message:'所选 Python 环境不可用，请修改环境或重新检查',target:{page:'settings',section:'extensions',field:'settings.extensions'}}]:[]),
  ...(extra.some(id=>!id)?[{code:'extension.extra-source',message:'请补全已添加的来源',target:{page:'results',subpage:'post',field:'extension.extra-sources'}}]:[]),
 ]);
 const latestBlockers=useRef(issues);latestBlockers.current=issues;
 const metadataPending=useRef(loading);metadataPending.current=loading;
 useActionCheck(checkKey,async()=>{for(let i=0;i<120&&metadataPending.current;i++)await new Promise<void>(resolve=>requestAnimationFrame(()=>resolve()));return latestBlockers.current;});
 const [retry,setRetry]=useState(0);
 const sourceFacts=JSON.stringify(resolved.map(s=>[s.id,s.stage,s.state,s.host_state,s.files,s.input_summary]));
 const requestKey=JSON.stringify([currentRequest.current,sourceFacts,manifest?.revision,manifest?.version,contextVersion,environmentRevision,retry]);
 const canCheck=!!manifest&&!loading&&issues.length===0&&!(page==='run'&&runningHere);
 const activeCheck=check?.key===requestKey?check:null;
 const ready=canCheck&&!!activeCheck?.preview_id&&['APPLICABLE','BASIC'].includes(activeCheck.status);
 const inputReview=activeCheck?.files?.length?<details className="extension-help">
   <summary>核对输入与交付方式 · {sources.length} 个来源</summary>
   {activeCheck.files.map((line,i)=><p key={i}>{line}</p>)}
 </details>:null;
 const forceNext=useRef(false);
 useEffect(()=>{
  if(page==='config'||!canCheck||!panelVisible||activeCheck)return;
  let live=true;
  const controller=new AbortController();
  const timer=window.setTimeout(async()=>{
   const refresh=forceNext.current;forceNext.current=false;
   try{
    const response=await fetch('/api/extension-host/preflight',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,refresh}),signal:controller.signal});
    const result=await readJson(response);
    if(live)setCheck({...result,key:requestKey});
   }catch(e){if(live)setCheck({key:requestKey,status:'CHECK_ERROR',reason:errorMessage(e)});}
  },450);
  return()=>{live=false;controller.abort();window.clearTimeout(timer);};
 },[page,canCheck,panelVisible,requestKey,activeCheck]);
 const noteField=<label className="field analysis-run-note">本次运行备注（选填）
  <textarea rows={2} maxLength={2000} placeholder="例如 k 网格 12 × 12 × 12，截断半径 8 Å" value={runNote}
   disabled={busy==='run'||!!uncertain} onChange={event=>setRunNote(event.target.value)}/>
 </label>;
 return <section ref={metadataElement} className="extension-workspace"><div className="extension-heading"><div><h3>{title}</h3></div><button className="button" onClick={manageExtensions}>扩展管理</button></div>
 <div className="extension-selection">{page!=='config'&&<><label>运行位置<select data-action-field="extension.location" aria-label="运行位置" value={location} onChange={e=>{locationPreference.current=e.target.value;setLocation(e.target.value);}}>{(manifest?.execution.locations||['local','ssh']).filter(mode=>mode==='local'||mode==='ssh').map(mode=><option key={mode} value={mode}>{{local:'本地运行',ssh:'服务器运行 · 直接命令行'}[mode]||mode}</option>)}</select></label>{location!=='local'&&<label>已有运行时<select aria-label="已有运行时" value={alias} onChange={e=>{setAlias(e.target.value);}}><option value="">先在扩展管理登记</option>{Object.keys(runtimes).map(key=><option key={key}>{key}</option>)}</select></label>}</>}{page!=='run'&&<label>扩展<select data-action-field="extension.choice" aria-label="扩展" value={selected} onChange={e=>{setSelected(e.target.value);onExtensionChange?.(e.target.value);}}><option value="">选择适用的扩展</option>{[false,true].map(blocked=>{const items=extensions.filter(e=>Boolean(e.blockers?.length)===blocked);return items.length?<optgroup key={String(blocked)} label={blocked?'需补全或不适用':'可选扩展'}>{items.map(e=><option value={e.id} key={e.id}>{e.name}</option>)}</optgroup>:null;})}</select></label>}</div>
 {page!=='config'&&location!=='local'&&!alias&&resolved[0]?.alias&&<div><button className="button" disabled={!!busy} onClick={()=>void inheritSite()}>使用 {resolved[0].alias} 已有 Python</button><button className="text-button" onClick={manageExtensions}>指定其他环境</button></div>}
 <div className="button-row"><button className="text-button" disabled={!!busy||loading} data-action-field="extension.source-refresh" onClick={()=>void refreshSources()}>{busy==='sources'?'正在刷新来源…':'刷新来源文件清单'}</button></div>{page!=='config'&&<details className="extension-runtime-choice"><DisclosureLabel>运行环境与检查</DisclosureLabel><p>{chosenRuntime?.python?'选定 Python：'+chosenRuntime.python+' · '+(chosenRuntime.inherited?'继承默认环境':'扩展单独指定'):'先登记来源服务器的已有 Python，填写参数不受影响。'}</p><div className="button-row"><button className="text-button" onClick={manageExtensions}>{location==='local'?'配置本地 Python':'登记服务器 Python'}</button><button className="text-button" disabled={!!busy||!manifest||!chosenRuntime?.python} onClick={()=>void inspectEnvironment()}>检查所选环境</button><button className="text-button" disabled={!!busy} onClick={()=>void refreshEnvironment()}>刷新环境设置</button></div>{environmentDoctor&&<p className={environmentDoctor.ready?'extension-notice':'handoff-warning'} role="status">所选环境：{environmentDoctor.ready?'可用':'不可用'}{environmentVersion(environmentDoctor)&&` · ${environmentVersion(environmentDoctor)}`} · {environmentDoctor.missing?.join('、')||environmentDoctor.reason}</p>}</details>}
 {loading&&<RemoteProgress label="正在读取来源文件和适用扩展"/>}{error&&<p className="structure-error" role="alert">{error}</p>}{!loading&&!extensions.length&&<p className="extension-empty">当前没有已启用且适用于此阶段的扩展。打开扩展管理，导入并启用所需工具。</p>}
 {uncertain&&<div className="action-error" role="alert"><strong>本次分析的创建回执未确认</strong><p>{uncertain.id?'已记录本次分析；再次读取该记录即可恢复。':'先核对分析历史与原任务，当前不会重复创建。'}</p><button className="button" disabled={!!busy} onClick={()=>void verifyReceipt()}>{uncertain.id?'读取原分析记录':'核对分析历史'}</button>{!uncertain.id&&<button className="text-button" disabled={!!busy} onClick={()=>{setUncertain(null);}}>已核对历史，允许另建分析</button>}</div>}{manifest&&page!=='run'&&<><details className="extension-help"><DisclosureLabel>扩展说明</DisclosureLabel><p>{manifest.description}</p></details> {choices&&<fieldset className="analysis-choices" disabled={!!busy||loading||!!uncertain}>
  <legend>选择分析内容</legend>
  <div>{choices.items.map(item=>{
   const disabled=resolved.some(source=>!item.stages.includes(source.stage));
   return <button key={item.value} type="button" disabled={disabled} aria-pressed={choice===item}
     onClick={()=>chooseAnalysis(item.value)}>
     <strong>{item.title}</strong><span>{item.hint}</span>
     <small>{disabled?'请从 '+item.stages.join(' / ')+' 节点打开':choice===item?'✓ 当前分析':item.stages.join(' / ')}</small>
   </button>;
  })}</div>
 </fieldset>}<div className="extension-sources" data-action-field="extension.sources"><h4>{page?'输入文件':'1. 确认来源与输入文件'}</h4>{resolved.map((s,index)=><div key={s.id}><strong>来源 {index+1} · {attempts.find(a=>a.id===s.id)?sourceCaption(attempts.find(a=>a.id===s.id)!):readableSource(s.name)}</strong><span>{s.stage} · {s.alias||'结构草稿'}</span>{s.input_summary?.seed&&<p>通道：{s.input_summary.seed}{s.input_summary.seed.endsWith('.1')?' · 上自旋':s.input_summary.seed.endsWith('.2')?' · 下自旋':''} · num_wann：{s.input_summary.num_wann??'未记录'} · DFT 父来源：{readableSource(s.input_summary.parent_name,s.input_summary.parent_attempt_id?'DFT 来源已记录':'缺少来源')} · 冻结 E_F：{s.input_summary.energy_reference?.fermi_eV==null?'缺少；请在选项中填写手动参考':s.input_summary.energy_reference.fermi_eV+' eV'}</p>}<div className="extension-source-files">{choiceInputs(manifest,options).map(role=><label key={role.role}>{role.title}<select data-action-field={`extension.input.${index+1}.${role.role}`} aria-label={`${role.title} · 来源 ${index+1}`} value={roleFiles[String(index)]?.[role.role]??role.names.find(n=>s.files.some(f=>f.name===n))??''} onChange={e=>setRoleFiles(old=>({...old,[String(index)]:{...old[String(index)],[role.role]:e.target.value}}))}><option value="">{role.required===false?'不提供（可选；组合由扩展检查）':(s.needs_refresh||s.files_incomplete)?'清单待更新':'缺少输入'}</option>{roleFiles[String(index)]?.[role.role]&&!s.files.some(f=>f.name===roleFiles[String(index)][role.role])&&<option disabled value={roleFiles[String(index)][role.role]}>{roleFiles[String(index)][role.role]} · 已不可用，请重选</option>}{role.names.filter(n=>s.files.some(f=>f.name===n)).map(n=><option key={n} value={n}>{n}{location==='ssh'&&(/\.(amn|mmn)$/i.test(n)||(s.files.find(f=>f.name===n)?.size_bytes||0)>10*1024*1024)?' · 在来源服务器准备':''}</option>)}</select></label>)}</div></div>)}</div>
 {source.kind==='attempt'&&(manifest.sources.max>1||extra.length>0)&&<div className="extension-extra"><div data-action-field="extension.extra-sources"><ExtensionSourcePicker key={selected} attempts={attempts} primary={source.attempt_id} extra={extra} maximum={manifest.sources.max} stages={manifest.stages} alias={location==='ssh'?resolved[0]?.alias:undefined} disabled={!!busy||loading} onApply={ids=>{setRoleFiles(old=>retainedSourceFiles(source.attempt_id,extra,ids,old));setExtra(ids);}}/></div><details open={extra.length>0&&extra.length<8}><DisclosureLabel>附加来源 {extra.filter(Boolean).length} 个 · 查看或逐个调整</DisclosureLabel>{extra.map((value,i)=><label key={i}>来源 {i+2}<select aria-label={`来源 ${i+2}`} value={value} disabled={!!busy||loading} onChange={e=>{setExtra(old=>old.map((s,index)=>index===i?e.target.value:s));setRoleFiles({});}}><option value="">请选择</option>{attempts.filter(a=>a.id!==source.attempt_id&&(!extra.includes(a.id)||a.id===value)&&(!manifest.stages.length||manifest.stages.includes(a.stage))&&(location!=='ssh'||a.alias===resolved[0]?.alias)).map(a=><option value={a.id} key={a.id}>{sourceCaption(a)} · {a.alias} · {a.state}</option>)}</select><button className="text-button" disabled={!!busy||loading} onClick={()=>{setExtra(old=>old.filter((_,index)=>index!==i));setRoleFiles({});}}>移除此来源</button></label>)}{extra.length+1<manifest.sources.max&&<button className="button" disabled={!!busy||loading||extra.some(id=>!id)} onClick={()=>setExtra(old=>[...old,''])}>添加来源</button>}</details></div>}

 {!page&&<>{noteField}<h4>2. 分析参数</h4></>}{issues.length>0&&<div className="handoff-warning">{issues.map((issue,i)=><p key={issue.code+i}>{issue.message}</p>)}<button className="text-button" onClick={()=>showActionIssues(issues,checkKey)}>查看修改位置</button></div>}<div data-action-field="extension.options" className="extension-options"><Suspense fallback={<p>正在载入参数表单…</p>}><ExtensionForm parametersOnly={page==='config'} actionKey={checkKey} locked={Boolean(uncertain)||loading} manifest={manifest} schema={formSchema} sourceSpinors={resolved.some(s=>s.input_summary?.spinors===true||s.input_summary?.spinors==='true')} value={options} onChange={value=>{setOptions(value);saveOptions(old=>({...old,[selected]:value}));}} onBlocked={issues=>showActionIssues(contextual(issues),checkKey)} onSubmit={()=>void perform()} onCheck={()=>{forceNext.current=true;setRetry(v=>v+1);}} checkResult={canCheck?(activeCheck||{status:'CHECKING',reason:'正在核对环境和所选来源…'}):null} running={records.some(r=>r.extension_id===selected&&runningAnalysis(r.state))} busy={!!busy} blocked={!ready} label="运行分析"/></Suspense></div>
 {inputReview}{activeCheck?.script&&<details><DisclosureLabel>查看远端运行脚本</DisclosureLabel><pre className="input-text">{activeCheck.script}</pre></details>}{busy&&<RemoteProgress label={busy==='environment'?'正在检查所选 Python 环境':busy==='receipt'?'正在核对原分析记录':busy==='run'?'正在创建独立分析记录':busy==='preview'?'正在生成服务器运行脚本':'正在检查来源与选项'}/>}</>}
 {page==='run'&&<><h4>{choice?.title||manifest?.name||'请先在参数页选择扩展'}</h4>{noteField}
 {issues.map((issue,i)=><p role="status" key={i}>{issue.message}</p>)}
 {issues.length>0&&<button className="text-button" onClick={()=>showActionIssues(issues,checkKey)}>查看修改位置</button>}
 <p role="status">{runningHere?'正在分析，进度见上方运行记录。':activeCheck?.reason||(canCheck?'正在检查运行条件…':'请核对来源、参数及运行环境。')}</p>
 {inputReview}{activeCheck?.script&&<details><summary>运行脚本</summary><pre>{activeCheck.script}</pre></details>}
 <div className="action-row"><button className="button" disabled={!canCheck||!!busy} onClick={()=>{forceNext.current=true;setRetry(v=>v+1);}}>重新检查</button>
 <button className="button primary" disabled={!ready||!!busy||!!uncertain||runningHere} onClick={()=>void perform()}>{busy==='run'?'正在创建分析…':'按当前参数运行分析'}</button></div></>}
 {!page&&<div className="extension-history"><div className="extension-heading"><h3>分析历史</h3><button className="text-button" onClick={()=>void history().catch(e=>setError(errorMessage(e)))}>刷新记录</button></div><div className="filter-bar"><label>搜索分析<input value={historySearch} onChange={e=>setHistorySearch(e.target.value)} placeholder="名称、作业号"/></label><label>分析状态<select value={historyState} onChange={e=>setHistoryState(e.target.value)}><option value="all">全部状态</option>{[...new Set(records.map(r=>r.state))].map(state=><option key={state} value={state}>{analysisLabel(state)}</option>)}</select></label><span>{shownRecords.length} / {records.length} 条</span></div>{shownRecords.length===0?<p>暂无匹配的分析记录。</p>:<HistoryList rows={shownRecords} context={identity+projectId+historySearch+historyState} render={(record,index)=><div className="history-row" key={record.id}><DeleteRecord kind="analyses" id={record.id} state={record.state} label={analysisRunTitle(record)} onChanged={history}/><details open={index===0} className="analysis-history-record"><DisclosureLabel>{analysisRunTitle(record)} · {analysisLabel(record.state)} · {new Date(record.created_at).toLocaleString()}</DisclosureLabel>{record.state==='PAUSED'&&<button className="button" disabled={!!busy} onClick={()=>void api('/analyses/'+record.id+'/resume',{}).then(history).catch(e=>setError(errorMessage(e)))}>继续此暂停分析</button>}{cardId&&record.state==='COMPLETED'&&record.extension_id===selected&&<button className="button" onClick={()=>onResult?.(record)}>关联这次结果到当前卡片</button>}<ExtensionResult inHistory key={record.id} record={record} onChanged={history} onRefresh={async()=>{const updated=await api('/analyses/'+record.id+'/refresh',{});await history();return updated;}}/></details></div>}/>}<RecycleBin key={projectId||identity} kind="analyses" projectId={projectId||'geometry'} title="分析回收区" onChanged={history}/></div>}</section>;
}
