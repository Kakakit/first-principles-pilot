import {inputVersionLabel} from './humanLabels';
import CanvasStatus from './CanvasStatus';
import DisclosureLabel from './DisclosureLabel';
import RecordPlaceholder from './RecordPlaceholder';
import type {ResultAttempt} from './resultWorkspace';
import ExecutionEvidence from './ExecutionEvidence';
import RunRecordSelect from './RunRecordSelect';
import {commandMode,directProcessLabel} from './executionUi';

type Props={
 rows:ResultAttempt[];selected:string;onSelect:(id:string)=>void;nodeLabel:string;
 onRefresh:()=>void;refreshing:boolean;canVerify:boolean;busy:boolean;loading:boolean;failed:boolean;previewOnly:boolean;detail?:ResultAttempt|null;
};

export default function RunRecordOverview({rows,selected,onSelect,nodeLabel,onRefresh,refreshing,canVerify,busy,loading,failed,previewOnly,detail}:Props){
 const records=[...rows].sort((a,b)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));
 const current=detail?.id===selected?detail:records.find(r=>r.id===selected);
 const direct=commandMode(current?.config)==='direct';
 const completed=current?.state==='COMPLETED';
 const attention=current?.state==='UNKNOWN'||current?.state==='FAILED'||current?.evidence?.ediff_reached===false;
 const checked=[current?.tracking_checked_at,current?.state_checked_at]
  .filter((time):time is string=>typeof time==='string'&&Number.isFinite(Date.parse(time)))
  .sort((a,b)=>Date.parse(b)-Date.parse(a))[0];
 const events=[
  {time:current?.created_at,text:'创建运行记录'},
  {time:current?.dispatch_started_at,text:'开始派发'},
  {time:checked,text:'核查运行状态'},
 ].filter((event):event is {time:string;text:string}=>typeof event.time==='string'&&Number.isFinite(Date.parse(event.time)));
 if(!loading&&!failed&&!current&&!records.length)return null;
 return <section data-action-field="run.history" className="run-record-overview" aria-label="当前运行记录">
  <div className="run-record-heading">
   <div className="run-record-title">
    <h2>{nodeLabel}</h2>
    {current&&<CanvasStatus state={current.state} label={completed?(direct?'执行结束':'调度结束'):undefined}/>}
   </div>
   {current&&records.length===1?<span className="summary-muted">{[current.input_note,current.created_at&&new Date(current.created_at).toLocaleString()].filter(Boolean).join(' · ')}</span>:<RunRecordSelect showCurrentStatus={false} disabled={previewOnly||refreshing} rows={records} selected={selected} onSelect={onSelect} label="运行记录" ariaLabel="监控运行记录"/>}
   <button className={canVerify?'button primary':'button'} disabled={loading||busy||refreshing} onClick={onRefresh}>{refreshing?'正在核查…':loading?'读取中…':canVerify?'刷新任务状态':'刷新记录'}</button>
  </div>
  {current?<>
   <dl className="monitor-facts">
    <div><dt>{direct?'直接进程':'作业号'}</dt><dd>{direct?directProcessLabel(current.state,current.direct_runtime):current.job_id||'尚未取得'}</dd></div>
    <div><dt>服务器 / 节点</dt><dd>{[current.config?.alias,current.node].filter(Boolean).join(' / ')||'未记录'}</dd></div>
    <div><dt>最近核查</dt><dd>{checked?new Date(checked).toLocaleString():'尚无记录'}</dd></div>
   </dl>
   <details key={current.id} className="workbench-disclosure" open={attention||undefined}>
    <DisclosureLabel title="执行与收敛详情"/><ExecutionEvidence attempt={current}/>
    {current.bundle_id&&<p>输入版本 · {inputVersionLabel(current.bundle_id,current.input_note)}</p>}
    {events.length>0&&<ol className="monitor-events">{events.map(event=><li key={event.text}><time dateTime={event.time}>{new Date(event.time).toLocaleString()}</time>{event.text}</li>)}</ol>}
   </details>
  </>:failed?null:loading?<RecordPlaceholder layout="compact" label="正在读取运行记录"/>:<p className="summary-muted">{records.length?'请选择要查看的运行记录。':'当前节点暂无运行记录，可在下方准备任务。'}</p>}
 </section>;
}
