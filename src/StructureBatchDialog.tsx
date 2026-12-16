import {useEffect,useMemo,useRef,useState} from 'react';
import {parseStructureFile} from './parseStructureFile';
import {readAnalysisTemplates,type AnalysisTemplates} from './analysisTemplate';
import {VASP_KINDS} from './stagePolicy';
import {routeTo,templateRoute,type BatchInput} from './structureBatch';
import {type Project,uid} from './model';
import {useDialogFocus} from './useDialogFocus';

type Row={id:string;name:string;structure?:BatchInput['structure'];error?:string;included:boolean};
export default function StructureBatchDialog({project,selection,close,create}:{project:Project;selection:string[];close:()=>void;create:(rows:BatchInput[],ids:string[],templates?:AnalysisTemplates)=>void}){
  const [rows,setRows]=useState<Row[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const request=useRef<AbortController|null>(null),created=useRef(false);
  useDialogFocus(true,'.structure-batch-dialog',close);
  useEffect(()=>()=>request.current?.abort(),[]);
  const [ids,setIds]=useState(selection);
  const {route,templateError}=useMemo(()=>{
    try{return {route:templateRoute(project,ids),templateError:''};}
    catch(e){return {route:undefined,templateError:(e as Error).message};}
  },[project,ids]);
  const [metadata,setMetadata]=useState<{route:typeof route;templates?:AnalysisTemplates;failure?:string}>();
  const [retry,setRetry]=useState(0),[reuse,setReuse]=useState(true);
  const chain=route?.chain||[],analyses=route?.analyses||[];
  const current=metadata?.route===route?metadata:undefined;
  const pending=!!analyses.length&&!current;
  useEffect(()=>{
    if(!route?.analyses.length)return;
    const controller=new AbortController();
    void readAnalysisTemplates(project.id,route.analyses,controller.signal).then(templates=>{
      if(!controller.signal.aborted)setMetadata({route,templates});
    }).catch(e=>{if(!controller.signal.aborted)setMetadata({route,failure:(e as Error).message});});
    return ()=>controller.abort();
  },[project.id,route,retry]);
  const stages=chain.length,connections=route?.edges.length||0;
  const from=(id:string)=>route?.parents.get(id)?.map(n=>n.data.label).join('、');
  const ready=rows.flatMap(r=>r.included&&r.structure?[{name:r.name,structure:r.structure}]:[]);
  const over=project.nodes.length+stages*ready.length>500||project.edges.length+connections*ready.length>2000;
  const load=async(files:File[],replace?:string)=>{
    if(request.current||!files.length)return;
    const controller=new AbortController();request.current=controller;setBusy(true);setError('');
    const seen=new Set(rows.filter(r=>r.id!==replace).map(r=>r.name));
    try{
      for(const file of files){
        if(controller.signal.aborted)break;
        const path=file.webkitRelativePath||file.name;
        let name=path,index=1;
        while(seen.has(name))name=path+' ('+(++index)+')';
        seen.add(name);
        const row:Row={id:replace||uid(),name,included:true};
        try{row.structure=await parseStructureFile(file,/\.cif$/i.test(file.name)?'cif':'poscar',controller.signal);}
        catch(e){row.error=(e as Error).message;row.included=false;}
        if(!controller.signal.aborted)setRows(old=>replace?old.map(r=>r.id===replace?row:r):[...old,row]);
      }
    }finally{if(!controller.signal.aborted)setBusy(false);request.current=null;}
  };
  const commit=()=>{
    if(created.current||busy||pending||!ready.length||over||templateError)return;
    created.current=true;
    try{create(ready,ids,reuse?current?.templates:undefined);close();}catch(e){setError((e as Error).message);created.current=false;}
  };
  return <div className="modal-backdrop"><section className="modal structure-batch-dialog" role="dialog" aria-modal="true" aria-labelledby="batch-draft-title"
    onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();void load(Array.from(e.dataTransfer.files));}}>
    <div className="section-action-heading"><h2 id="batch-draft-title">应用到多个结构</h2><button className="text-button" onClick={close}>关闭</button></div>
    <label>选择一条流程<select defaultValue="" onChange={e=>{
      if(!e.target.value){setIds(selection);return;}
      setIds(routeTo(project,e.target.value));
    }}><option value="">使用画布选区</option>{project.nodes.filter(n=>n.data.kind==='analysis'||VASP_KINDS.some(k=>k===n.data.kind)).map(n=><option value={n.id} key={n.id}>截至 {n.data.label}{n.data.kind==='analysis'?' · 后处理':''}</option>)}</select></label>
    {templateError?<p role="alert">{templateError}</p>:<div className="batch-route">
      <strong>{chain.filter(n=>n.data.kind!=='analysis').map(n=>n.data.label).join(' → ')}</strong>
      {!!analyses.length&&<>
        {analyses.map(card=>{
          const info=current?.templates?.get(card.id),opts=info?.preset?.options||{};
          const count=Object.keys(opts).length,manifest=info?.manifest;
          const incompatible=manifest&&(!manifest.contexts.includes('attempt')||route!.parents.get(card.id)!.some(n=>n.data.kind!=='analysis'&&manifest.stages.length&&!manifest.stages.includes(n.data.kind)));
          return <div className="batch-analysis" key={card.id}>
            <span>{from(card.id)} → <b>{card.data.label}</b></span>
            {info?.warning&&<small>{info.warning}</small>}
            {incompatible&&<small>此扩展与当前计算阶段不匹配，草稿创建后需更换扩展或来源。</small>}
            {manifest&&manifest.sources.min>1&&<small>需要 {manifest.sources.min} 个以上来源，运行前请补选。</small>}
            {count>0?<details><summary>{info?.origin} · {reuse?'复制':'跳过'} {count} 项参数</summary>
              {Object.entries(opts).map(([key,value])=><div key={key}>{manifest?.options_schema.properties[key]?.title||key} · {JSON.stringify(value)}</div>)}
            </details>:manifest&&<small>使用扩展默认值</small>}
          </div>;
        })}
        {pending&&<span role="status">正在读取后处理模板…</span>}
        {current?.failure&&<div role="alert">无法读取扩展信息，将仅保留扩展标识和连线。{current.failure} <button className="text-button" onClick={()=>{setMetadata(undefined);setRetry(v=>v+1);}}>重试</button></div>}
        {analyses.some(n=>Object.keys(current?.templates?.get(n.id)?.preset?.options||{}).length>0)&&<label><input type="checkbox" checked={reuse} onChange={e=>setReuse(e.target.checked)}/>复制可复用的后处理参数</label>}
        <small>后处理只创建草稿。每个结构的运行和文件需重新选择，批量派发仅包含 VASP 计算。</small>
      </>}
    </div>}
    <details className="batch-settings"><summary>复制范围 · 请复核磁矩、元素顺序和手写 INCAR</summary>
      <p>复制节点参数与规则网格。逐位点磁矩表、节点 POSCAR 修改、显式 k 点、节点赝势和 Wannier 投影需要逐项重设。历史运行引用将清除。请核对项目共享设置及手写 INCAR 中的 MAGMOM、LDAU 顺序。</p>
    </details>
    <label>添加结构文件（也可拖入）<input type="file" multiple disabled={busy} onChange={e=>{void load(Array.from(e.target.files||[]));e.target.value='';}}/></label>
    <label>按目录导入 POSCAR、CONTCAR 和 CIF<input type="file" multiple ref={el=>el?.setAttribute('webkitdirectory','')} disabled={busy} onChange={e=>{const files=Array.from(e.target.files||[]).filter(f=>/^(POSCAR|CONTCAR)([._-].*)?$|\.(vasp|poscar|cif)$/i.test(f.name));if(!files.length)setError('目录中未找到结构文件');void load(files);e.target.value='';}}/></label>
    {rows.length>0&&<div className="batch-row-list"><table><thead><tr><th>采用</th><th>文件</th><th>结构预览</th></tr></thead><tbody>{rows.map(row=><tr key={row.id}><td><input type="checkbox" aria-label={'采用 '+row.name} checked={row.included} disabled={!row.structure||busy} onChange={()=>setRows(old=>old.map(r=>r===row?{...r,included:!r.included}:r))}/></td><td>{row.name}</td><td>{row.structure?<details><summary>{row.structure.formula} · {row.structure.atoms.length} 个原子</summary><ol>{chain.map((n,i)=><li key={n.id}>{n.data.label} · {i===0?row.name:'上游 '+from(n.id)}{n.data.parameters?.values.ENCUT?' · ENCUT '+n.data.parameters.values.ENCUT+' eV':''}</li>)}</ol>{row.structure.warnings.join('；')}</details>:<>{row.error}<label>替换<input type="file" disabled={busy} onChange={e=>{if(e.target.files?.[0])void load([e.target.files[0]],row.id);}}/></label></>}</td></tr>)}</tbody></table></div>}
    <p role="status">{busy?'正在解析 · ':''}{ready.length} 个结构 · {Math.max(0,stages-1-analyses.length)*ready.length} 个计算节点 · {analyses.length*ready.length} 个后处理节点 · {connections*ready.length} 条连线 · {rows.filter(r=>r.error).length} 个文件解析失败</p>
    {(error||over)&&<p role="alert">{error||'生成后超过项目容量，请减少勾选的结构。'}</p>}
    <div className="recipe-actions"><button className="button primary" disabled={!ready.length||busy||pending||over||!!templateError} onClick={commit}>创建批量草稿</button><button className="button" onClick={close}>取消</button></div>
  </section></div>;
}
