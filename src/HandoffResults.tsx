import {evidenceDetails} from './contentEvidence';
import DisclosureLabel from './DisclosureLabel';
import {useEffect,useRef,useState} from 'react';
import {Download,FileCheck2,RefreshCw,Upload} from 'lucide-react';
import ResultDatasets from './ResultDatasets';

type Issue={path:string;message:string;code:string};
type Handoff={
 id:string;read_only:boolean;submission_authorized:boolean;job_id:string;created_at:string;imported_at:string;
 scheduler_status:unknown;scheduler_exit_status:unknown;decision:unknown;program_status:unknown;calculation_status:unknown;
 source:{host:string;attempt:string;profile:string;contract:string;original_sha256:string};input_hashes:Array<{path:string;sha256:string}>;
 output_summary:unknown;audit:unknown;review_receipt:unknown;limits:string;source_complete:boolean;duplicate?:boolean;
};

async function result(response:Response){const data=await response.json();if(!response.ok){const detail=data.detail;const error=new Error(typeof detail==='string'?detail:detail?.message||'交接报告请求失败') as Error&{issues?:Issue[]};error.issues=Array.isArray(detail?.issues)?detail.issues:[];throw error;}return data;}
const show=(value:unknown)=>value===null||value===undefined?'未记录':String(value);

export default function HandoffResults({projectId}:{projectId:string}){
 const [records,setRecords]=useState<Handoff[]>([]),[selected,setSelected]=useState(''),[host,setHost]=useState('jutai-1'),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[issues,setIssues]=useState<Issue[]>([]);const input=useRef<HTMLInputElement>(null);
 const load=async()=>{setBusy(true);try{const data=await result(await fetch('/api/handoffs'));setRecords(data.records);setSelected(value=>value||data.records[0]?.id||'');}catch(error){setMessage((error as Error).message);}finally{setBusy(false);}};
 useEffect(()=>{void load();},[]);
 const importFile=async(file?:File)=>{if(!file)return;setBusy(true);setMessage('');setIssues([]);try{if(file.size>10*1024*1024)throw new Error('交接报告不能超过 10 MiB');const data=await result(await fetch('/api/handoffs/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:await file.text(),source_host:host})}));await load();setSelected(data.id);setMessage(data.duplicate?'该来源记录已存在，未重复创建。':'交接报告已只读导入；未创建可提交任务。');}catch(caught){const error=caught as Error&{issues?:Issue[]};setMessage(error.message);setIssues(error.issues||[]);}finally{setBusy(false);if(input.current)input.current.value='';}};
 const current=records.find(row=>row.id===selected);
 return <div className="handoff-workspace"><ResultDatasets projectId={projectId}/><div className="handoff-heading historical-heading"><div><span className="eyebrow">FPILOT.HANDOFF.V1</span><h2>历史交接结果</h2><p>导入服务器生成的小型交接报告，仅展示来源、调度终态、输出摘要与审核。原计算目录和报告原稿保持不变。</p></div><div className="handoff-import"><label>来源 SSH 别名<input value={host} maxLength={64} onChange={event=>setHost(event.target.value)} placeholder="例如 jutai-1"/></label><button className="button primary" disabled={busy||!host} onClick={()=>input.current?.click()}><Upload size={16}/>导入交接报告</button><button className="button" disabled={busy} onClick={()=>void load()}><RefreshCw size={16}/>刷新</button><input ref={input} hidden type="file" accept=".json,application/json" onChange={event=>void importFile(event.target.files?.[0])}/></div></div>
 {message&&<p role="status" className={issues.length?'structure-error':'recipe-success'}>{message}</p>}{issues.length>0&&<ul className="recipe-issues">{issues.map((row,index)=><li key={`${row.path}-${index}`}><code>{row.path}</code><span>{row.message}</span></li>)}</ul>}
 <div className="handoff-layout"><aside className="handoff-list">{records.map(row=><button key={row.id} className={row.id===selected?'active':''} onClick={()=>setSelected(row.id)}><FileCheck2 size={18}/><span><strong>{row.job_id}</strong><small>{row.source.host} · {show(row.decision)}</small></span></button>)}{!records.length&&<div className="handoff-empty">尚未导入交接报告。</div>}</aside>
 {current?<article className="handoff-card"><div className="handoff-title"><div><span className="neutral-badge">只读历史记录</span><h3>{current.job_id}</h3></div><a className="button" href={`/api/handoffs/${current.id}/original`} download><Download size={16}/>原始报告与技术证据</a></div><div className="handoff-grid"><div><span>来源主机</span><strong>{current.source.host}</strong></div><div><span>调度状态</span><strong>{show(current.scheduler_status)}</strong></div><div><span>退出状态</span><strong>{show(current.scheduler_exit_status)}</strong></div><div><span>审核决定</span><strong>{show(current.decision)}</strong></div><div><span>程序状态</span><strong>{show(current.program_status)}</strong></div><div><span>计算状态</span><strong>{show(current.calculation_status)}</strong></div></div><dl className="handoff-paths"><dt>attempt</dt><dd>{current.source.attempt}</dd><dt>profile</dt><dd>{current.source.profile}</dd><dt>contract</dt><dd>{current.source.contract}</dd><dt>来源校验</dt><dd>{current.input_hashes.length?`已记录 ${current.input_hashes.length} 项输入证据`:'来源证据不完整'}</dd></dl><details><DisclosureLabel>输出摘要</DisclosureLabel><pre className="input-text">{evidenceDetails(current.output_summary)}</pre></details><details><DisclosureLabel>审核记录</DisclosureLabel><pre className="input-text">{evidenceDetails(current.audit)}</pre></details><p className="handoff-limit">{current.limits}</p><p className="handoff-boundary">此记录不可编辑、刷新远端、重试或提交。终态与审核决定不等于科学结论。</p></article>:<div className="future-pane"><FileCheck2 size={42}/><h2>导入已有交接报告</h2><p>不会扫描服务器，也不会根据旧报告创建可执行 attempt。</p></div>}</div></div>;
}
