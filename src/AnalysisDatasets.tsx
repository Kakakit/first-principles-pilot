import RecordPlaceholder from './RecordPlaceholder';
import {evidenceDetails} from './contentEvidence';
import DisclosureLabel from './DisclosureLabel';
import {PinAnalysisContext} from './analysisCards';
import {useContext,useEffect,useRef,useState} from 'react';
import {Database,RefreshCw} from 'lucide-react';
import {requestJson,errorMessage} from './apiClient';
import ExtensionResult from './ExtensionResult';
import {DeleteRecord,RecycleBin} from './RecordCleanup';
import HistoryList from './HistoryList';
import {analysisFileUrl,filterAnalyses} from './analysisDatasetModel';
import type {AnalysisRecord,AnalysisDetail} from './analysisDatasetModel';
import type {Analysis} from './extensionModel';
import './analysis-datasets.css';

function CalculationSource({detail}:{detail:AnalysisDetail}){
 const run=detail.analysis as Record<string,any>;
 const path=run.remote_path_absolute||[run.remote_workspace_root,run.remote_relative_path].filter(Boolean).join('/');
 const query=new URLSearchParams({node:run.node_id||'',attempt:detail.source_id,view:'summary'});
 return <div><p>{({COMPLETED:'运行已完成',FAILED:'运行失败',CANCELLED:'运行已取消'} as Record<string,string>)[run.state]} · {run.server||'服务器未记录'}{run.job_id&&' · 作业 '+run.job_id}</p>
 {path&&<p>原计算目录 <code>{path}</code></p>}<p>{run.file_inventory?.refreshed_at?'文件清单采集于 '+new Date(run.file_inventory.refreshed_at).toLocaleString():'登记时没有已采集的文件清单'} · {run.overview?.metrics?'含已采集的指标':'登记时没有已采集的指标'}</p>
 {!detail.source_deleted&&detail.project_id&&<a className="button" href={'#/projects/'+encodeURIComponent(detail.project_id)+'/results?'+query}>打开这一次计算</a>}</div>;
}

function LegacyResult({detail,base}:{detail:AnalysisDetail;base:string}){
 const [preview,setPreview]=useState(''),[selected,setSelected]=useState(''),[error,setError]=useState(''),[loading,setLoading]=useState(false);
 useEffect(()=>{let live=true;setPreview('');setError('');setLoading(false);if(selected){setLoading(true);void fetch(analysisFileUrl(base,selected)).then(async response=>{if(!response.ok)throw Error('结果文件读取失败');const text=await response.text();let shown=text;try{shown=JSON.stringify(JSON.parse(text),null,2);}catch{}return shown;}).then(text=>{if(live)setPreview(text.length>131072?text.slice(0,131072)+'\n…预览已截断，完整内容可下载。':text);}).catch(cause=>{if(live)setError(errorMessage(cause));}).finally(()=>{if(live)setLoading(false);});}return()=>{live=false;};},[base,selected]);
 return <article><h3>{detail.analysis_name}</h3>{detail.source_kind==='attempt'&&<CalculationSource detail={detail}/>}<p>{detail.summary||'原分析已完成，结果文件保存在下方。'}</p><p>科学验证：{detail.scientific_validation==='NOT_PERFORMED'?'未进行':detail.scientific_validation==='INSUFFICIENT'?'证据不足':detail.scientific_validation}</p>{detail.warnings.map((warning,index)=><p className="handoff-warning" key={index}>{warning}</p>)}<div className="analysis-files">{detail.files.filter(file=>!file.path.startsWith('presentation/')).map(file=><div key={file.path}>{file.available&&file.media_type.startsWith('image/')&&<img className="local-plot" src={analysisFileUrl(base,file.path)} alt={file.path}/>}<span>{file.path}</span>{file.available?<><a className="button" href={analysisFileUrl(base,file.path)} download>下载</a>{(file.media_type.startsWith('text/')||file.media_type==='application/json')&&<button className="button" onClick={()=>setSelected(file.path)}>预览</button>}</>:<span className="handoff-warning">{file.reason||'本机文件不可用'}</span>}</div>)}</div>{loading&&<p role="status">正在读取原结果…</p>}{error&&<p className="structure-error" role="alert">{error}</p>}{preview&&<details open className="analysis-file-preview"><DisclosureLabel>{selected}</DisclosureLabel><pre className="input-text">{preview}</pre></details>}<details><DisclosureLabel>来源与原运行配置</DisclosureLabel><pre className="input-text">{evidenceDetails({analysis:detail.analysis,...(detail.comparison_context?{window_and_input:detail.comparison_context}:{})})}</pre></details></article>;
}

