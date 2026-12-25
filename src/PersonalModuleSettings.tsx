import {useState} from 'react';
import {definitions,knownTags,managedTags,singleLineValue} from './parameters';
import {useModuleLibrary,reloadLibrary,legacyLibrary,importLegacy,defaultLayout,toggleMember,updateLibrary,withoutModule,stageModules,memberKey,moveLayoutItem,copyStageLayout} from './parameterModules';
import type {Library,PersonalField,PersonalModule} from './parameterModules';
import type {StructureDocument} from './structure';
import {useParameterDrag} from './useParameterDrag';
import Input from './ParameterInput';
import LocprojPicker from './LocprojPicker';

const stages=[['relax','结构优化'],['scf','自洽（SCF）'],['dos','态密度（DOS）'],['bands','能带'],['vasp-wannier','VASP → Wannier']];
const stageName=(stage:string)=>stages.find(([id])=>id===stage)?.[1]??stage;
const sameDefaults=(a?:Record<string,string>,b?:Record<string,string>)=>
 Object.keys(a??{}).length===Object.keys(b??{}).length&&Object.entries(a??{}).every(([key,v])=>b?.[key]===v);
type Props={nodeDefaults?:Record<string,string>;initialStage?:string;onDefaults?:(defaults?:Record<string,string>)=>void;structure?:StructureDocument;poscar?:string;onClose?:()=>void};
export default function PersonalModuleSettings({nodeDefaults,initialStage,onDefaults,structure,poscar,onClose}:Props){
 const {library,revision,ready,busy,message}=useModuleLibrary();
 const [stage,setStage]=useState(initialStage&&stages.some(([id])=>id===initialStage)?initialStage:'scf');
 const [draft,setDraft]=useState<{lib:Library;revision:number}|null>(null),[notice,setNotice]=useState('');
 const [legacy,setLegacy]=useState(legacyLibrary),[importing,setImporting]=useState(false);
 const [adding,setAdding]=useState(''),[name,setName]=useState('');
 const [targets,setTargets]=useState<string[]|null>(null);
 const lib=draft?.lib??library,layout=lib.stages[stage]??defaultLayout;
 function edit(next:Library){setDraft({lib:next,revision:draft?.revision??revision});setNotice('');}
 function setDefault(tag:string,value:string|null){
  const defaults={...layout.defaults};
  if(value?.trim())defaults[tag]=value;
  else delete defaults[tag];
  edit({...lib,stages:{...lib.stages,[stage]:{...layout,defaults:Object.keys(defaults).length?defaults:undefined}}});
 }
 function reset(){setDraft(null);setImporting(false);setAdding('');setNotice('');setTargets(null);}
 function copyLayout(){
  if(!targets?.length)return;
  edit(copyStageLayout(lib,stage,targets));
  setNotice('已复制到'+targets.map(stageName).join('、')+'。可切换阶段微调，点「保存布局和默认值」一起生效。');
  setTargets(null);
 }
 async function save(){
  if(!draft)return;
  const saved=await updateLibrary(()=>draft.lib,draft.revision);
  if(saved){
   if(initialStage&&onDefaults&&!sameDefaults(library.stages[initialStage]?.defaults,draft.lib.stages[initialStage]?.defaults))
    onDefaults(draft.lib.stages[initialStage]?.defaults);
   if(importing){localStorage.setItem('fpilot.incar-modules.v1.imported','yes');setLegacy(null);}reset();setNotice('已保存参数布局和阶段默认值');}
 }
 function changeTags(m:PersonalModule,tags:string[],field?:PersonalField){
  const next={...lib,fields:field?{...lib.fields,[field.tag]:field}:lib.fields};
  const id=memberKey(m.id);
  if(m.id.startsWith('system:')||layout.members?.[id]){
   edit({...next,stages:{...lib.stages,[stage]:{...layout,members:{...layout.members,[id]:tags}}}});
  }else edit({...next,modules:lib.modules.map(module=>module.id===m.id?{...m,tags}:module)});
 }
 function toggle(m:PersonalModule){
  const local=m.id.startsWith('system:'),key=local?'hidden':'shown',id=local?m.id.slice(7):m.id;
  edit({...lib,stages:{...lib.stages,[stage]:{...layout,[key]:toggleMember(layout[key],id)}}});
 }
 const modules=stageModules(lib,stage);
 const shown=modules.filter(m=>m.visible).map(m=>({...m,tags:m.tags.filter(tag=>{
  const stages=definitions.find(d=>d.tag===tag)?.applies_to;
  return !stages||stages.includes(stage);
 })}));
 const drag=useParameterDrag(shown,(source,target)=>{
  const next=moveLayoutItem(lib,stage,source,target);
  if(next!==lib)edit(next);
 });
 return <section id={'modules-'+stage} className="parameter-workspace module-layout-editor">
 <header className="layout-actions">
  <h3>参数布局和阶段默认值</h3>
  <label>计算阶段 <select value={stage} disabled={busy} onChange={e=>{
   setStage(e.target.value);setAdding('');setTargets(null);setNotice('');
  }}>{stages.map(([id,n])=><option key={id} value={id}>{n}</option>)}</select></label>
  <button className="button" disabled={!ready||busy} aria-expanded={targets!==null}
   onClick={()=>setTargets(targets?null:[])}>复制到其他阶段</button>
  <button className="button" disabled={!draft||busy||targets!==null} onClick={save}>保存布局和默认值</button>
  <button disabled={!draft||busy} onClick={reset}>撤销未保存修改</button>
  {onDefaults&&!draft&&initialStage===stage&&!sameDefaults(nodeDefaults,layout.defaults)&&
   <button disabled={busy||!ready} onClick={()=>{onDefaults(layout.defaults);setNotice('已更新当前节点的默认值');}}>同步默认值到当前节点</button>}
  {onClose&&<button disabled={busy} onClick={()=>{if(!draft||confirm('放弃未保存的修改？'))onClose();}}>返回计算参数</button>}
  {targets&&<fieldset className="layout-copy" disabled={busy||!ready}>
   <legend>将{stageName(stage)}的当前布局复制到</legend>
   {stages.filter(([id])=>id!==stage).map(([id,title])=><label key={id}>
    <input type="checkbox" checked={targets.includes(id)} onChange={()=>setTargets(toggleMember(targets,id))}/>
    {title}{lib.stages[id]&&<small>已有布局</small>}
   </label>)}
   <p>复制会替换所选阶段的布局草稿，保留目标阶段的默认值和节点参数。保存前可以撤销。</p>
   <button className="button primary" disabled={!targets.length} onClick={copyLayout}>复制布局</button>
   <button onClick={()=>setTargets(null)}>取消</button>
  </fieldset>}
 </header>
 <p role="status">{message||notice||(draft?'有未保存的修改':'拖动左侧手柄调整顺序。复制布局不会复制默认值。')}{message&&<button onClick={reloadLibrary}>重新加载</button>}</p>
 <fieldset disabled={!ready||busy} className="layout-canvas">
 <p>默认值用于本阶段的新节点{onDefaults&&initialStage===stage?'，修改后也会更新当前节点的默认值':''}。共享设置、节点取值和 INCAR 原文优先。清空即取消默认值。</p>
 {Object.keys(layout.defaults??{}).length>0&&<div className="layout-actions stage-defaults">
  {Object.entries(layout.defaults!).map(([tag,value])=><button key={tag} title={value} aria-label={'清除默认值 '+tag} onClick={()=>setDefault(tag,null)}>{tag} = {value} ×</button>)}
 </div>}
 {legacy&&!importing&&<button onClick={()=>{edit(importLegacy(lib,legacy));setImporting(true);}}>导入此浏览器的旧模块与阶段布局</button>}
 <label>新模块名称 <input value={name} onChange={e=>setName(e.target.value)}/></label> <button disabled={!name.trim()} onClick={()=>{const id=crypto.randomUUID();edit({...lib,modules:[...lib.modules,{id,name:name.trim(),tags:[]}],stages:{...lib.stages,[stage]:{...layout,shown:[...layout.shown,id],order:[id,...modules.map(m=>m.id)]}}});setName('');setAdding(id);}}>创建模块</button>
 {shown.map((m,index)=>{
 const original=modules.find(item=>item.id===m.id)!;
 const builtin=m.id.startsWith('system:');
 return <section className="parameter-group" key={m.id} data-config-section={m.name} data-layout-drop={drag.indicator(m.id)} {...drag.dropZone(m)}><div className="layout-actions">
 {drag.handle({id:m.id},m.name+'模块')}
 {builtin?<h3>{m.name}</h3>:<input aria-label="模块名称" value={m.name} onChange={e=>edit({...lib,modules:lib.modules.map(item=>item.id===m.id?{...item,name:e.target.value}:item)})}/>}
 <button onClick={()=>toggle(m)}>从本阶段隐藏</button>
 <button disabled={!index} onClick={()=>drag.nudge({id:m.id},-1)}>上移</button>
 <button disabled={index===shown.length-1} onClick={()=>drag.nudge({id:m.id},1)}>下移</button>
 {!builtin&&<button onClick={()=>edit(withoutModule(lib,m.id))}>删除模块</button>}</div>
 <table className="physical-parameter-table"><thead><tr><th>参数</th><th>本阶段默认值</th><th>单位</th><th>布局操作</th></tr></thead><tbody>
 {m.tags.map(tag=>{const d=definitions.find(def=>def.tag===tag),f=lib.fields[tag],v=layout.defaults?.[tag]??null;
 return <tr key={tag} data-layout-tag={tag} data-layout-drop={drag.indicator(m.id,tag)}><th scope="row">{drag.handle({id:m.id,tag},tag)}<code>{tag}</code> {d?.label||f?.label}{tag==='ISTART'&&<small> · 计算来源随此参数移动</small>}</th><td><fieldset className="layout-preview">{tag==='LOCPROJ'?<LocprojPicker structure={structure} poscar={poscar} value={v} onChange={value=>setDefault(tag,value)}/>:d?<Input definition={d} value={v} onChange={value=>setDefault(tag,value)}/>:f?<PersonalInput field={f} value={v} onChange={value=>setDefault(tag,value)}/>:v}</fieldset></td><td>{d?.unit||'—'}</td><td>{f&&<button onClick={()=>setAdding(m.id+'/'+tag)}>修改控件</button>}<button onClick={()=>changeTags(original,original.tags.filter(t=>t!==tag))}>移出</button></td></tr>;
 })}</tbody></table>
 {adding===m.id||adding.startsWith(m.id+'/')?<TagEditor key={adding} module={original} lib={lib} initialTag={adding.split('/')[1]} onDone={()=>setAdding('')} apply={(tags,field)=>changeTags(original,tags,field)}/>:<button onClick={()=>setAdding(m.id)}>添加参数</button>}</section>;
 })}
 {modules.some(m=>!m.visible)&&<details><summary>已隐藏的模块</summary>{modules.filter(m=>!m.visible).map(m=><button key={m.id} onClick={()=>toggle(m)}>显示 {m.name}</button>)}</details>}
 </fieldset></section>;
}

