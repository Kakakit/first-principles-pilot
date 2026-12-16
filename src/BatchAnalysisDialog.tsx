import {useEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {ApiError,errorMessage,requestJson} from './apiClient';
import {cardRunIds} from './analysisCards';
import {approved,batchCards,prepareCard,type Catalog,type Choice,type Receipt,type Review} from './batchAnalysis';
import {analysisLabel} from './extensionModel';
import {sourceCaption} from './extensionSourceSelection';
import type {Project} from './model';
import {useDialogFocus} from './useDialogFocus';

type Props={project:Project;batch:string;batches:{id:string;label:string}[];switchBatch:(id:string)=>void;selection:string[];editable:boolean;close:()=>void;
  open:(card:string,page:'config'|'run')=>void;save:()=>Promise<number>;attach:(items:Record<string,Receipt>)=>Promise<void>};
const api=(path:string,body?:unknown,signal?:AbortSignal)=>requestJson('/api/extension-host/'+path,body,undefined,{signal});
const displayValue=(value:unknown)=>typeof value==='string'&&value.startsWith('data:')?'已选附件':JSON.stringify(value);
const labels:Record<string,string>={APPLICABLE:'可运行',BASIC:'基础通过',NOT_APPLICABLE:'不适用',CHECK_ERROR:'检查失败',BLOCKED:'待处理',FAILED:'创建失败',UNKNOWN:'回执待核查'};

export default function BatchAnalysisDialog({project,batch,batches,switchBatch,selection,editable,close,save,open,attach}:Props){
  const cards=useMemo(()=>batchCards(project,batch,selection),[project,batch,selection]);
  const [catalog,setCatalog]=useState<Catalog>(),[error,setError]=useState(''),[reload,setReload]=useState(0);
  const [chosen,setChosen]=useState(new Set<string>()),[choices,setChoices]=useState<Record<string,Choice>>({});
  const [checks,setChecks]=useState<Record<string,Review>>({}),[review,setReview]=useState(false);
  const [filter,setFilter]=useState(''),[search,setSearch]=useState(''),[onlyIssues,setOnlyIssues]=useState(false);
  const [busy,setBusy]=useState(''),[message,setMessage]=useState('');
  const current=useRef<AbortController|null>(null),running=useRef(false),stop=useRef(false);
  const canEdit=useRef(editable);canEdit.current=editable;
  const busyNow=!!busy;
  useDialogFocus(true,'.batch-analysis-dialog',()=>{if(!running.current)close();});
  useEffect(()=>()=>{stop.current=true;current.current?.abort();},[]);
  useEffect(()=>{
    const controller=new AbortController(),signal=controller.signal;
    setError('');setCatalog(undefined);setChecks({});setReview(false);setMessage('');
    void Promise.all([
      api('packages',undefined,signal),api('sources?project_id='+encodeURIComponent(project.id),undefined,signal),
      api('runtimes',undefined,signal),api('batch/receipts',{project_id:project.id,card_ids:cards.map(c=>c.id)},signal),
    ]).then(([p,s,environment,result])=>{
      if(signal.aborted)return;
      const receipts:Record<string,Receipt>=result.receipts;
      setCatalog({packages:p.packages,attempts:s.attempts,environment,receipts});
      setChosen(old=>new Set(cards.filter(c=>(!reload||old.has(c.id))&&!receipts[c.id]&&!cardRunIds(c.data.analysisBinding).length).map(c=>c.id)));
    }).catch(e=>{if(!signal.aborted)setError(errorMessage(e));});
    return ()=>controller.abort();
  },[project.id,batch,selection,reload]);
  const rows=useMemo(()=>catalog?cards.map(card=>prepareCard(project,card,catalog,choices[card.id])):[],[catalog,cards,choices,project]);
  const receiptFor=(id:string)=>catalog?.receipts[id];
  const hasRun=(id:string)=>!!receiptFor(id)||!!cardRunIds(project.nodes.find(n=>n.id===id)?.data.analysisBinding).length;
  const pending=rows.filter(r=>!hasRun(r.card.id));
  const picked=pending.filter(r=>chosen.has(r.card.id));
  const ready=picked.filter(r=>approved(checks[r.card.id]));
  const usable=picked.filter(r=>r.request&&!r.reason&&checks[r.card.id]?.status!=='UNKNOWN');
  const recover=rows.filter(({card})=>{
    const item=receiptFor(card.id);
    return item?.analysis_id&&!cardRunIds(card.data.analysisBinding).length&&item.extension_id===card.data.extensionId&&
      (!card.data.analysisBinding?.attemptId||card.data.analysisBinding.attemptId===item.attempt_id);
  });
  const visible=review?ready:rows.filter(({card,manifest,reason})=>
    (!filter||filter===card.data.extensionId)&&
    (card.data.label+' '+(manifest?.name||'')).toLowerCase().includes(search.trim().toLowerCase())&&
    (!onlyIssues||!hasRun(card.id)&&!!(reason||checks[card.id]&&!approved(checks[card.id]))));
  const toggle=(ids:string[],value:boolean)=>{
    setChosen(old=>{const next=new Set(old);for(const id of ids)if(value)next.add(id);else next.delete(id);return next;});
  };
  const change=(id:string,patch:Choice)=>{
    setChoices(old=>({...old,[id]:{...old[id],...patch}}));
    setChecks(old=>{const next={...old};delete next[id];return next;});
    setMessage('');
  };
  const setLocations=(location:string)=>{
    const next={...choices},remaining={...checks};
    let count=0;
    for(const {card,manifest} of picked){
      if(!manifest?.enabled||!manifest.execution.locations.includes(location)||checks[card.id]?.status==='UNKNOWN')continue;
      next[card.id]={...next[card.id],location};
      delete remaining[card.id];count++;
    }
    setChoices(next);setChecks(remaining);
    setMessage('已为 '+count+' 项设置运行位置，请重新预检。其余卡片保持原设置。');
  };
  const update=(id:string,result:Review)=>setChecks(old=>({...old,[id]:result}));
  const run=async(mode:'check'|'confirm'|'recover')=>{
    if(running.current||!canEdit.current||!catalog)return;
    running.current=true;stop.current=false;
    const controller=new AbortController();current.current=controller;
    const starting=mode==='confirm',items=starting?ready:usable;
    const receipts:Record<string,Receipt>={};
    setError('');setMessage('');setBusy('正在核对已保存的工作区…');
    if(mode==='check')setChecks(old=>Object.fromEntries(Object.entries(old).filter(([,v])=>v.status==='UNKNOWN')));
    try{
      const revision=await save();
      if(mode==='recover'){
        await attach(catalog.receipts);setMessage('已恢复原分析关联，未创建新运行。');return;
      }
      if(starting&&items.some(r=>checks[r.card.id].request.revision!==revision)){
        setChecks({});throw new Error('工作区已变化，请重新预检。');
      }
      let checked=0,started=0;
      for(const row of items){
        if(stop.current||!canEdit.current)break;
        const id=row.card.id,request={...row.request!,revision};
        setBusy((starting?'正在创建':'正在预检')+' '+(++checked)+' / '+items.length+' · '+row.card.data.label);
        if(!starting){
          try{
            const response=await api('batch/preflight',request,controller.signal);
            if(!stop.current)update(id,{...response,request});
          }catch(e){
            if(!stop.current)update(id,{request,status:'CHECK_ERROR',reason:errorMessage(e)});
          }
          continue;
        }
        const check=checks[id];
        if(!approved(check))continue;
        try{
          const reply=await api('batch/confirm',{request:check.request,review_id:check.review_id,preview_id:check.preview_id});
          if(typeof reply.analysis_id!=='string'||!reply.analysis_id)throw new Error('没有收到有效的分析编号');
          const result={analysis_id:reply.analysis_id,state:reply.state,extension_id:request.extension_id,attempt_id:request.sources[0].attempt_id};
          receipts[id]=result;started++;
          setCatalog(old=>old&&({...old,receipts:{...old.receipts,[id]:result}}));
        }catch(e){
          const uncertain=!(e instanceof ApiError&&e.status===422);
          update(id,{request,status:uncertain?'UNKNOWN':'FAILED',reason:errorMessage(e)});
          if(uncertain){
            stop.current=true;setError('创建回执待核查，已停止后续创建。请刷新回执并核对原记录，勿重复启动。');
          }
        }
      }
      if(started)await attach(receipts);
      setMessage((stop.current?'已停止后续操作。':'')+(starting?'已创建 '+started+' 项分析，实际状态见各卡片。':'已检查 '+(stop.current?Math.max(0,checked-1):checked)+' 项，未创建分析。'));
    }catch(e){setError(errorMessage(e));}
    finally{
      if(starting){setReview(false);setChecks(old=>Object.fromEntries(Object.entries(old).filter(([,v])=>!approved(v))));}
      current.current=null;running.current=false;setBusy('');
    }
  };
  const selectedInside=visible.filter(r=>chosen.has(r.card.id)&&!hasRun(r.card.id)).length;
  const basic=ready.filter(r=>checks[r.card.id].status==='BASIC').length;
  return createPortal(<div className="modal-backdrop"><section className="modal batch-analysis-dialog" role="dialog" aria-modal="true" aria-labelledby="batch-analysis-title">
    <div className="section-action-heading"><h2 id="batch-analysis-title">{review?'确认批量运行':'批量后处理'}</h2>
      {batch&&<select aria-label="后处理结构批次" value={batch} disabled={busyNow||review} onChange={e=>switchBatch(e.target.value)}>
        {batches.map(b=><option key={b.id} value={b.id}>{b.label}</option>)}</select>}
      <button disabled={busyNow} className="text-button" onClick={close}>关闭</button></div>
    {!catalog&&!error&&<p role="status">正在读取本机来源和创建回执…</p>}
    {error&&<div role="alert">{error} {!catalog&&<button className="button" onClick={()=>setReload(v=>v+1)}>重试</button>}</div>}
    {catalog&&<>
      <div className="analysis-batch-summary">
        <strong>{review?'即将创建 '+ready.length+' 项分析':'已选 '+picked.length+' / '+cards.length+' 张分析卡'}</strong>
        {review?<span>逐项创建 · 跳过未通过预检的卡片 · 不会提交新的 VASP 计算</span>:<span>预检通过 {ready.length} · 待处理 {picked.filter(r=>r.reason||checks[r.card.id]&&!approved(checks[r.card.id])).length} · 已有记录 {rows.length-pending.length}</span>}
        {basic>0&&<small>其中 {basic} 项仅通过基础检查，仍需在运行时核对完整文件内容。</small>}
      </div>
      {!review&&<div className="analysis-batch-tools">
        <input type="search" placeholder="搜索材料或卡片" aria-label="搜索材料或卡片" value={search} disabled={busyNow} onChange={e=>setSearch(e.target.value)}/>
        <select aria-label="筛选后处理扩展" value={filter} disabled={busyNow} onChange={e=>setFilter(e.target.value)}><option value="">全部扩展</option>
          {catalog.packages.filter(m=>cards.some(n=>n.data.extensionId===m.id)).map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select>
        <select aria-label="批量设置运行位置" value="" disabled={busyNow||!picked.length} onChange={e=>setLocations(e.target.value)}>
          <option value="" disabled>设置所选位置</option><option value="local">所选项用本机</option><option value="ssh">所选项用各自来源服务器</option>
        </select>
        <label><input type="checkbox" disabled={busyNow} checked={onlyIssues} onChange={e=>setOnlyIssues(e.target.checked)}/>仅待处理</label>
        <button className="text-button" disabled={busyNow} onClick={()=>setChosen(new Set(visible.filter(r=>!hasRun(r.card.id)).map(r=>r.card.id)))}>仅选可见项</button>
        <button className="text-button" disabled={busyNow} onClick={()=>setChosen(new Set())}>清空</button>
        <button className="text-button" disabled={busyNow} onClick={()=>setReload(v=>v+1)}>刷新回执与来源</button>
      </div>}
      {!!recover.length&&<div role="status">有 {recover.length} 份已有回执尚未关联。<button className="button" disabled={busyNow||!editable} onClick={()=>void run('recover')}>恢复原分析关联</button></div>}
      <div className="analysis-batch-list">
      {!visible.length&&<p>没有符合条件的卡片。</p>}
      {visible.map(({card,manifest,primary,optionsForSource,reason,request})=>{
        const id=card.id,check=checks[id],receipt=receiptFor(id),ran=hasRun(id),locked=ran||busyNow||review||check?.status==='UNKNOWN';
        const status=receipt?analysisLabel(receipt.state):ran?'已有运行':check?labels[check.status]||'需核查':reason?'待处理':'待预检';
        const existing=cardRunIds(card.data.analysisBinding).length>0;
        const badge=ran?'existing':approved(check)?'ready':check||reason?'blocked':'pending';
        return <div className="analysis-batch-row" key={id}>
          <div><label>{!review&&<input type="checkbox" disabled={locked} checked={!ran&&chosen.has(id)} onChange={e=>toggle([id],e.target.checked)}/>}<strong>{card.data.label}</strong></label>
            <small>{manifest?.name||card.data.extensionId||'未选扩展'}</small>
            {!review&&(!receipt||existing)&&<button className="text-button" disabled={busyNow} onClick={()=>{close();open(id,ran?'run':'config');}}>{ran?'查看运行':'配置卡片'}</button>}
          </div>
          <div>
            {!ran&&!review&&!card.data.analysisBinding?.attemptId&&optionsForSource.length>1?<select aria-label={card.data.label+' 的运行'} disabled={locked} value={primary?.id||''} onChange={e=>change(id,{attempt:e.target.value,location:undefined})}>
             <option value="">选择已完成的运行</option>{optionsForSource.map(r=><option key={r.id} value={r.id}>{sourceCaption(r,true)}</option>)}</select>
             :<span>{primary?sourceCaption(primary,true):receipt?.attempt_id||'尚未指定计算来源'}</span>}
            {request&&!ran&&<div className="analysis-batch-location">
              {review?<b>{request.location==='ssh'?'服务器 · '+request.alias:'本机'}</b>:<select disabled={locked} aria-label={card.data.label+' 的运行位置'} value={request.location} onChange={e=>change(id,{location:e.target.value})}>
                {manifest?.execution.locations.includes('local')&&<option value="local">本机</option>}
                {manifest?.execution.locations.includes('ssh')&&<option value="ssh">服务器 · {primary?.alias}</option>}
              </select>}
              <details><summary>参数与来源</summary>
                <small>{request.runtime_python}</small>
                {request.sources.map((s,i)=><small key={i}>来源 {i+1} · {s.attempt_id}</small>)}
                {check?.files?.map((name,i)=><small key={i}>{name}</small>)}
                {Object.entries(request.options).map(([k,v])=><small key={k}>{manifest?.options_schema.properties?.[k]?.title||k} · {displayValue(v)}</small>)}
                {check?.script&&<details><summary>运行脚本</summary><pre>{check.script}</pre></details>}
              </details>
            </div>}
          </div>
          <div><b data-state={badge}>{status}</b><small>{ran?receipt?.analysis_id||(!existing?'请核查原创建回执':'请在卡片查看原记录'):check?.reason||reason}</small></div>
        </div>;
      })}
      </div>
      <div className="analysis-batch-footer">
        <span role="status">{busy||message||(!review?'预检可能读取服务器文件和环境，不会启动分析。':'请核对每张卡的来源、参数与运行位置。')}
          {!review&&picked.length>selectedInside&&<small>含筛选外 {picked.length-selectedInside} 张卡片</small>}</span>
        {busyNow?<button className="button" onClick={()=>{stop.current=true;current.current?.abort();}}>停止后续操作</button>:review?<><button className="button" onClick={()=>setReview(false)}>返回修改</button>
          <button className="button primary" disabled={!ready.length||!editable} onClick={()=>void run('confirm')}>确认运行 {ready.length} 项</button></>:<>
          <button className="button" disabled={!usable.length||!editable} onClick={()=>void run('check')}>预检 {usable.length} 项</button>
          <button className="button primary" disabled={!ready.length||!editable} onClick={()=>setReview(true)}>审阅 {ready.length} 项</button></>}
      </div>
    </>}
  </section></div>,document.body);
}
