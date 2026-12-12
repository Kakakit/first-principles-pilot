import FrozenInputPreview from './FrozenInputPreview';
import {evidenceDetails} from './contentEvidence';
import DisclosureLabel from './DisclosureLabel';
import CommandOutput from './CommandOutput';
import {calculationKind} from './scanNodes';
import CancelTask from './CancelTask';
import {normalizedParameterValue,windowTags,relativeValues,parameterChanges,preserveParameterEdits,bandSettings,type WannierDraft as ChannelDraft} from './wannierDraft';
import {attemptLabel} from './humanLabels';
import {scfSourceId,type LineageAttempt} from './wannierLineage';
import {useSubmissionDraft} from './useSubmissionDraft';
import {sameCapacityTarget} from './executionUi';
import {DeleteRecord} from './RecordCleanup';
import HistoryList from './HistoryList';
import ServerPanel from './ServerPanel';
import {runtimeFor} from './submissionDefaults';
import SubmitConfirmation from './SubmitConfirmation';
import {errorMessage,requestJson} from './apiClient';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import type {Project} from './model';
import type {RegisteredProfile, ServerConfig, ServerPreview, ServerProbe} from './executionUi';
import InteractivePlot from './InteractivePlot';
import RemoteProgress from './RemoteProgress';
import PyW90AdvicePanel from './PyW90AdvicePanel';

