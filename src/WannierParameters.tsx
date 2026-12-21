import {Fragment,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import ParameterQuickLinks from './ParameterQuickLinks';
import ParameterMatches from './ParameterMatches';
import {indexWin,searchParameters} from './parameterSearch';
import {normalizedParameterValue,windowTags} from './wannierDraft';

export type WinParameter={tag:string;label:string;type:string;unit:string;choices?:string[];group:string;help:string};
const groups:Record<string,string>={main:'能窗与局域化',convergence:'收敛与插值',algorithm:'算法与日志',output:'输出文件'};
type Props={
 catalog:WinParameter[];draft:Record<string,string>;applied:Record<string,string>;
 onChange:(tag:string,value:string)=>void;fermi?:number;
 host?:HTMLDivElement|null;showFiles?:()=>void;filename?:string;
 win:string;onEdit:(text:string)=>void;onParse:()=>void;
 busy:boolean;rawDirty:boolean;pending:boolean;
};

export default function WannierParameters({catalog,draft,applied,onChange,fermi,host,showFiles,filename,win,onEdit,onParse,busy,rawDirty,pending}:Props){
 const [query,setQuery]=useState(''),[detail,setDetail]=useState('');
 const [mode,setMode]=useState<'find'|'add'>('find'),[term,setTerm]=useState(''),[open,setOpen]=useState(false);
 const form=useRef<HTMLDivElement>(null),editor=useRef<HTMLTextAreaElement>(null),search=useRef<HTMLInputElement>(null);
 const fields=catalog.map(p=>({...p,context:groups[p.group]}));
 const frequent=[...windowTags,'dis_num_iter','num_iter'].filter(tag=>catalog.some(p=>p.tag===tag&&groups[p.group]));
 const matches=query.trim()?searchParameters(fields,query):[];
 const disabled=busy||rawDirty;
 const locate=(tag:string)=>{
  const row=form.current?.querySelector<HTMLElement>('[data-win-field="'+CSS.escape(tag)+'"]');
  row?.scrollIntoView({block:'center'});
  row?.querySelector<HTMLElement>('td :is(input,select,button[aria-pressed=true]):enabled')?.focus({preventScroll:true});
 };
 const openFile=(next:'add'|'find',value=term)=>{
  showFiles?.();setTerm(value);setMode(next);setOpen(true);
  requestAnimationFrame(()=>{search.current?.focus();search.current?.select();});
 };
 const entries=useMemo(()=>indexWin(win),[win]);
 const results=mode==='find'
  ?searchParameters([...entries].map(([tag,hit])=>({tag,label:catalog.find(p=>p.tag===tag)?.label||'',context:'第 '+hit.line+' 行'})),term)
  :searchParameters(fields.filter(p=>!entries.has(p.tag)),term);
 const choose=(tag:string)=>{
  if(mode==='add'){
   if(disabled||entries.has(tag))return;
   // The form handles relative energy windows and typed values before writing.
   locate(tag);
  }else{
   const area=editor.current,hit=entries.get(tag);
   if(!area||!hit)return;
   area.focus();area.setSelectionRange(hit.offset,hit.offset+tag.length);
   area.scrollTop=Math.max(0,(hit.line-3)*parseFloat(getComputedStyle(area).lineHeight));
  }
  setTerm(tag);setOpen(false);
 };
 const filePane=<section className="vasp-file-preview win-file-preview" aria-label="Wannier90 输入文件">
  <strong>{filename||'Wannier90 · .win'}</strong>
  {!filename?<small>选择上游计算和通道，载入 .win 后可查看与编辑原文。</small>:<>
   <div className="incar-search-tabs" role="group" aria-label=".win 参数操作">
    <button type="button" aria-pressed={mode==='find'} onClick={()=>openFile('find')}>定位已有</button>
    <button type="button" aria-pressed={mode==='add'} onClick={()=>openFile('add')}>新增参数</button>
   </div>
   <div className="file-tools"><input type="search" ref={search} value={term} aria-label="搜索 .win 参数" placeholder={mode==='find'?'查找当前 .win 中的参数':'搜索参数名或中文名称'}
    onChange={e=>{setTerm(e.target.value);setOpen(true);}} onFocus={()=>setOpen(true)}
    onKeyDown={e=>{
     if(e.nativeEvent.isComposing)return;
     if(e.key==='Escape'){e.preventDefault();setOpen(false);}
     if(e.key==='Enter'){e.preventDefault();if(open&&mode==='find'&&results.length)choose(results[0].tag);else setOpen(true);}
    }}/></div>
   {open&&<div className="incar-search-results">
    {results.length?<ParameterMatches key={mode+term} items={results} action={mode==='find'?'定位':'新增'} disabled={mode==='add'&&disabled} onSelect={choose}/>
     :<div className="parameter-search-empty">{mode==='find'?<>当前文件没有匹配项。<button type="button" className="text-button" onClick={()=>openFile('add')}>去新增参数</button></>
     :entries.has(term.trim().toLowerCase())?<>文件已包含该参数。<button type="button" className="text-button" onClick={()=>openFile('find')}>去定位</button></>:'没有可新增的表单参数，可直接编辑原文。'}</div>}
    {mode==='add'&&<small>选中后在表单中填写，点击「应用参数到 .win」后写入。</small>}
   </div>}
   <textarea aria-label=".win 文件内容" ref={editor} wrap="off" spellCheck={false} readOnly={busy||pending} value={win}
    onFocus={()=>setOpen(false)} onChange={e=>onEdit(e.target.value)} onBlur={()=>{if(rawDirty&&!busy)onParse();}}/>
   <small>{pending?'表单有未应用的修改，原文暂时只读。':rawDirty?'原文尚未解析，参数表暂时只读。':'原文使用绝对能量，支持自定义参数和参数块。'}</small>
  </>}
 </section>;
 return <div ref={form} className="parameter-workspace parameter-embedded win-parameters">
  <div className="parameter-tools">
   <label className="parameter-search"><input type="search" aria-label="搜索 Wannier90 表单参数" placeholder="定位表单参数 · dis_win、收敛…" value={query}
    onChange={e=>setQuery(e.target.value)} onKeyDown={e=>{if(!e.nativeEvent.isComposing&&e.key==='Enter'&&matches.length){e.preventDefault();locate(matches[0].tag);}}}/></label>
   <button type="button" className="text-button" onClick={()=>openFile('find',query)}>.win 原文</button>
   {!query.trim()&&!disabled&&<ParameterQuickLinks tags={frequent} onLocate={locate}/>}
  </div>
  {query.trim()&&<div className="parameter-search-guide"><span>{matches.length?'表单中找到 '+matches.length+' 项。':'表单中没有匹配项，可在 .win 原文中查找。'}</span>
   {filename&&<button type="button" className="text-button" onClick={()=>openFile('add',query)}>去新增参数</button>}
  </div>}
  {matches.length>0&&<ParameterMatches key={query} items={matches} action="定位" onSelect={locate}/>}
  {Object.entries(groups).map(([id,title])=>{
   const items=catalog.filter(p=>p.group===id);
   if(!items.length)return null;
   return <section className="parameter-group" key={id} data-config-section={title}>
    <h3>{title}</h3>
    <table className="physical-parameter-table"><thead><tr><th>参数</th><th>参数值</th><th>单位</th><th>状态</th></tr></thead>
     <tbody>{items.map(item=>{
      const {tag,label}=item,value=draft[tag]||'',window=windowTags.has(tag);
      const changed=normalizedParameterValue(value)!==normalizedParameterValue(applied[tag]||'');
      const expanded=tag===detail;
      return <Fragment key={tag}><tr data-win-field={tag} data-common={frequent.includes(tag)||undefined}>
       <th scope="row"><button type="button" className="parameter-detail-trigger" aria-expanded={expanded} onClick={()=>setDetail(expanded?'':tag)}>
        <code>{tag}</code><span>{label}{window?'（相对 E_F）':''}</span><span className="parameter-chevron" aria-hidden="true"/>
       </button></th>
       <td>{item.type==='boolean'?<div className="boolean-parameter" role="group" aria-label={tag}>
        {[['.true.', '开启'],['.false.', '关闭'],['', '程序默认']].map(([next,name])=>
         <button type="button" key={name} disabled={disabled} aria-pressed={normalizedParameterValue(value)===normalizedParameterValue(next)} onClick={()=>onChange(tag,next)}>{name}</button>)}
       </div>:item.choices?<select aria-label={tag} disabled={disabled} value={value} onChange={e=>onChange(tag,e.target.value)}>
        <option value="">程序默认</option>{item.choices.map(choice=><option key={choice} value={choice}>{choice}</option>)}
       </select>:<input aria-label={tag} disabled={disabled} value={value} onChange={e=>onChange(tag,e.target.value)} placeholder="程序默认"/>}
        {window&&value.trim()&&fermi!=null&&Number.isFinite(Number(value))&&<small>写入 {(Number(value)+fermi).toFixed(6)} eV</small>}
       </td>
       <td>{item.unit||'—'}</td><td>{rawDirty?'待解析':changed?<span className="override-label">{value.trim()?'待应用':'待删除'}</span>
        :!filename?'未载入':window&&fermi==null?'缺少能量参考':entries.has(tag)?'.win':'程序默认'}</td>
      </tr>{expanded&&<tr className="parameter-detail"><td colSpan={4}>{item.help||label} · 清空后应用将移除此参数。</td></tr>}</Fragment>;
     })}</tbody>
    </table>
   </section>;
  })}
  {host?createPortal(filePane,host):host===undefined&&filePane}
 </div>;
}