function TagEditor({module:current,lib,initialTag='',apply,onDone}:{module:PersonalModule;lib:Library;initialTag?:string;apply:(tags:string[],field?:PersonalField)=>void;onDone:()=>void}){
 const seed=lib.fields[initialTag];
 const [query,setQuery]=useState(initialTag),[editTag,setEditTag]=useState(initialTag);
 const [kind,setKind]=useState<PersonalField['kind']>(seed?.kind??'text'),[label,setLabel]=useState(seed?.label??''),[choices,setChoices]=useState<[string,string][]>(seed?.choices??[['','']]);
 const tag=query.trim().toUpperCase(),official=definitions.find(d=>d.tag===tag),existing=lib.fields[tag];
 const managed=managedTags.has(tag)||['NUM_WANN','WANNIER90_WIN'].includes(tag);
 const validTag=/^[A-Z][A-Z0-9_]*$/.test(tag)&&!managed;
 const listValid=choices.length>0&&choices.every(([v,n])=>v.trim()&&singleLineValue(v.trim())&&n.trim())&&new Set(choices.map(([v])=>v.trim())).size===choices.length;
 const changing=existing&&editTag===tag;
 const saveField=():PersonalField=>({tag,label:label.trim()||tag,kind,choices:choices.map(([v,n])=>[v.trim(),n.trim()])});
 const canAdd=validTag&&!current.tags.includes(tag)&&(official||existing||kind!=='list'||listValid);
 const add=()=>{if(canAdd){apply([...current.tags,tag],official||existing?undefined:saveField());onDone();}};
 return <fieldset><legend>编辑模块参数</legend>
 <label>参数名 <input list="personal-incar-tags" value={query} onChange={e=>{setQuery(e.target.value);setEditTag('');}} placeholder="选择或输入 INCAR tag"/></label>
 <datalist id="personal-incar-tags">{[...new Set([...definitions.map(d=>d.tag),...knownTags,...Object.keys(lib.fields)])].filter(t=>!managedTags.has(t)).map(t=><option key={t} value={t}>{definitions.find(d=>d.tag===t)?.label||lib.fields[t]?.label}</option>)}</datalist>
 {managed&&<p>此参数由工作台的专用设置管理。</p>}
 {validTag&&(official||existing&&!changing?<span> {official?.label||existing.label} · 复用已有控件 {existing&&<button onClick={()=>{setEditTag(tag);setKind(existing.kind);setLabel(existing.label);setChoices(existing.choices);}}>修改控件</button>}</span>:<>
 <label>显示名称 <input value={label} onChange={e=>setLabel(e.target.value)} placeholder={tag}/></label>
 <label>输入方式 <select value={kind} onChange={e=>setKind(e.target.value as typeof kind)}><option value="text">文本框</option><option value="boolean">布尔选择</option><option value="list">选项列表</option></select></label>
 {kind==='list'&&<div>{choices.map(([v,n],i)=><div key={i}><input aria-label="选项名称" placeholder="选项名称" value={n} onChange={e=>setChoices(choices.map((p,j)=>i===j?[v,e.target.value]:p))}/><input aria-label="INCAR 写入值" placeholder="INCAR 写入值" value={v} onChange={e=>setChoices(choices.map((p,j)=>i===j?[e.target.value,n]:p))}/><button onClick={()=>setChoices(choices.filter((_,j)=>j!==i))}>移除选项</button></div>)}<button onClick={()=>setChoices([...choices,['','']])}>添加选项</button></div>}</>)}
 {changing?<button disabled={kind==='list'&&!listValid} onClick={()=>{apply(current.tags,saveField());onDone();}}>保存控件</button>:<button disabled={!canAdd} onClick={add}>加入模块</button>}<button onClick={onDone}>关闭</button></fieldset>;
}
export function PersonalInput({field,value,onChange}:{field:PersonalField;value:string|null;onChange:(v:string|null)=>void}){
 if(field.kind==='boolean'){
  const normal=value?.toUpperCase().replaceAll('.','');
  const selected=normal==='TRUE'||normal==='T'?'.TRUE.':normal==='FALSE'||normal==='F'?'.FALSE.':value;
  return <div className="boolean-parameter" role="group" aria-label={field.tag}>{(['.TRUE.','.FALSE.',null] as const).map((v,i)=><button key={String(v)} aria-pressed={selected===v} onClick={()=>onChange(v)}>{['开启','关闭','未设置'][i]}</button>)}{selected&&selected!=='.TRUE.'&&selected!=='.FALSE.'&&<small>{value}</small>}</div>;
 }
 if(field.kind==='list')return <select aria-label={field.tag} value={value??''} onChange={e=>onChange(e.target.value||null)}><option value="">未设置</option>{value&&!field.choices.some(([v])=>v===value)&&<option value={value}>{value}</option>}{field.choices.map(([v,n])=><option key={v} value={v}>{n} · {v}</option>)}</select>;
 return <input aria-label={field.tag} value={value??''} maxLength={200} onChange={e=>{const v=e.target.value;if(!v||singleLineValue(v))onChange(v||null);else {e.target.setCustomValidity('请输入单行 INCAR 值，不含赋值符或注释。');e.target.reportValidity();e.target.setCustomValidity('');}}} placeholder="未设置"/>;
}