type Attempt=LineageAttempt & {parent_attempt_id?:string;profile?:{ppn?:number;ntasks?:number};id:string;state:string;node_id:string;owner_node_id?:string;execution_scope?:string;parameter_summary?:string;job_id?:string;config:{alias:string;scheduler?:string};remote_path_absolute?:string;kind?:string;stage_slug?:string;evidence?:Record<string,unknown>;source_file_plan?:Record<string,{target:string;mode:string;size_bytes:number}>;dependency_snapshot?:{upstream_attempt_id?:string}};
type Source={matrix_dimensions?:{amn:number[];mmn:number[];eig:number[]};energy_reference?:EnergyReference;source_path:string;win_source_name:string;source_job_id?:string;files:Record<string,{sha256?:string;size_bytes:number;mtime?:string;verification_mode?:string}>;win:string;spinors?:string;parameters:Record<string,string>};
type Script={alias:string;name:string;sha256:string;evidence:string};
type WinParameter={tag:string;label:string;type:string;unit:string;choices?:string[];group:string;help:string};
type BandPath={project_id:string;band_attempt_id:string;parent_attempt_id:string;scf_attempt_id:string;alias:string;kpoints_sha256:string;path_sha256:string;path_lines:string[];bands_num_points:number;source_path:string;generator:string;warnings?:string[];pyw90_run?:{arguments:string[];stdout:string;stderr:string;exit_code:number}};
type EnergyReference={fermi_eV:number;vbm_eV:number|null;cbm_eV:number|null;fermi_source:string;outcar_sha256:string;remote_path:string};
const api=requestJson;
export default function WannierPanel({project,initialNodeId,embedded=false,view,onReview,onConfigure,onDraft,batchBaseline=false}:{batchBaseline?:boolean;project:Project;initialNodeId:string|null;embedded?:boolean;view?:'config'|'run';onReview?:()=>void;onConfigure?:()=>void;onDraft?:(nodeId:string,key:string,value:ChannelDraft)=>void}){
  const nodes=project.nodes.filter(item=>calculationKind(item,project)==='wannier90');
  const submissionKey='wannier:'+project.id+':'+initialNodeId;
  const [frozen,setFrozen]=useSubmissionDraft(submissionKey+':frozen',''),[frozenRows,setFrozenRows]=useState<{id:string;seed:string;alias:string;input_reason:string;created_at:string;parent_attempt_id?:string;win_sha256?:string}[]>([]),[confirmOpen,setConfirmOpen]=useState(false);
  const [nodeId,setNodeId]=useState(nodes.some(item=>item.id===initialNodeId)?initialNodeId||'':nodes[0]?.id||'');
  const [config,setConfig]=useSubmissionDraft<ServerConfig|null>(submissionKey+':config',null);
  const [profiles,setProfiles]=useState<RegisteredProfile[]>([]);
  const [attempts,setAttempts]=useState<Attempt[]>([]);
  const [scripts,setScripts]=useState<Script[]>([]);
  const [parameterCatalog,setParameterCatalog]=useState<WinParameter[]>([]);
  const [parameterDraft,setParameterDraft]=useState<Record<string,string>>({});
  const [appliedParameters,setAppliedParameters]=useState<Record<string,string>>({});
  const [templates,setTemplates]=useState<{id:string;name:string;alias:string;program:string}[]>([]);
  const [probe,setProbe]=useSubmissionDraft<ServerProbe|null>(submissionKey+':probe',null);
  const [preview,setPreview]=useState<ServerPreview|null>(null);
  const [source,setSource]=useState<Source|null>(null);
  const [energyReference,setEnergyReference]=useState<EnergyReference|null>(null);
  const [energyError,setEnergyError]=useState('');
  const [energyLoading,setEnergyLoading]=useState(false);
  const storedNode=project.nodes.find(n=>n.id===initialNodeId);
  const storedDraft=(storedNode?.data.wannierDrafts as Record<string,ChannelDraft>|undefined)?.[String(storedNode?.data.activeWannierDraft||'')];
  const [parentId,setParentId]=useState(storedDraft?.parent_id||'');
  const [bandId,setBandId]=useState(''),[bandPath,setBandPath]=useState<BandPath|null>(null);
  const [bandEnabled,setBandEnabled]=useState(false),[bandLines,setBandLines]=useState(''),[bandPoints,setBandPoints]=useState('');
  const [bandDirty,setBandDirty]=useState(false);
  const [seeds,setSeeds]=useState<string[]>([]);
  const [seed,setSeed]=useState(storedDraft?.seed||'');
  const [computeNode,setComputeNode]=useSubmissionDraft(submissionKey+':computeNode','');
  const [cores,setCores]=useSubmissionDraft(submissionKey+':cores','');
  const [resourceReason,setResourceReason]=useSubmissionDraft(submissionKey+':resourceReason','');
  const [inputReason,setInputReason]=useState('');
  const [win,setWin]=useState('');
  const [rawDirty,setRawDirty]=useState(false),[winHash,setWinHash]=useState('');
  useEffect(()=>{let live=true;setWinHash('');const stored=(project.nodes.find(n=>n.id===nodeId)?.data.wannierDrafts as Record<string,ChannelDraft>|undefined)?.[String(project.nodes.find(n=>n.id===nodeId)?.data.activeWannierDraft||'')];const text=win||stored?.win;if(text)void crypto.subtle.digest('SHA-256',new TextEncoder().encode(text)).then(hash=>{if(live)setWinHash(Array.from(new Uint8Array(hash)).map(v=>v.toString(16).padStart(2,'0')).join(''));});return()=>{live=false;};},[win,project.nodes,nodeId]);
  const draftCallback=useRef(onDraft);draftCallback.current=onDraft;
  const [templateId,setTemplateId]=useSubmissionDraft(submissionKey+':templateId','');
  const [prepared,setPrepared]=useState<Attempt&{script:string;bundle_id:string;note:string}|null>(null);
  const [busy,setBusy]=useState(false);
  const [busyStep,setBusyStep]=useState('');
  const [error,setError]=useState('');
  const [message,setMessage]=useState('');
  const node=nodes.find(item=>item.id===nodeId);
  const parents=useMemo(()=>new Set(project.edges.filter(edge=>edge.target===nodeId).map(edge=>edge.source)),[project.edges,nodeId]);
  const candidates=attempts.filter(item=>parents.has(item.owner_node_id||item.execution_scope||item.node_id)&&item.state==='COMPLETED'&&item.config.alias===config?.alias);
  const computedNodes=(probe?.preflight.hosts.flatMap(host=>host.nodes)||[]).filter(item=>item.STATUS!=='EXCLUDED');
  const draftKey=(channel:string)=>`fpilot-w90-draft-v2:${project.id}:${nodeId}:${parentId}:${config?.alias||''}:${channel}`;
  const pendingDraft=useRef<{key:string;value:ChannelDraft}|null>(null);
  const flushDraft=useCallback(()=>{
    const pending=pendingDraft.current;if(!pending)return;
    try{sessionStorage.setItem(pending.key,JSON.stringify(pending.value));draftCallback.current?.(nodeId,pending.key,pending.value);pendingDraft.current=null;}catch{/* 当前页面中的参数仍可继续编辑 */}
  },[nodeId]);
  useEffect(()=>{
    window.addEventListener('pagehide',flushDraft);
    return()=>{window.removeEventListener('pagehide',flushDraft);flushDraft();};
  },[flushDraft]);
  useEffect(()=>{
    if(!seed||!source)return;
    const draft:ChannelDraft={parent_id:parentId,alias:config?.alias||'',seed,energyReference,rawDirty,bandDirty,sourceHash:source?.files[source.win_source_name].sha256||'',win,parameters:parameterDraft,applied:appliedParameters,inputReason,bandPath,bandId,bandEnabled,bandLines,bandPoints};
    const key=draftKey(seed);
    if(pendingDraft.current?.key!==key)flushDraft();
    pendingDraft.current={key,value:draft};
    const timer=window.setTimeout(flushDraft,250);
    return()=>window.clearTimeout(timer);
  },[source,seed,win,parameterDraft,appliedParameters,inputReason,bandPath,bandId,bandEnabled,bandLines,bandPoints,energyReference,rawDirty,bandDirty,project.id,nodeId,parentId,config?.alias,flushDraft]);
  const edits=parameterChanges(parameterDraft,appliedParameters);
  const parametersPending=edits.length>0;
  const invalidate=(level:'all'|'source'|'preview'='all')=>{setPrepared(null);if(level==='all'){setProbe(null);setPreview(null);setSource(null);setEnergyReference(null);setEnergyError('');setParentId('');setSeeds([]);setSeed('');setComputeNode('');}else if(level==='source'){setSource(null);setEnergyReference(null);setEnergyError('');setPreview(null);}else setPreview(null);};
  const loadEnergy=async()=>{if(!parentId)return;setBusy(true);setEnergyLoading(true);setEnergyError('');try{const reference:EnergyReference=await api(`/api/wannier90/energy-reference?project_id=${encodeURIComponent(project.id)}&attempt_id=${encodeURIComponent(parentId)}`);setEnergyReference(reference);if(source&&!parametersPending&&!rawDirty){const parsed=await api('/api/wannier90/win-edit',{win,changes:{}});const relative=relativeValues(parsed.parameters,reference.fermi_eV);setParameterDraft(relative);setAppliedParameters(relative);}}catch(e){setEnergyError(errorMessage(e));}finally{setEnergyLoading(false);setBusy(false);}};
  const load=async()=>{
    const results=await Promise.allSettled([api('/api/server'),api(`/api/execution?project_id=${encodeURIComponent(project.id)}`),api('/api/wannier90/scripts'),api('/api/job-templates'),api('/api/wannier90/parameters')]);
    const [server,history,choices,saved,parameters]=results;
    if(server.status==='fulfilled'){setConfig(old=>old||{...server.value.config,name:'wannier90'});setProfiles(server.value.registered_profiles||[]);}
    if(history.status==='fulfilled')setAttempts(history.value);
    if(choices.status==='fulfilled')setScripts(choices.value);
    if(saved.status==='fulfilled')setTemplates(saved.value);
    if(parameters.status==='fulfilled')setParameterCatalog(parameters.value);
    setError(results.some(result=>result.status==='rejected')?'部分资料未能读取；参数目录或服务器恢复后可点击“重新载入”。':'');
  };
  useEffect(()=>{void load();},[project.id]);
  const loadFrozen=async()=>{const rows=await api('/api/wannier90/configurations?project_id='+encodeURIComponent(project.id)+'&node_id='+encodeURIComponent(nodeId));setFrozenRows(rows);setFrozen(value=>rows.some((row:{id:string})=>row.id===value)?value:rows[0]?.id||'');};
  useEffect(()=>{void loadFrozen().catch(e=>setError(errorMessage(e)));const changed=()=>void loadFrozen().catch(e=>setError(errorMessage(e)));window.addEventListener('fpilot:history-changed',changed);return()=>window.removeEventListener('fpilot:history-changed',changed);},[project.id,nodeId]);
  useEffect(()=>{if(!parentId&&candidates.length)setParentId(candidates[0].id);},[parentId,candidates.map(c=>c.id).join(',')]);
  useEffect(()=>{const row=frozenRows.find(r=>r.id===frozen);if(view!=='run'||!row||!config||row.alias===config.alias)return;let active=true;void api('/api/workbench-settings').then(settings=>{if(active){setConfig(runtimeFor(config,profiles,settings,row.alias,'wannier90'));invalidate('preview');setProbe(null);setComputeNode('');}}).catch(e=>{if(active)setError(errorMessage(e));});return()=>{active=false;};},[frozen,frozenRows.length,view,config?.alias]);
  const freezeConfiguration=async()=>{if(!config)return;setBusy(true);setError('');try{if(parametersPending||rawDirty||bandDirty)throw new Error('请先应用或解析当前草稿');const frozenPath=bandEnabled&&bandPath?{...bandPath,path_lines:bandLines.split('\n').map(line=>line.trim()).filter(Boolean),bands_num_points:Number(bandPoints)}:null;const value=await api('/api/wannier90/configurations/freeze',{project,node_id:nodeId,parent_id:parentId,alias:config.alias,input_reason:inputReason,win,seed,energy_reference:energyReference,band_path:frozenPath});setFrozen(value.id);setFrozenRows(old=>[value,...old]);onReview?.();}catch(e){setError(errorMessage(e));}finally{setBusy(false);}};

  const run=async(action:'probe'|'discover'|'inspect'|'preview'|'prepare'|'submit'|'refresh',force=false)=>{
    if(!config||!node)return;setBusy(true);setBusyStep(({probe:'正在诊断主机资源',discover:'正在发现接口文件组',inspect:'正在载入 .win 与来源摘要',preview:'正在预览资源与脚本',prepare:'正在核对来源并准备新 attempt',submit:'正在提交并等待准确回执',refresh:'正在读取任务状态'} as const)[action]);setError('');
    try{
      if(action==='probe'){
        const value=await api('/api/wannier90/probe',{config});setProbe(value);setPreview(null);setPrepared(null);setMessage('实时资源诊断完成；请选择计算节点。');
      }else if(action==='discover'){
        const value=await api('/api/wannier90/discover',{project,node_id:nodeId,parent_id:parentId,alias:config.alias});
        setSeeds(value.seeds);setSeed(value.seeds.length===1?value.seeds[0]:'');setSource(null);
        const missing = Object.values(value.incomplete || {}).flat().join('、');
        setMessage('可用通道：' + value.seeds.join('、') + (missing ? '。其他通道缺少或为空：' + missing : '。'));
      }else if(action==='inspect'){
        const value:Source=await api('/api/wannier90/inspect',{project,node_id:nodeId,parent_id:parentId,alias:config.alias,seed,force});
        setEnergyLoading(true);setEnergyReference(null);setEnergyError('');
        const saved=JSON.stringify((node?.data.wannierDrafts as Record<string,ChannelDraft>|undefined)?.[draftKey(seed)]||Object.values((node?.data.wannierDrafts as Record<string,ChannelDraft>|undefined)||{}).find(d=>d.parent_id===parentId&&d.alias===config.alias&&d.seed===seed)||null)||sessionStorage.getItem(draftKey(seed));
        const legacy=sessionStorage.getItem(draftKey(seed));
        let draft:ChannelDraft|null=null;
        if(saved||legacy){try{const parsed=JSON.parse(saved==='null'?legacy||'null':saved!) as ChannelDraft;if(parsed&&parsed.sourceHash===value.files[value.win_source_name].sha256)draft=parsed;}catch{/* discard invalid session draft */}}
        let reference:EnergyReference|null=null;
        setBusyStep('接口文件已核对，正在读取 OUTCAR 能量参考');
        try{reference=value.energy_reference||null;if(!reference)throw new Error('来源 OUTCAR 尚无可读能量参考');setEnergyReference(reference);}catch(caught){setEnergyError(errorMessage(caught));}finally{setEnergyLoading(false);}
        const relative:Record<string,string>=reference?relativeValues(value.parameters,reference.fermi_eV):Object.fromEntries(Object.entries(value.parameters).map(([tag,v])=>[tag,windowTags.has(tag)?'':v]));
        const finalWin=draft?.sourceHash?draft.win:value.win;let parsedValues=relative;let parseFailed=false;try{const parsed=await api('/api/wannier90/win-edit',{win:finalWin,changes:{},source_win:value.win});parsedValues=relativeValues(parsed.parameters,reference?.fermi_eV);}catch(e){parseFailed=true;setError(errorMessage(e));}setWin(finalWin);setRawDirty(parseFailed);setParameterDraft({...parsedValues,...(!draft?.rawDirty?draft?.parameters||{}:{})});setAppliedParameters(parsedValues);setInputReason(draft?.inputReason??'');setBandPath(draft?.bandPath||null);setBandId(draft?.bandId||'');const band=bandSettings(finalWin);setBandEnabled(draft?.bandDirty?!!draft.bandEnabled:band.enabled);setBandLines(draft?.bandDirty?draft.bandLines||'':band.lines);setBandPoints(draft?.bandDirty?draft.bandPoints||'':band.points);setBandDirty(!!draft?.bandDirty||(band.enabled&&!draft?.bandPath));setPrepared(null);
        setSource(value);setMessage(reference?(draft?'已核对远端四文件并恢复该通道的独立参数草稿。':'已核对远端四文件并载入 .win；大型矩阵未回传。'):'接口文件和 .win 已载入；OUTCAR 能量参考暂不可用，请单独重试。');
      }else if(action==='preview'){
        const value=await api('/api/wannier90/preview',{config,probe_id:probe?.id||'',node:computeNode,cores:cores?Number(cores):null,resource_reason:resourceReason,template_id:templateId||null});
        setPreview(value);setPrepared(null);setMessage('资源与脚本预览已生成；尚未提交。');
      }else if(action==='prepare'){
        if(!frozen)throw new Error('请先在计算配置中冻结 Wannier90 输入');
        
        const value=await api('/api/wannier90/prepare',{project,node_id:nodeId,parent_id:parentId||'frozen',config,probe_id:probe?.id||'',node:computeNode,cores:cores?Number(cores):null,resource_reason:resourceReason,input_reason:inputReason,win,template_id:templateId||null,seed,energy_reference:energyReference,frozen_id:frozen});
        setPrepared(value);setConfirmOpen(true);
      }else if(prepared){
        const value=await api(`/api/execution/${prepared.id}/${action}`,{});
        setPrepared(value);setMessage(action==='submit'?(value.not_dispatched?'实时复核未通过，没有调用调度器；草稿和节点选择保留。':'提交回执已记录；请核对 job ID。'):'状态已刷新。');
        setAttempts(await api(`/api/execution?project_id=${encodeURIComponent(project.id)}`));
      }
    }catch(caught){setError(errorMessage(caught));}finally{setBusy(false);setBusyStep('');setEnergyLoading(false);}
  };
  const selectHost=(alias:string)=>{
    const selected=profiles.find(item=>item.alias===alias);
    if(!selected||!config)return;
    setConfig({...config,alias,scheduler:selected.scheduler.toLowerCase(),queue:selected.queue,mpi_executable:selected.mpi_executable,vasp_executable:selected.vasp_executable,environment_script:selected.environment_script,module:selected.module,launcher:selected.launcher,runtime_environment:selected.runtime_environment,pmi_library:selected.pmi_library,pmi_type:selected.pmi_type});
    invalidate();setTemplateId('');
  };
  const imported=async(file:File)=>{
    if(!config)return;setBusy(true);setError('');
    try{
      if(file.size>65536)throw new Error('脚本超过 64 KiB');
      const text=await file.text();const scheduler=config.scheduler?.toLowerCase().includes('slurm')?'slurm':'pbs';
      const result=await api('/api/job-templates',{script:text,name:file.name,scheduler,alias:config.alias,program:'wannier90',source:file.name});
      setTemplates(await api('/api/job-templates'));
      setTemplateId(result.id);setPreview(null);setPrepared(null);setMessage('用户脚本已保存并选择；正文由您核对。');
    }catch(caught){setError(errorMessage(caught));}finally{setBusy(false);}
  };
  const parseRaw=async()=>{setBusy(true);setError('');try{const result=await api('/api/wannier90/win-edit',{win,changes:{},fermi_eV:energyReference?.fermi_eV,source_win:source?.win});const relative=relativeValues(result.parameters,energyReference?.fermi_eV);setWin(result.win);setParameterDraft(relative);setAppliedParameters(relative);if(!bandDirty){const settings=bandSettings(result.win);setBandEnabled(settings.enabled);setBandLines(settings.lines);setBandPoints(settings.points);setBandDirty(false);}setRawDirty(false);setPrepared(null);setMessage('原文已解析，参数表与最终 .win 一致，已有能量注释已更新。');}catch(e){setRawDirty(true);setError(errorMessage(e));}finally{setBusy(false);}};
  const applyParameters=async()=>{
    if(rawDirty){await parseRaw();return;}
    const changes=Object.fromEntries(edits.filter(e=>e.action!=='remove').map(e=>[e.tag,e.value]));const remove=edits.filter(e=>e.action==='remove').map(e=>e.tag);
    if(Object.keys(changes).some(tag=>windowTags.has(tag))&&!energyReference){setEnergyError('先读取费米参考，再写入相对窗口值。');return;}
    if(!edits.length)return;setBusy(true);setError('');
    try{const result=await api('/api/wannier90/win-edit',{win,changes,remove,fermi_eV:energyReference?.fermi_eV,source_win:source?.win});const relative=relativeValues(result.parameters,energyReference?.fermi_eV);setWin(result.win);setAppliedParameters(relative);setParameterDraft(relative);if(!bandDirty){const settings=bandSettings(result.win);setBandEnabled(settings.enabled);setBandLines(settings.lines);setBandPoints(settings.points);}setPrepared(null);setRawDirty(false);setMessage('新增、修改和删除已应用到 .win；能窗附有费米能级和 E−E_F 注释，尚未冻结。');}catch(e){setError(errorMessage(e));}finally{setBusy(false);}
  };
  const adoptAdvice=(values:Record<string,number>)=>{setParameterDraft(old=>({...old,...Object.fromEntries(Object.entries(values).filter(([tag,value])=>windowTags.has(tag)&&Number.isFinite(value)).map(([tag,value])=>[tag,String(value)]))}));setPrepared(null);setMessage('已填入所选相对能窗；请核对并点击“应用参数到 .win”。');};
  const parentAttempt=attempts.find(item=>item.id===parentId);
  const bandChoices=attempts.filter(item=>item.state==='COMPLETED'&&item.config?.alias===config?.alias&&calculationKind(project.nodes.find(node=>node.id===(item.owner_node_id||item.execution_scope||item.node_id)),project)==='bands'&&Boolean(scfSourceId(parentAttempt))&&scfSourceId(item)===scfSourceId(parentAttempt));
  useEffect(()=>{if(bandId&&!bandChoices.some(item=>item.id===bandId)){setBandId('');setBandPath(null);setBandEnabled(false);setPrepared(null);}},[parentId,config?.alias,bandChoices.map(item=>item.id).join(',')]);
  const acceptPathWin=(result:{win:string;parameters:Record<string,string>})=>{
    const applied=relativeValues(result.parameters,energyReference?.fermi_eV);
    setParameterDraft(current=>preserveParameterEdits(current,appliedParameters,applied));setAppliedParameters(applied);
    const settings=bandSettings(result.win);setWin(result.win);setBandEnabled(settings.enabled);setBandLines(settings.lines);setBandPoints(settings.points);setBandDirty(false);setRawDirty(false);setPrepared(null);
  };
  const prepareBandPath=async()=>{
    if(!config||!bandId||!source)return;setBusy(true);setBusyStep('正在核对同源 DFT 的 KPOINTS 路径');setError('');
    try{
      const proposal:BandPath=await api('/api/wannier90/band-path',{project,node_id:nodeId,parent_id:parentId,alias:config.alias,band_attempt_id:bandId},undefined,{timeoutMs:180000});
      setBandPath(proposal);setBandLines(proposal.path_lines.join('\n'));setBandPoints(String(proposal.bands_num_points));setBandEnabled(true);setBandDirty(true);setPrepared(null);
      if(rawDirty){setMessage('DFT 路径已获取并保留；请先解析 .win 原文，再应用路径。');return;}
      setBusyStep('路径已生成，正在写入本次 .win 草稿');
      const result=await api('/api/wannier90/band-path/apply',{win,proposal,path_lines:proposal.path_lines,bands_num_points:proposal.bands_num_points,enabled:true});
      acceptPathWin(result);setMessage('路径已写入 .win，bands_plot 已打开；未应用的参数草稿保留，请继续核对。');
    }catch(caught){setError(errorMessage(caught));}finally{setBusy(false);setBusyStep('');}
  };
  const applyBandPath=async(enabled=bandEnabled)=>{
    if(!bandPath||rawDirty)return;setBusy(true);setError('');
    try{
      const result=await api('/api/wannier90/band-path/apply',{win,proposal:bandPath,path_lines:bandLines.split('\n').map(line=>line.trim()).filter(Boolean),bands_num_points:Number(bandPoints),enabled});
      acceptPathWin(result);setMessage(enabled?'能带路径已写入 .win；未应用参数保留，尚未冻结。':'本次已关闭 Wannier 能带输出；未应用参数保留。');
    }catch(caught){setError(errorMessage(caught));}finally{setBusy(false);}
  };
  const dosChoices=attempts.filter(item=>item.state==='COMPLETED'&&item.config?.alias===config?.alias&&calculationKind(project.nodes.find(node=>node.id===(item.owner_node_id||item.execution_scope||item.node_id)),project)==='dos'&&Boolean(scfSourceId(parentAttempt))&&scfSourceId(item)===scfSourceId(parentAttempt));
  const adoption=node?.data.windowAdoption as import('./windowScan').WindowAdoption|undefined;
  const loadAdoption=async()=>{if(!adoption||!config)return;setBusy(true);setBusyStep('正在核对并载入扫描窗口草稿');setError('');try{
    const settings=await api('/api/workbench-settings');const runtime={...runtimeFor(config,profiles,settings,adoption.alias,'wannier90'),name:'wannier90'};
    const checked:Source=await api('/api/wannier90/inspect',{project,node_id:nodeId,parent_id:adoption.parent_id,alias:adoption.alias,seed:adoption.seed});
    const reference:EnergyReference=await api(`/api/wannier90/energy-reference?project_id=${encodeURIComponent(project.id)}&attempt_id=${encodeURIComponent(adoption.parent_id)}`);
    if(reference.outcar_sha256!==adoption.energy_reference.outcar_sha256||reference.fermi_eV!==adoption.energy_reference.fermi_eV)throw new Error('扫描来源费米参考已变化，请重新审查');
    const relative=relativeValues(adoption.parameters,reference.fermi_eV);setConfig(runtime);setParentId(adoption.parent_id);setSeeds([adoption.seed]);setSeed(adoption.seed);setSource(checked);setEnergyReference(reference);setWin(adoption.win);setRawDirty(false);setParameterDraft(relative);setAppliedParameters(relative);setInputReason(adoption.input_reason);
    const path=adoption.band_path as BandPath|null;setBandPath(path);setBandId(path?.band_attempt_id||'');setBandEnabled(!!path);setBandLines(path?.path_lines.join('\n')||'');setBandPoints(path?String(path.bands_num_points):'');setBandDirty(false);setPrepared(null);setMessage('扫描窗口已载入新草稿；请核对并重新冻结，历史输入未修改。');
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);setBusyStep('');}};
  const renderParameters=(items:WinParameter[])=><div className="wannier-parameter-list">{items.map(item=>{
    const value=parameterDraft[item.tag]||'';
    const disabled=busy||rawDirty;
    const change=(next:string)=>{
      setParameterDraft(old=>({...old,[item.tag]:next}));
      setPrepared(null);
    };
    const isBoolean=item.type==='boolean';
    const Field=isBoolean?'div':'label';
    return <Field className="field" key={item.tag}>
      <span className="wannier-parameter-name"><strong>{item.label}</strong><code>{item.tag}{item.unit?' / '+item.unit:''}{windowTags.has(item.tag)?'（相对 E_F）':''}</code></span>
      {isBoolean?<div className="boolean-parameter" role="group" aria-label={item.tag}>
        {[['.true.', '开启'],['.false.', '关闭'],['', '程序默认']].map(([next,label])=>
          <button type="button" key={label} disabled={disabled} aria-pressed={normalizedParameterValue(value)===normalizedParameterValue(next)} onClick={()=>change(next)}>{label}</button>)}
      </div>:item.choices?<select disabled={disabled} value={value} onChange={e=>change(e.target.value)}>
        <option value="">删除／使用程序默认</option>{item.choices.map(choice=><option key={choice} value={choice}>{choice}</option>)}
      </select>:<input disabled={disabled} value={value} onChange={e=>setParameterDraft(old=>({...old,[item.tag]:e.target.value}))} placeholder="未设置 / 程序默认"/>}
      {item.help&&<small>{item.help}</small>}
      {windowTags.has(item.tag)&&value.trim()&&energyReference&&Number.isFinite(Number(value))&&<small>将写入 .win：{(Number(value)+energyReference.fermi_eV).toFixed(6)} eV</small>}
    </Field>;
  })}</div>;
  return <section className="input-workspace"><h2>Wannier90 局域化 · {project.name}</h2><p>直接使用已完成 VASP-Wannier attempt 的一组 .win/.amn/.mmn/.eig。矩阵留在同一服务器，按来源合同核验。先核对来源和 .win，再进入运行审阅。</p>
    {view!=='run'&&adoption&&<section className="input-submit-card"><h3>已采用的能窗草稿</h3><p>{adoption.alias} · {adoption.seed} · 来源为你选择的迭代结果。</p><button className="button primary" disabled={busy||!config} onClick={()=>void loadAdoption()}>载入扫描窗口并重新审查</button></section>}
    {!parameterCatalog.length&&<p className="handoff-warning">参数目录尚未载入。<button className="button" onClick={()=>void load()}>重新载入参数目录</button></p>}
    {!embedded&&<label className="workbench-field-line prominent-node-choice"><span className="field-line-name"><strong>Wannier90 节点</strong></span><select disabled={busy} value={nodeId} onChange={e=>{setNodeId(e.target.value);invalidate();}}>{nodes.map(item=><option key={item.id} value={item.id}>{item.data.label}</option>)}</select></label>}
    {!(view==='run')&&<div >
    <div className="parameter-grid"><label className="field">服务器<select disabled={busy} value={config?.alias||''} onChange={e=>selectHost(e.target.value)}>{profiles.map(item=><option key={item.alias} value={item.alias} disabled={!item.selectable}>{item.alias} · {item.scheduler}</option>)}</select></label>
    </div><label className="field">上游 VASP-Wannier attempt<select disabled={busy} value={parentId} onChange={e=>{setParentId(e.target.value);setSeeds([]);setSeed('');setSource(null);setEnergyReference(null);setBandPath(null);setBandId('');setBandEnabled(false);setPrepared(null);}}><option value="">请选择同项目、同服务器且已完成的来源</option>{candidates.map(item=><option key={item.id} value={item.id}>{attemptLabel(item,project)}</option>)}</select></label>
    <button className="button" disabled={!parentId||busy} onClick={()=>void run('discover')}>查找接口文件组</button>
    {seeds.length>0&&<label className="prominent-node-choice"><strong>本次 Wannier90 通道 / seed</strong><select disabled={busy} value={seed} onChange={e=>{setSeed(e.target.value);setSource(null);setEnergyReference(null);setWin('');setParameterDraft({});setAppliedParameters({});setInputReason('');setBandPath(null);setBandId('');setBandEnabled(false);setPrepared(null);}}><option value="">请选择一组</option>{seeds.map(item=><option key={item} value={item}>{item}{item.endsWith('.1')?' · 共线通道 1':item.endsWith('.2')?' · 共线通道 2':' · 单组 / SOC spinor'}</option>)}</select></label>}
    <button className="button" disabled={!seed||busy} onClick={()=>void run('inspect')}>载入与审查 .win</button>{source&&<button className="button" disabled={busy} onClick={()=>void run('inspect',true)}>刷新远端来源</button>}
    {source&&!energyReference&&!energyLoading&&<p className="handoff-warning">.win 已载入；能量参考尚不可用。{energyError&&<>原因：{energyError}。</>}<button className="button" disabled={busy} onClick={()=>void loadEnergy()}>重试读取 OUTCAR 能量</button></p>}
    {energyReference&&<section className="input-submit-card"><h3>VASP-Wannier 能量参考</h3><p>费米能级 E_F = {energyReference.fermi_eV.toFixed(6)} eV · VBM = {energyReference.vbm_eV==null?'不可确定':energyReference.vbm_eV.toFixed(6)+' eV'} · CBM = {energyReference.cbm_eV==null?'不可确定':energyReference.cbm_eV.toFixed(6)+' eV'}</p><details className="technical-details"><DisclosureLabel>能量参考来源与核验</DisclosureLabel><p>{energyReference.remote_path} / OUTCAR</p></details></section>}
    <details><DisclosureLabel>绘图与 PyW90 数值辅助（按需）</DisclosureLabel><InteractivePlot project={project} compact/>
    <PyW90AdvicePanel key={[project.id,nodeId,parentId,config?.alias,seed,source?.files[source.win_source_name]?.sha256].join(':')} project={project} nodeId={nodeId} parentId={parentId} alias={config?.alias||''} seed={seed} sourceReady={Boolean(source)} energyReference={energyReference} parameters={parameterDraft} win={win} dosChoices={dosChoices} onAdopt={adoptAdvice}/>
    </details>
    <section className="input-submit-card"><h3>DFT 能带路径与 Wannier 插值输出</h3><p>从同源 DFT 的 KPOINTS 读取已有路径并写入 .win。</p>{!bandChoices.length&&<p role="status" className="handoff-warning">{!parentAttempt?'请先选择上游 VASP-Wannier attempt。':!scfSourceId(parentAttempt)?'当前接口没有可确认的 SCF 来源，或历史绑定有冲突。':'当前接口没有同一 SCF、同服务器的已完成能带。SOC 与 noSOC 来源分别筛选；可切换接口来源核对。'}LORBIT 不参与能带路径来源筛选；它用于轨道投影输出。</p>}<label className="workbench-field-line field"><span className="field-line-name">DFT 能带来源</span><select disabled={busy} value={bandId} onChange={e=>{setBandId(e.target.value);setBandPath(null);setBandEnabled(false);setPrepared(null);}}><option value="">选择同源能带 attempt</option>{bandChoices.map(item=><option key={item.id} value={item.id}>{project.nodes.find(n=>n.id===item.node_id)?.data.label||'能带'} · {attemptLabel(item,project)}</option>)}</select></label><button className="button" disabled={!source||!bandId||busy} onClick={()=>void prepareBandPath()}>读取 DFT 路径并写入 .win</button>{bandPath&&<>{bandPath.warnings?.map(w=><p key={w} role="status">{w}</p>)}<details className="technical-details"><DisclosureLabel>路径来源与核验</DisclosureLabel><p>{bandPath.source_path} / KPOINTS</p><p>已记录 KPOINTS 与派生路径。</p></details><label className="workbench-field-line field"><span className="field-line-name">首段采样点 · bands_num_points</span><input disabled={busy} type="number" min="2" value={bandPoints} onChange={e=>{setBandPoints(e.target.value);setBandDirty(true);setPrepared(null);}}/></label><label className="workbench-field-line field"><span className="field-line-name">可编辑 kpoint_path</span><textarea disabled={busy} rows={8} className="input-text" value={bandLines} onChange={e=>{setBandLines(e.target.value);setBandDirty(true);setPrepared(null);}}/></label><label className="field"><input type="checkbox" checked={bandEnabled} disabled={busy||rawDirty} onChange={e=>void applyBandPath(e.target.checked)}/>本次生成 Wannier 插值能带</label><button className="button" disabled={busy||rawDirty} onClick={()=>void applyBandPath()}>应用编辑后的路径到 .win</button>{bandDirty&&<p className="handoff-warning">路径提案或编辑尚未应用到 .win；{rawDirty?'先解析原文，再应用路径。':'请点击应用。'}</p>}{parametersPending&&<p>获取和写入路径会保留未应用的参数；冻结前仍需应用参数。</p>}{bandPath.pyw90_run&&<details><DisclosureLabel>PyW90 路径命令与输出</DisclosureLabel><pre className="input-text">{bandPath.pyw90_run.arguments.join(' ')}{'\n'}{bandPath.pyw90_run.stdout}{bandPath.pyw90_run.stderr||''}</pre></details>}</>}</section>
    <section className="input-submit-card"><h3>Wannier90 参数设置</h3><details><DisclosureLabel>重启与 TB2J 输出要求</DisclosureLabel><p>restart 可选 default、wannierise、plot、transport，均需要同一模型的 .chk；本页的 VASP 接口来源没有检查点，设置 restart 时不能冻结新局域化。已有模型请使用结果中的“修改路径并重绘”（restart=plot）。guiding_centres 需要显式 projections；trial_step 与 fixed_step 不能同时设置。</p><p>TB2J 需要 _hr.dat + _centres.xyz，或 _tb.dat。准备新任务时可设置 write_hr=true、write_xyz=true；旧 attempt 缺文件时需另行准备，不会自动重跑。</p></details>{!source&&<p role="status">现在可先填写参数草稿；选择上游 attempt、查找接口文件组并载入 .win 后，再应用到本次输入。</p>}<p>{seeds.length>1?`当前编辑 ${seed||'未选通道'}；.1 和 .2 各自保存参数草稿，提交时分别生成 ${seed||'所选通道'}.win。`:''}清空已有字段会删除该 tag，恢复程序默认；未编辑字段保留当前值。四个能窗按 E−E_F 输入，提交时加上当前费米能级；下方 .win 原文为绝对能量。能窗的单位是 eV，收敛阈值的单位是 Å²；不自动猜测数值。</p>{renderParameters(parameterCatalog.filter(p=>p.group==='main'))}{(['convergence','algorithm'] as const).map(group=><details key={group}><DisclosureLabel>{group==='convergence'?'高级：收敛与插值':'高级：算法与日志'}</DisclosureLabel>{renderParameters(parameterCatalog.filter(p=>p.group===group))}</details>)}<details><DisclosureLabel>输出文件</DisclosureLabel>{renderParameters(parameterCatalog.filter(p=>p.group==='output'))}</details></section>
    {source&&<><p>来源：{source.source_path} · .win 来源：{source.win_source_name} · {source.matrix_dimensions&&<>{source.matrix_dimensions.amn[0]} 条能带 · {source.matrix_dimensions.amn[1]} 个 k 点 · {source.matrix_dimensions.amn[2]} 个投影 · </>}spinors = {source.spinors||'未显式设置'}</p><table><thead><tr><th>文件</th><th>大小</th><th>文件核验</th></tr></thead><tbody>{Object.entries(source.files).map(([name,info])=><tr key={name}><td>{name}</td><td>{(info.size_bytes/1048576).toFixed(2)} MiB</td><td>{info.sha256?'完整内容已记录':<>轻量：大小与修改时间<br/>{info.mtime}</>}</td></tr>)}</tbody></table><label className="field">Wannier90 .win 自由原文编辑（自定义 tag 和参数块原样保留；接口结构、k 点、自旋与维度仍核验）<textarea rows={18} className="input-text" value={win} disabled={parametersPending||busy} onChange={e=>{setWin(e.target.value);setRawDirty(true);setPrepared(null);}} onBlur={()=>{if(rawDirty)void parseRaw();}}/></label><label className="field">本次输入调整理由<span className="required-mark">必填</span><textarea required onBlur={flushDraft} value={inputReason} onChange={e=>{setInputReason(e.target.value);setPrepared(null);}}/></label></>}
<details className="run-history"><DisclosureLabel>冻结输入版本 · {frozenRows.length}</DisclosureLabel><HistoryList rows={frozenRows} context={project.id+nodeId} render={row=><div className="history-row" key={row.id}><FrozenInputPreview wannier projectId={project.id} nodeId={nodeId} id={row.id} label={[row.seed,new Date(row.created_at).toLocaleString(),row.input_reason].filter(Boolean).join(' · ')}/><DeleteRecord kind="wannier-inputs" id={row.id} label={row.seed} onChanged={async()=>{setPrepared(null);await loadFrozen();}}/></div>}/></details><div className="input-submit-card"><h3>应用与最终审查</h3>{rawDirty?<p>原文尚未解析，请先解析；解析成功后同步参数表。</p>:!!edits.length&&<ul>{edits.map(edit=><li key={edit.tag}>{edit.action==='remove'?'删除':edit.action==='add'?'新增':'修改'} {edit.tag}：{edit.before||'未设置'} → {edit.value||'程序默认'}</li>)}</ul>}<button className="button" disabled={!source||busy||(!rawDirty&&!parametersPending)} onClick={()=>void applyParameters()}>{rawDirty?'解析 .win 并同步参数表':'应用参数到 .win'}</button></div>{onReview&&<div className="configuration-next"><p>当前 .win、来源与通道会带入运行审阅；资源与脚本在下一步确认。</p><button className="button primary" disabled={batchBaseline||!source||!energyReference||parametersPending||rawDirty||bandDirty||busy} onClick={()=>void freezeConfiguration()}>冻结输入并进入运行审阅</button></div>}</div>}
    {!(view==='config')&&<div  className="simple-submit">
    <details className="run-history"><DisclosureLabel>冻结输入版本 · {frozenRows.length}</DisclosureLabel><HistoryList rows={frozenRows} context={project.id+nodeId} render={row=><div className="history-row" key={row.id}><FrozenInputPreview wannier projectId={project.id} nodeId={nodeId} id={row.id} label={[row.seed,new Date(row.created_at).toLocaleString(),row.input_reason].filter(Boolean).join(' · ')}/><DeleteRecord kind="wannier-inputs" id={row.id} label={row.seed} onChanged={async()=>{setPrepared(null);await loadFrozen();}}/></div>}/></details>
    <section className="input-submit-card"><h3>1 · 输入</h3><label className="workbench-field-line"><span className="field-line-name">冻结 Wannier90 输入</span><select value={frozen} onChange={e=>{setFrozen(e.target.value);setPrepared(null);}}><option value="">请选择</option>{frozenRows.map(row=><option key={row.id} value={row.id}>{row.seed} · {new Date(row.created_at).toLocaleString()} · {row.input_reason}</option>)}</select></label>{frozen&&<FrozenInputPreview wannier projectId={project.id} nodeId={nodeId} id={frozen}/>}<button className="text-button" onClick={onConfigure}>来源与 .win 配置</button>{(()=>{const row=frozenRows.find(r=>r.id===frozen);const key=String(node?.data.activeWannierDraft||'');const draft=(node?.data.wannierDrafts as Record<string,ChannelDraft>|undefined)?.[key];const finalHash=winHash;const changed=row&&draft&&(draft.parent_id!==row.parent_attempt_id||draft.seed!==row.seed||draft.alias!==row.alias||parameterChanges(draft.parameters,draft.applied).length>0||draft.rawDirty||draft.bandDirty||finalHash&&row.win_sha256&&finalHash!==row.win_sha256);return changed?<p className="handoff-warning">当前草稿与所选冻结输入不同：{draft?.parent_id!==row?.parent_attempt_id?'来源变化；':''}{draft?.seed!==row?.seed?'通道变化；':''}参数或 .win 已修改。准备将使用“{row?.input_reason}”的冻结输入；要使用当前草稿，请返回配置重新冻结。</p>:null;})()}</section>
    <ServerPanel project={project} scopeId={nodeId} program="wannier90" onTemplate={setTemplateId} config={config} profiles={profiles} probe={probe} preview={preview} node={computeNode} cores={cores} reason={resourceReason} busy={busy} canProbe={Boolean(frozen)} onConfigChange={next=>{setConfig(next);setTemplateId(next.template_id||'');if(!sameCapacityTarget(config,next)){setProbe(null);setComputeNode('');}setPreview(null);setPrepared(null);setConfirmOpen(false);}} onNodeChange={next=>{setComputeNode(next);invalidate('preview');setConfirmOpen(false);}} onCoresChange={value=>{setCores(value);invalidate('preview');setConfirmOpen(false);}} onReasonChange={value=>{setResourceReason(value);invalidate('preview');setConfirmOpen(false);}} onSaveAndProbe={()=>void run('probe')} onProbe={()=>void run('probe')} onPreview={()=>{}}/>
    <section className="input-submit-card"><h3>4 · 提交</h3><button className="button primary" disabled={!frozen||!computeNode||busy} onClick={()=>void run('prepare')}>准备提交</button></section>
    {confirmOpen&&prepared&&<SubmitConfirmation busy={busy} script={prepared.script} onClose={()=>setConfirmOpen(false)} onConfirm={()=>{setConfirmOpen(false);void run('submit');}}><p>{prepared.remote_path_absolute}</p><p hidden={prepared.config.scheduler==='custom'}>{prepared.config.alias} · {computeNode} · {prepared.profile?.ppn||prepared.profile?.ntasks||cores||'未确认'} 核</p><p>来源已绑定到所选冻结输入</p></SubmitConfirmation>}
    {prepared&&<section className="input-submit-card run-history"><h3>本次 attempt · {prepared.state}</h3><p>服务器：{prepared.config.alias} · 来源：{prepared.parent_attempt_id} · job ID：{prepared.job_id||'尚未取得'}</p><div className="remote-result-path"><code>{prepared.remote_path_absolute}</code><button className="button" onClick={()=>void navigator.clipboard.writeText(prepared.remote_path_absolute||'')}>复制路径</button></div>{prepared.config.scheduler==='custom'?<CommandOutput key={prepared.id} attemptId={prepared.id} alias={prepared.config.alias}/>:<CancelTask key={prepared.id} projectId={project.id} attemptId={prepared.id} state={prepared.state} onChanged={async()=>{setPrepared((await api(`/api/execution?project_id=${encodeURIComponent(project.id)}`)).attempts.find((a:Attempt)=>a.id===prepared.id)||null);}}/>}<p>{prepared.note}</p>{prepared.source_file_plan&&<details><DisclosureLabel>接口矩阵存储策略</DisclosureLabel>{Object.entries(prepared.source_file_plan).map(([name,item])=><p key={name}>{name} → {item.target} · 同服务器硬链接 · {item.size_bytes} B</p>)}</details>}<details><DisclosureLabel>最终脚本与技术证据</DisclosureLabel><pre className="input-text">{prepared.script}</pre></details>{prepared.state!=='PREPARED'&&<button className="button" disabled={busy} onClick={()=>void run('refresh')}>刷新状态</button>}{prepared.evidence&&<details><DisclosureLabel>执行证据</DisclosureLabel><pre className="input-text">{evidenceDetails(prepared.evidence)}</pre></details>}</section>}
    </div>}
    {message&&<p role="status">{message}</p>}{busy&&<RemoteProgress label={busyStep||'正在处理本次请求'}/>}{error&&<p role="alert" className="structure-error">{error} <button className="text-button" onClick={()=>void load()}>重试读取页面数据</button></p>}
  </section>;
}