export default function AnalysisDatasets({projectId,focusId='',onFocus,embedded=false}:{projectId:string;focusId?:string;onFocus?:(id:string)=>void;embedded?:boolean}){
 const openCard=useContext(PinAnalysisContext);
 const [records,setRecords]=useState<AnalysisRecord[]>([]),[owner,setOwner]=useState(projectId),[type,setType]=useState(''),[query,setQuery]=useState(''),[selected,setSelected]=useState('');
 const [detail,setDetail]=useState<AnalysisDetail|null>(null),[title,setTitle]=useState(''),[note,setNote]=useState(''),[loading,setLoading]=useState(true),[detailLoading,setDetailLoading]=useState(false),[saving,setSaving]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const request=useRef(0),active=useRef('');active.current=JSON.stringify([selected,owner,type,query]);
 const clickedFocus=useRef('');
 const load=async()=>{const ticket=++request.current;setLoading(true);setError('');try{const result=await requestJson('/api/analysis-datasets');if(ticket===request.current){setRecords(result.records);setError('');}}catch(cause){if(ticket===request.current)setError(errorMessage(cause));}finally{if(ticket===request.current)setLoading(false);}};
 useEffect(()=>{void load();const restored=(event:Event)=>{const detail=(event as CustomEvent).detail;if(detail?.action==='restore'&&detail.kind==='analysis-datasets')void load();};window.addEventListener('fpilot:history-changed',restored);return()=>{request.current++;window.removeEventListener('fpilot:history-changed',restored);};},[]);
 useEffect(()=>{setOwner(projectId);setType('');setQuery('');setSelected('');setDetail(null);setNotice('');},[projectId]);
 useEffect(()=>{
  const fromList=focusId===clickedFocus.current;
  clickedFocus.current='';
  if(!focusId||fromList)return;
  if(focusId.startsWith('history:'))return;
  setOwner('');setType('');setQuery('');
  setSelected(focusId);
 },[focusId]);
 const selectRecord=(id:string)=>{
  setSelected(id);
  const focus=id;
  if(onFocus&&focus!==focusId){
   clickedFocus.current=focus;
   onFocus(focus);
  }
 };

 const shown=filterAnalyses(records,owner,type,query);
 const key=(row:AnalysisRecord)=>row.id!;
 const chosen=shown.find(row=>key(row)===selected);
 const resolved=chosen?selected:'';
 useEffect(()=>{let live=true;setDetail(null);setError('');setNotice('');setSaving(false);setDetailLoading(false);if(chosen){setDetailLoading(true);const url='/api/analysis-datasets/'+chosen.id;void requestJson(url).then(value=>{if(live){setDetail(value);setTitle(value.title);setNote(value.note||'');}}).catch(cause=>{if(live)setError(errorMessage(cause));}).finally(()=>{if(live)setDetailLoading(false);});}return()=>{live=false;};},[resolved,owner,type,query]);
 const save=async()=>{if(!detail?.id)return;const signature=active.current;setSaving(true);setError('');try{const updated=await requestJson('/api/analysis-datasets/'+detail.id,{title,note},'PUT');if(signature===active.current){setDetail(updated);setNotice('名称与备注已保存');await load();}}catch(cause){if(signature===active.current)setError(errorMessage(cause));}finally{if(signature===active.current)setSaving(false);}};
 const projects=[...new Map(records.map(row=>[row.project_id||'__unlinked',row.project_name])).entries()];
 const types=[...new Set(records.map(row=>row.analysis_name))];
 const base=detail?'/api/analysis-datasets/'+detail.id:'';
 return <section className={"analysis-datasets"+(embedded?" embedded":"")}><div className="handoff-heading"><div><h2><Database size={23}/> 已登记的数据集</h2><p>在计算或分析结果页手动登记后，可在这里查看。</p></div><button className="button" disabled={loading} onClick={()=>void load()}><RefreshCw size={16}/>{loading?'正在读取…':'刷新本机记录'}</button></div><div className="filter-bar"><label>项目范围<select aria-label="数据集项目范围" value={owner} onChange={event=>{setOwner(event.target.value);setSelected('');}}><option value="">全部项目</option>{!projects.some(([id])=>id===projectId)&&<option value={projectId}>当前项目</option>}{projects.map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label><label>分析类型<select aria-label="数据集分析类型" value={type} onChange={event=>{setType(event.target.value);setSelected('');}}><option value="">全部类型</option>{types.map(name=><option key={name}>{name}</option>)}</select></label><label>搜索结果<input aria-label="搜索数据集" value={query} placeholder="名称、项目、来源节点、备注" onChange={event=>setQuery(event.target.value)}/></label><span>{!records.length&&(loading||error)?'—':shown.length+' 条'}</span></div>{error&&<p className="structure-error" role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}<div className="analysis-dataset-layout"><aside aria-label="分析结果列表">{loading&&!records.length&&!error&&<RecordPlaceholder layout="list" label="正在读取数据集"/>}<HistoryList rows={shown.map(row=>({...row,id:key(row)}))} context={[owner,type,query].join(':')} render={row=><div className="analysis-dataset-entry" key={row.id}><DeleteRecord kind="analysis-datasets" id={row.id} label={row.title} onChanged={async()=>{await load();setSelected(current=>current===row.id?'':current);}}/><button className={row.id===resolved?'active':''} aria-current={row.id===resolved?'true':undefined} title={row.title} onClick={()=>selectRecord(row.id)}><strong>{row.title}</strong><small>{row.project_name} · {row.analysis_name}</small><small>{new Date(row.created_at).toLocaleString()}{row.source_deleted?' · 原记录已删除':''}</small></button></div>}/>{!shown.length&&!loading&&!error&&<p className="list-empty"><Database size={22} aria-hidden/>当前范围没有手动登记的数据集。</p>}</aside><div className="analysis-dataset-detail">{detailLoading?<RecordPlaceholder label="正在载入结果"/>:detail?<><h3>{detail.title}</h3><p>{detail.project_name} · 来源：{detail.source_names.join('、')||'未记录'}{detail.source_kind!=='attempt'&&' · 分析版本 '+detail.analysis_version}</p>{detail.source_deleted&&<p className="handoff-warning">原记录已删除或回收；这里保留独立登记的结果。</p>}<details className="analysis-dataset-metadata"><DisclosureLabel>编辑名称与备注</DisclosureLabel><label className="workbench-field-line"><span className="field-line-name">数据集名称</span><input value={title} maxLength={500} onChange={event=>setTitle(event.target.value)}/></label><label className="workbench-field-line"><span className="field-line-name">备注</span><textarea value={note} maxLength={10000} rows={4} onChange={event=>setNote(event.target.value)}/></label><button className="button" disabled={saving||!title.trim()} onClick={()=>void save()}>{saving?'正在保存…':'保存名称与备注'}</button></details> {detail.source_kind==='v2'&&detail.warnings.filter(warning=>!(detail.analysis as Analysis).result?.warnings.includes(warning)).map((warning,index)=><p key={index} className="handoff-warning">{warning}</p>)}{detail.note&&<p className="analysis-dataset-note">{detail.note}</p>}{detail.source_kind==='v2'&&openCard&&<button className="button" disabled={Boolean(detail.source_deleted)} onClick={async()=>{try{const query=new URLSearchParams({project_id:detail.project_id||projectId,ids:detail.source_id});const {analyses}=await requestJson('/api/extension-host/analyses?'+query);if(!analyses[0])throw Error('原分析已不可用，仍可查看已保存的独立副本');openCard(analyses[0]);}catch(e){setError(errorMessage(e));}}}>{detail.source_deleted?'原分析已删除':'回到来源分析卡片'}</button>}{detail.source_kind==='v2'?<ExtensionResult key={base} record={detail.analysis as Analysis} archived dataBase={base}/>:<LegacyResult key={base} detail={detail} base={base}/>}</>:!!shown.length&&!error&&<p className="analysis-dataset-placeholder">选择一份结果即可查看，无需打开任务页面。</p>}</div></div><RecycleBin kind="analysis-datasets" title="数据集回收区" onChanged={load}/></section>;
}
