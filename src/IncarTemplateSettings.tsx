import {useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {useModuleLibrary,updateLibrary,reloadLibrary,type IncarTemplate} from './parameterModules';
import type {ParameterProject} from './parameters';
import type {Project} from './model';
import {calculationKind} from './scanNodes';
import {VASP_KINDS} from './stagePolicy';
import {readIncarFile} from './incarDocument';

export type TemplateProps={project:Project;onTemplates:(items:NonNullable<ParameterProject['templates']>)=>void};
type Draft=IncarTemplate & {index:number;revision:number};

export default function IncarTemplateSettings({project,onTemplates}:TemplateProps){
 const {library,revision,ready,busy,message}=useModuleLibrary();
 const templates=library.templates??[],legacy=project.parameters?.templates??[];
 const [draft,setDraft]=useState<Draft|null>(null),[notice,setNotice]=useState(''),[reading,setReading]=useState(false);
 const nodes=project.nodes.filter(n=>VASP_KINDS.some(k=>k===calculationKind(n,project)));
 const invalidText=draft&&(draft.incar.includes('\0')||new TextEncoder().encode(draft.incar).length>262144);
 const duplicate=draft&&templates.some((t,i)=>i!==draft.index&&t.name===draft.name.trim());
 function edit(index=-1){
  setDraft({index,revision,...(templates[index]??{name:'',incar:''})});
  setNotice('');
 }
 async function load(read:()=>Promise<string>){
  setReading(true);setNotice('');
  try{
   const incar=await read();
   if(!incar?.trim())throw Error('没有可读取的 INCAR 内容。');
   setDraft(old=>old&&{...old,incar});
  }catch(err){setNotice(errorMessage(err));}
  finally{setReading(false);}
 }
 async function save(){
  if(!draft)return;
  const entry={name:draft.name.trim(),incar:draft.incar};
  const next=[...templates];
  next[draft.index<0?next.length:draft.index]=entry;
  if(await updateLibrary(lib=>({...lib,templates:next}),draft.revision)){
   setDraft(null);setNotice('已保存「'+entry.name+'」');
  }
 }
 return <section id="incar-templates" className="input-submit-card incar-templates">
  <h3>个人 INCAR 模板</h3>
  <p>可跨项目使用。在「导入 INCAR」旁选择模板，会将完整原文应用到当前节点，保留原来的表单。请核对磁矩和元素顺序。</p>
  <div role="status">{message||notice}{message&&<button onClick={reloadLibrary}>重新加载</button>}</div>
  {draft?<fieldset disabled={busy||!ready||reading}>
   <legend>{draft.index<0?'新建模板':'编辑模板'}</legend>
   <label>模板名称<input autoFocus maxLength={80} value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
   {duplicate&&<small role="alert">已有同名模板，请换一个名称。</small>}
   <div className="layout-actions">
    <label>导入 INCAR<input type="file" onChange={e=>{
     const file=e.target.files?.[0];e.target.value='';
     if(file)void load(()=>readIncarFile(file));
    }}/></label>
    {nodes.length>0&&<select aria-label="从项目节点读取 INCAR" value="" onChange={e=>{
     const node_id=e.target.value;
     if(node_id)void load(async()=>(await requestJson('/api/inputs/live-preview',{project,node_id})).files?.INCAR);
    }}><option value="">从「{project.name}」读取 INCAR…</option>{nodes.map(n=><option key={n.id} value={n.id}>{n.data.label}</option>)}</select>}
   </div>
   <textarea aria-label="模板 INCAR 原文" placeholder="粘贴或输入完整 INCAR" spellCheck={false} value={draft.incar} onChange={e=>setDraft({...draft,incar:e.target.value})}/>
   {invalidText&&<small role="alert">请输入 256 KiB 以内的普通文本。</small>}
   <div className="layout-actions">
    <button className="button primary" disabled={invalidText||!draft.name.trim()||!draft.incar.trim()||!!duplicate||draft.revision!==revision} onClick={save}>保存模板</button>
    <button className="button" onClick={()=>{setDraft(null);setNotice('');}}>取消</button>
    {draft.revision!==revision&&<span>设置已更新，请保留原文后取消并重新编辑。</span>}
   </div>
  </fieldset>:<>
   <button className="button primary" disabled={!ready||busy||templates.length>=20} onClick={()=>edit()}>新建模板</button>
   {templates.length>=20&&<small>已达到 20 个模板上限。</small>}
   {templates.map((t,i)=><div className="layout-actions template-row" key={t.name}>
    <strong>{t.name}</strong>
    <button className="button" disabled={!ready||busy} onClick={()=>edit(i)}>编辑</button>
    <button className="text-button" disabled={!ready||busy} onClick={async()=>{
     if(confirm('删除个人模板「'+t.name+'」？已应用的节点不受影响。')&&await updateLibrary(lib=>({...lib,templates:templates.filter((_,j)=>i!==j)}),revision))setNotice('已删除「'+t.name+'」');
    }}>删除</button>
   </div>)}
   {legacy.length>0&&<><h4>原项目模板 · {project.name}</h4>{legacy.map((t,i)=><div className="layout-actions template-row" key={i}><strong>{t.name}</strong>
    <button className="text-button" onClick={()=>{if(confirm('删除项目模板「'+t.name+'」？'))onTemplates(legacy.filter((_,j)=>i!==j));}}>删除</button>
   </div>)}</>}
  </>}
 </section>;
}
