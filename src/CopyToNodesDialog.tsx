import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {catalog,type Project,type Step} from './model';
import {memberOf} from './structureBatch';
import {calculationKind} from './scanNodes';
import {errorMessage,requestJson} from './apiClient';
import {useDialogFocus} from './useDialogFocus';
import {readAnalysisTemplates} from './analysisTemplate';
import {sourceCaption} from './extensionSourceSelection';
import {canCopyToNodes,copyName,copyToNodes,sourceIssue,sourceRuns,type CopyContext} from './copyToNodes';

type Props={project:Project;initial:string;selection:string[];close:()=>void;create:(next:Project,added:Step[])=>void};

async function readAnalysis(project:Project,template:Step,signal:AbortSignal){
  const [templates,sources]=await Promise.all([
    readAnalysisTemplates(project.id,[template],signal),
    requestJson('/api/extension-host/sources?project_id='+encodeURIComponent(project.id),undefined,undefined,{signal}).catch(()=>null),
  ]);
  const info=templates.get(template.id)!;
  if(template.data.extensionId&&!info.manifest)throw new Error('模板扩展未安装或未启用，请先检查扩展设置。');
  const warning=[!sources&&'暂时读不到运行列表，可先连线，稍后再选运行。',info.manifest&&info.warning].filter(Boolean).join(' ');
  return {...info,sources:sources?.attempts||[],warning};
}

export default function CopyToNodesDialog({project,initial,selection,close,create}:Props){
  const templates=project.nodes.filter(canCopyToNodes);
  const [id,setId]=useState(initial);
  const template=templates.find(n=>n.id===id);
  useDialogFocus(true,'.copy-nodes-dialog',close);
  return createPortal(<div className="modal-backdrop"><section className="modal copy-nodes-dialog" role="dialog" aria-modal="true" aria-labelledby="copy-nodes-title">
    <div className="section-action-heading"><h2 id="copy-nodes-title">复制并连接到多个节点</h2><button className="text-button" onClick={close}>关闭</button></div>
    <label className="copy-template">要复制的卡片<select value={id} onChange={e=>setId(e.target.value)}>
      <option value="">选择 VASP 或后处理卡片</option>
      {templates.map(n=><option key={n.id} value={n.id}>{n.data.label} · {catalog[n.data.kind].label}</option>)}
    </select></label>
    {template?<CopyPreview key={template.id} {...{project,template,selection,close,create}}/>:<p>选定一张模板卡片后，可为每个上游各创建一份草稿。</p>}
  </section></div>,document.body);
}

