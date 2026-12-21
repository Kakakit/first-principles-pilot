import AnalysisNoteEditor from './AnalysisNoteEditor';
import AnalysisComparison from './AnalysisComparison';
import AnalysisStep from './AnalysisStep';
import CatalogFiles from './FileCollection';
import {PinAnalysisContext} from './analysisCards';
import {useContext,useEffect,useRef,useState} from 'react';
import ExtensionPresentation from './ExtensionPresentation';
import AnalysisRemoteCleanup,{cleaned} from './AnalysisRemoteCleanup';
import ExtensionRemotePaths from './ExtensionRemotePaths';
import AnalysisDatasetRegister from './AnalysisDatasetRegister';
import {readJson,errorMessage} from './apiClient';
import type {Analysis} from './extensionModel';
import {analysisRunTitle,analysisLabel,runningAnalysis,readableSource,environmentVersion} from './extensionModel';
import * as echarts from 'echarts/core';
import {LineChart} from 'echarts/charts';
import {GridComponent,TooltipComponent,LegendComponent,DataZoomComponent,TitleComponent} from 'echarts/components';
import {CanvasRenderer} from 'echarts/renderers';
echarts.use([LineChart,GridComponent,TooltipComponent,LegendComponent,DataZoomComponent,TitleComponent,CanvasRenderer]);
function Curve({data}:{data:NonNullable<Analysis['result']>['curves'][number]}){
 const host=useRef<HTMLDivElement>(null);
 useEffect(()=>{if(!host.current)return;const chart=echarts.init(host.current);chart.setOption({title:{text:data.title},tooltip:{trigger:'axis'},legend:{bottom:0},grid:{left:72,right:28,top:30,bottom:80},xAxis:{type:'value',name:`${data.x_label} ${data.x_unit}`},yAxis:{type:'value',name:`${data.y_label} ${data.y_unit}`},dataZoom:[{type:'inside'}],series:data.series.map(s=>({name:s.label,type:'line',showSymbol:false,data:s.points}))});const resize=new ResizeObserver(()=>chart.resize());resize.observe(host.current);return()=>{resize.disconnect();chart.dispose();};},[data]);
 return <div ref={host} className="extension-curve" role="img" aria-label={data.title}/>;
}
const cell=(value:unknown)=>value===null||value===undefined?'—':typeof value==='number'?String(Number(value.toPrecision(8))):typeof value==='object'?JSON.stringify(value):String(value);
export function ResultContents({record,dataBase,onChanged}:{record:Analysis;dataBase?:string;onChanged?:()=>Promise<void>}){
 const [showOriginal,setShowOriginal]=useState(false);
 if(!record.result)return <p>本机尚无结果摘要。</p>;
 const hasView=record.presentation?.status==='READY';
 return <><p>{record.result.summary}</p>{record.result.warnings.map((s,i)=><p className="handoff-warning" key={i}>{s}</p>)}<p>科学验证：{record.scientific_validation==='NOT_PERFORMED'?'未进行':record.scientific_validation==='INSUFFICIENT'?'证据不足，需另行验证':record.scientific_validation}</p>{hasView&&<ExtensionPresentation onChanged={onChanged} record={record} dataBase={dataBase} onFailure={()=>setShowOriginal(true)}/>} {hasView&&<button className="text-button" onClick={()=>setShowOriginal(!showOriginal)}>{showOriginal?'收起原始表格':'查看原始表格与曲线'}</button>}{(!hasView||showOriginal)&&record.result.tables.map((table,i)=><div className="extension-table" key={i}><h4>{table.title}</h4><div className="atoms-scroll"><table><thead><tr>{table.columns.map(c=><th key={c.key}>{c.label}{c.unit&&` / ${c.unit}`}</th>)}</tr></thead><tbody>{table.rows.map((row,j)=><tr key={j}>{table.columns.map(c=><td key={c.key}>{cell(row[c.key])}</td>)}</tr>)}</tbody></table></div></div>)}{(!hasView||showOriginal)&&record.result.curves.map((curve,i)=><Curve key={i} data={curve}/>)}</>;
}
export default function ExtensionResult({record,onRefresh,onChanged,dataBase,archived=false,allowCleanup=true,inHistory=false}:{inHistory?:boolean;allowCleanup?:boolean;record:Analysis;onRefresh?:()=>Promise<Analysis>;onChanged?:()=>Promise<void>;dataBase?:string;archived?:boolean}){
 const pin=useContext(PinAnalysisContext);
 const [refreshing,setRefreshing]=useState(false),[updating,setUpdating]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState(''),[comparing,setComparing]=useState(false);
 const preparationFailed=record.preparation_state==='FAILED'&&!record.analysis_started;
 const collectionFailed=record.location!=='local'&&record.state==='FAILED'&&record.exit_code===0;
 const refresh=async()=>{if(refreshing||!onRefresh)return;setRefreshing(true);setError('');setMessage('正在核对原任务回执和进程…');try{const updated=await onRefresh();setMessage(updated.refresh_message||'核对完成 · '+analysisLabel(updated.state));}catch(e){setError(errorMessage(e));setMessage('核对未完成；原任务未重新执行');}finally{setRefreshing(false);}};
 const updateView=async()=>{setUpdating(true);setError('');try{await readJson(await fetch('/api/extension-host/analyses/'+record.id+'/presentation',{method:'POST'}));setMessage('');await onChanged?.();}catch(e){setError(errorMessage(e));}finally{setUpdating(false);}};
 const downloadTable=!archived&&!dataBase&&record.project_id&&(!runningAnalysis(record.state)||record.outputs.length>0);
 const removed=cleaned(record.remote_cleanup_state);
 const images=record.outputs.filter(item=>item.available&&item.media_type.startsWith('image/'));
 const file=(name:string)=>`${dataBase||'/api/extension-host/analyses/'+record.id}/files/${name.split('/').map(encodeURIComponent).join('/')}`;
 if(comparing&&record.project_id)return <AnalysisComparison key={record.id} primary={record} close={()=>setComparing(false)} render={row=><ResultContents record={row}/>}/>;
 return <article className="analysis-record"><div className="extension-heading"><div>{!inHistory&&<h3>{analysisRunTitle(record)}</h3>}{!archived&&!dataBase&&allowCleanup&&<AnalysisNoteEditor key={record.id} record={record} onChanged={onChanged}/>}<p>{analysisRunTitle(record)!==record.manifest.name&&record.manifest.name+' · '}{!inHistory&&new Date(record.created_at).toLocaleString()+' · '}{record.location==='local'?'本机':record.location==='ssh'?'服务器命令行':'调度分析'}{record.job_id&&` · job ID ${record.job_id}`}</p></div>{(!inHistory||collectionFailed)&&<span className={`analysis-state state-${record.state.toLowerCase()}`}>{collectionFailed?'计算完成，结果未收齐':analysisLabel(record.state)}</span>}</div>
 {record.upstream_artifact&&<p>历史报告 · {record.upstream_artifact.path} · {record.upstream_artifact.analysis_id}</p>}
 {record.upstream_artifacts&&<details><summary>本次运行使用的报告</summary>{Object.entries(record.upstream_artifacts).map(([role,r])=><p key={role}><strong>{r.title}</strong> · {r.producer_name} · {r.created_at&&new Date(r.created_at).toLocaleString()} · {r.path} · 已保存输入快照</p>)}</details>}
 {!archived&&!dataBase&&record.project_id&&record.state==='COMPLETED'&&<button type="button" className="button" onClick={()=>setComparing(true)}>对照其他分析结果</button>}
 {pin&&!archived&&!dataBase&&record.project_id&&record.state==='COMPLETED'&&<button className="button" onClick={()=>pin(record)}>打开分析卡片的结果页</button>}
 {!archived&&<AnalysisStep key={"step:"+record.id} watch={!!onRefresh} record={record} onChanged={onChanged}/>}
 {!removed&&['UNKNOWN','FAILED'].includes(record.state)&&<div className="analysis-recovery"><strong>{preparationFailed?'可继续准备原输入':collectionFailed?'可重新回收原结果':record.state==='UNKNOWN'?'先核对原分析任务':'查看错误后另行修正配置'}</strong><p>{preparationFailed?'输入准备中断，尚未执行分析程序。继续准备会沿用原来源和已有文件。':collectionFailed?'服务器计算已完成。回收使用这次计算的原产物。':record.state==='UNKNOWN'?'保留原 analysis ID 与 job ID，核查现有回执，不自动重投。':'本次分析保留失败记录；来源计算不受影响。'}</p></div>}{record.error&&<p className="handoff-warning" role="status">{record.error}</p>}{record.check&&record.check.status!=='APPLICABLE'&&<p>{record.check.reason}</p>}
 {!!images.length&&<section className="analysis-images" aria-label="结果图像">{images.map(item=><figure key={item.path}>
   <img src={file(item.path)} alt={item.label}/><figcaption>{item.label}</figcaption>
 </figure>)}</section>}
 {record.result&&<ResultContents record={record} dataBase={dataBase} onChanged={archived?undefined:onChanged}/>}
 {downloadTable?<><h4>结果文件</h4><CatalogFiles key={JSON.stringify([record.id,record.state,record.run_note,removed])} projectId={record.project_id!} kind="analysis" id={record.id}/></>:null}
 <div className="extension-downloads">
 {!downloadTable&&<>{record.outputs.map(item=>item.available?<a key={item.path} className="button" href={file(item.path)} download>{item.label}</a>:<span key={item.path}>{item.label} · {item.unavailable_reason||'本机无副本'}</span>)}
 <a className="text-button" href={file('analysis.json')} download>下载来源与运行记录</a>
 {record.result&&<a className="text-button" href={file('result.json')} download>结果 JSON</a>}
 {record.location==='local'&&record.state==='FAILED'&&<a className="text-button" href={file('stderr.log')} download>分析错误日志</a>}</>}
 {!removed&&(preparationFailed||record.location!=='local'&&(runningAnalysis(record.state)||['UNKNOWN','FAILED'].includes(record.state)))&&onRefresh&&<button className="button" disabled={refreshing} onClick={()=>void refresh()}>{refreshing?'正在核对…':preparationFailed?'继续准备输入':collectionFailed?'重新回收结果':'核对原任务状态'}</button>}</div>
 {!archived&&(!removed||record.presentation?.location==='local')&&record.presentation_supported&&record.state==='COMPLETED'&&<button className="button" disabled={updating||record.presentation?.status==='GENERATING'} onClick={()=>void updateView()}>{updating||record.presentation?.status==='GENERATING'?'正在生成展示…':'更新结果展示'}</button>}{(record.presentation?.status==='FAILED'||(!record.presentation&&record.presentation_error))&&<p className="handoff-warning" role="status">展示生成失败：{record.presentation?.error||record.presentation_error}；原结果与下载仍可使用。</p>}{message&&<p role="status">{message}</p>}{error&&<p role="alert" className="handoff-warning">{error}</p>}{record.last_checked_at&&<p>最后核对：{new Date(record.last_checked_at).toLocaleString()}</p>}
  {!archived&&!dataBase&&allowCleanup&&<AnalysisRemoteCleanup key={"cleanup:"+record.id} record={record} onChanged={onChanged}/>}
 <details className="extension-lineage"><summary>运行详情与来源 · {record.sources.length} 个来源</summary>
 {!removed&&record.location!=='local'&&<ExtensionRemotePaths record={record}/>}<p className="analysis-states">计算：{record.computation_state==='NOT_STARTED'?'尚未开始':record.computation_state==='COMPLETED'||record.exit_code===0||record.result?'已完成':analysisLabel(record.state)} · 摘要收集：{({COMPLETED:'已完成',FAILED:'失败，可继续收集',RUNNING:'正在收集',PENDING:'待收集'} as Record<string,string>)[record.collection_state||(record.result?'COMPLETED':'PENDING')]} · 展示：{record.presentation?.status==='READY'?'已就绪':record.presentation?.status==='FAILED'?'生成失败，可重建':record.result&&!record.presentation_supported?'原始结果可查看':'尚未就绪'}</p>
 <p>执行 Python：{record.runtime?.python||'未记录'}{record.runtime?.alias&&` · 服务器 ${record.runtime.alias}`}{record.runtime_doctor&&environmentVersion(record.runtime_doctor)&&` · ${environmentVersion(record.runtime_doctor)}`}</p>

 {Object.entries(record.options||{}).map(([key,value])=><p key={key}><strong>{record.manifest.options_schema?.properties?.[key]?.title||key}</strong> · {typeof value==='string'&&value.startsWith('data:')?'已冻结的输入文件':JSON.stringify(value)}</p>)}
 {!archived&&<AnalysisDatasetRegister kind="v2" sourceId={record.id} state={record.state}/>}{record.sources.map(s=><p key={s.id}>{readableSource(s.name)} · {s.attempt_id?'计算结果':'结构来源'}</p>)}</details></article>;
}