function CopyPreview({project,template,selection,close,create}:Omit<Props,'initial'>&{template:Step}){
  const analysis=template.data.kind==='analysis';
  const [ctx,setCtx]=useState<CopyContext&{origin?:string;warning?:string}>({});
  const [loading,setLoading]=useState(analysis),[failure,setFailure]=useState(''),[retry,setRetry]=useState(0);
  const [error,setError]=useState(''),[query,setQuery]=useState(''),[stage,setStage]=useState(''),[batch,setBatch]=useState('');
  const [picks,setPicks]=useState(new Set(selection)),[runs,setRuns]=useState<Record<string,string>>({});
  const [copyOptions,setCopyOptions]=useState(true);
  const committed=useRef(false);
  useEffect(()=>{
    if(!analysis)return;
    const controller=new AbortController();
    setLoading(true);setFailure('');
    void readAnalysis(project,template,controller.signal).then(result=>{
      if(!controller.signal.aborted)setCtx(result);
    }).catch(e=>{if(!controller.signal.aborted)setFailure(errorMessage(e));})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return ()=>controller.abort();
  },[analysis,project.id,template,retry]);
  if(loading)return <p role="status">正在核对本机扩展与计算来源…</p>;
  if(failure)return <p role="alert">{failure} <button className="button" onClick={()=>setRetry(r=>r+1)}>重试</button></p>;
  const rows=project.nodes.filter(n=>n.id!==template.id).map(parent=>{
    const issue=sourceIssue(project,template,parent,ctx.manifest);
    const member=memberOf(parent);
    return {parent,member,issue,kind:calculationKind(parent,project),name:copyName(template,parent)};
  });
  const enabled=rows.filter(r=>!r.issue);
  const batches=Array.from(new Set(rows.flatMap(r=>r.member?[r.member.batch]:[])));
  const visible=rows.filter(r=>(!stage||stage===r.kind)&&(!batch||batch===r.member?.batch)&&
    (r.parent.data.label+' '+(r.member?.name||'')).toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a,b)=>Number(!!a.issue)-Number(!!b.issue));
  const chosen=enabled.filter(r=>picks.has(r.parent.id));
  const skipped=rows.filter(r=>r.issue&&selection.includes(r.parent.id)).length;
  const count=chosen.length,hiddenCount=count-visible.filter(r=>!r.issue&&picks.has(r.parent.id)).length;
  const over=project.nodes.length+count>500||project.edges.length+count>2000;
  const toggle=(items:typeof rows,check:boolean)=>{
    const next=new Set(picks);
    for(const row of items)if(!row.issue){if(check)next.add(row.parent.id);else next.delete(row.parent.id);}
    setPicks(next);setError('');
  };
  const commit=()=>{
    if(committed.current||!count||over)return;
    committed.current=true;
    try{
      const targets=chosen.map(({parent})=>({id:parent.id,attemptId:runs[parent.id]}));
      const result=copyToNodes(project,template.id,targets,{...ctx,preset:copyOptions?ctx.preset:undefined});
      create(result.project,result.added);
      close();
    }catch(e){committed.current=false;setError(errorMessage(e));}
  };
  const fields=Object.keys(ctx.preset?.options||{});
  return <>
    {analysis?<div className="copy-node-help">
      <p>每个副本只连到对应的计算节点。可指定已完成的运行，也可稍后选择。文件、报告、其他来源和历史结果不随副本复制。</p>
      {ctx.warning&&<p role="status">{ctx.warning} <button className="text-button" onClick={()=>{setRuns({});setRetry(r=>r+1);}}>重新读取</button></p>}
      {fields.length>0?<details><summary>{ctx.origin} · {fields.length} 项可复用参数</summary>
        <label><input type="checkbox" checked={copyOptions} onChange={e=>setCopyOptions(e.target.checked)}/>复制以下参数</label>
        {fields.map(k=><p key={k}>{ctx.manifest?.options_schema.properties[k]?.title||k} · {JSON.stringify(ctx.preset!.options[k])}</p>)}
      </details>:<small>{ctx.manifest?'未找到可复用的参数，将使用扩展默认值。':'创建后请先选择扩展。'}</small>}
      {ctx.manifest&&ctx.manifest.sources.min>1&&<p>此扩展至少需要 {ctx.manifest.sources.min} 个来源，请在副本中补选其余来源。</p>}
    </div>:<p className="copy-node-help">复制计算参数与规则网格。请重新核对逐原子磁矩、手写 INCAR 和元素顺序。节点结构修改、专用赝势、显式 k 点、Wannier 投影及历史运行不复制。</p>}
    <div className="copy-node-filters">
      <input type="search" aria-label="查找上游" placeholder="搜索材料或节点" value={query} onChange={e=>setQuery(e.target.value)}/>
      <select aria-label="上游阶段" value={stage} onChange={e=>setStage(e.target.value)}><option value="">全部阶段</option>
        {[...new Set(rows.map(r=>r.kind))].map(k=><option key={k} value={k}>{catalog[k].label}</option>)}</select>
      {batches.length>0&&<select aria-label="结构批次" value={batch} onChange={e=>setBatch(e.target.value)}><option value="">全部批次</option>{batches.map((b,i)=><option key={b} value={b}>批次 {i+1}</option>)}</select>}
      <button className="text-button" onClick={()=>toggle(visible,true)}>全选可用项</button>
      <button className="text-button" onClick={()=>toggle(rows,false)}>清空</button>
    </div>
    {skipped>0&&<small role="status">原选区有 {skipped} 个不兼容节点，已排除。</small>}
    <div className="copy-node-list">
      {!visible.length&&<p>没有匹配的上游节点。</p>}
      {visible.map(row=>{
        const {parent,issue,kind,name}=row;
        const checked=!issue&&picks.has(parent.id);
        const choices=analysis&&checked?sourceRuns(ctx,parent,project):[];
        return <div className="copy-node-row" key={parent.id} data-selected={checked}>
          <label><input type="checkbox" checked={checked} disabled={!!issue} onChange={e=>toggle([row],e.target.checked)}/>
            <span>{parent.data.label}<small>{catalog[kind].label}{row.member?' · 批次 '+(batches.indexOf(row.member.batch)+1):''}</small></span>
          </label>
          <span>{issue?<small>{issue}</small>:<>→ {name}
            {analysis&&checked&&(choices.length?<select aria-label={parent.data.label+' 的计算来源'} value={runs[parent.id]||''} onChange={e=>setRuns({...runs,[parent.id]:e.target.value})}>
              <option value="">仅连线，稍后选择运行</option>{choices.map(r=><option key={r.id} value={r.id}>{sourceCaption(r,true)}</option>)}
            </select>:<small>暂无可用运行，先创建草稿</small>)}</>}</span>
        </div>;
      })}
    </div>
    {over&&<p role="alert">超过项目 500 个节点或 2000 条连线上限，请减少勾选。</p>}
    {error&&<p role="alert">{error}</p>}
    <div className="copy-node-footer"><span role="status">已选 {count} 个上游{hiddenCount>0&&`（含筛选外 ${hiddenCount} 个）`}<small>仅创建草稿，可整批撤销</small></span>
      <button className="button" onClick={close}>取消</button>
      <button className="button primary" disabled={!count||over} onClick={commit}>创建 {count} 个副本并连线</button></div>
  </>;
}
