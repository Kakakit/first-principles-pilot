import {useEffect,useId,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {ArrowRight,History,Search} from 'lucide-react';
import type {Project} from './model';
import type {TaskDestination} from './taskNavigation';
import {jobLocation,jobQuery,useJobSearch} from './jobSearch';
import {attemptName,timeLabel} from './humanLabels';
import {commandMode} from './executionUi';
import CanvasStatus from './CanvasStatus';
import './global-job-search.css';

type Props={projects:Project[];navigate:(target:TaskDestination)=>void};
const shortcut=/Mac|iPhone|iPad/.test(navigator.platform)?'⌘ K':'Ctrl K';

export default function GlobalJobSearch({projects,navigate}:Props){
 const root=useRef<HTMLDivElement>(null),input=useRef<HTMLInputElement>(null),panel=useRef<HTMLDivElement>(null);
 const previous=useRef<HTMLElement|null>(null);
 const [open,setOpen]=useState(false),[text,setText]=useState(''),[index,setIndex]=useState(0);
 const [recent,setRecent]=useState<string[]>([]);
 const list=useId(),query=open?jobQuery(text):'';
 const jobs=useJobSearch(query);
 const entries=useMemo(()=>jobs.items.flatMap(row=>{
  const target=jobLocation(projects,row);
  return target?[{...target,row}]:[];
 }),[jobs.items,projects]);
 const active=entries[index];
 function change(value:string){setText(value);setIndex(0);setOpen(true);}
 function select(i:number){
  const entry=entries[i];
  if(!entry)return;
  setRecent(old=>[query,...old.filter(item=>item!==query)].slice(0,5));
  setOpen(false);setText('');setIndex(0);previous.current=null;input.current?.blur();
  navigate(entry.route);
 }
 useEffect(()=>{
  function focus(value?:string){
   if(document.querySelector('dialog[open],[role="dialog"][aria-modal="true"]'))return;
   if(document.activeElement instanceof HTMLElement&&!root.current?.contains(document.activeElement))previous.current=document.activeElement;
   if(value!==undefined)change(value);
   input.current?.focus();input.current?.select();setOpen(true);
  }
  function shortcutKey(event:KeyboardEvent){
   if(event.isComposing||event.defaultPrevented||!(event.metaKey||event.ctrlKey)||event.shiftKey||event.altKey||event.key.toLowerCase()!=='k')return;
   event.preventDefault();focus();
  }
  const transfer=(e:Event)=>focus((e as CustomEvent<string>).detail);
  window.addEventListener('keydown',shortcutKey);
  window.addEventListener('fpilot:job-search',transfer);
  return ()=>{window.removeEventListener('keydown',shortcutKey);window.removeEventListener('fpilot:job-search',transfer);};
 },[]);
 useLayoutEffect(()=>{
  if(!open)return;
  const menu=panel.current!,box=root.current!;
  function position(){
   const rect=box.getBoundingClientRect(),width=Math.min(560,innerWidth-24);
   Object.assign(menu.style,{width:width+'px',left:Math.max(12,Math.min(innerWidth-width-12,rect.left+(rect.width-width)/2))+'px',
    top:rect.bottom+8+'px',maxHeight:Math.max(0,innerHeight-rect.bottom-24)+'px'});
  }
  const outside=(e:Event)=>{if(!box.contains(e.target as Node)){setOpen(false);previous.current=null;}};
  position();menu.showPopover?.();
  document.addEventListener('pointerdown',outside,true);document.addEventListener('focusin',outside);
  window.addEventListener('resize',position);
  return ()=>{
   document.removeEventListener('pointerdown',outside,true);document.removeEventListener('focusin',outside);
   window.removeEventListener('resize',position);
  };
 },[open]);
 useLayoutEffect(()=>{
  if(active)document.getElementById(list+'-'+index)?.scrollIntoView({block:'nearest'});
 },[index,active?.row.id,list]);
 return <div ref={root} role="search" className="global-job-search" onKeyDown={e=>{
  if(e.nativeEvent.isComposing||e.key!=='Escape')return;
  e.preventDefault();e.stopPropagation();setOpen(false);setText('');setIndex(0);
  input.current?.blur();previous.current?.focus({preventScroll:true});previous.current=null;
 }}>
  <Search size={16} aria-hidden/>
  <input ref={input} role="combobox" aria-label="全局搜索作业号" aria-autocomplete="list" aria-expanded={open}
   aria-controls={open?list:undefined} aria-activedescendant={open&&active?list+'-'+index:undefined}
   aria-keyshortcuts="Control+K Meta+K" type="search" autoComplete="off" spellCheck={false} placeholder="搜索作业号"
   value={text} onChange={e=>change(e.target.value)} onFocus={()=>setOpen(true)} onClick={()=>setOpen(true)}
   onKeyDown={e=>{
    if(e.nativeEvent.isComposing)return;
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
     e.preventDefault();setOpen(true);
     if(e.key==='ArrowDown'&&index===entries.length-1&&jobs.next_cursor&&!jobs.pending){jobs.more();return;}
     setIndex(i=>Math.max(0,Math.min(entries.length-1,i+(e.key==='ArrowDown'?1:-1))));
    }else if(e.key==='Enter'&&open){e.preventDefault();select(index);}
   }}/>
  <kbd aria-hidden>{shortcut}</kbd>
  {open&&<div className="job-results" popover="manual" ref={panel}>
   <div className="job-summary"><strong>全部项目</strong><span role="status">{jobs.pending?'正在搜索…':query&&!jobs.error?jobs.total+' 条匹配':'本机运行记录'}</span></div>
   {!query&&<div className="job-guide">
    <p>{text.trim()?'请输入有效的作业号。':'输入作业号或数字片段，查找所有项目的历史任务。'}</p>
    <small>例如 253、253xx、25301.server</small>
    {!!recent.length&&<div><History size={14} aria-hidden/>最近搜索{recent.map(item=>
     <button type="button" key={item} onClick={()=>{change(item);input.current?.focus();}}>{item}</button>)}</div>}
   </div>}
   <div id={list} role="listbox" aria-label="全部项目的作业" className="job-options">
    {entries.map(({row,path,route},i)=><div role="option" aria-selected={i===index} id={list+'-'+i} key={row.id}
     onClick={()=>select(i)}>
     <strong>#{row.job_id}</strong>
     <CanvasStatus state={row.state} label={row.state==='COMPLETED'?(commandMode(row.config)==='direct'?'执行结束':'调度结束'):undefined}/>
     <span className="job-destination">{route.page==='run'?'查看运行':'查看结果'}<ArrowRight size={13} aria-hidden/></span>
     <span className="job-path">{path}</span>
     <small>{[row.config?.alias,timeLabel(row.created_at),row.parameter_summary||attemptName(row)].filter(Boolean).join(' · ')}</small>
    </div>)}
   </div>
   {jobs.error&&<p role="alert">{jobs.error} <button className="text-button" onClick={jobs.more}>重试</button></p>}
   {query&&!jobs.pending&&!jobs.error&&!entries.length&&<p>{jobs.total?'本页匹配的项目或节点已移出工作区。':'没有匹配的任务，试试更短的作业号。'}</p>}
   {jobs.next_cursor&&<button type="button" className="text-button" disabled={jobs.pending} onClick={()=>{input.current?.focus();jobs.more();}}>加载更多</button>}
   {!!entries.length&&<div className="job-keytips">↑ ↓ 选择　 Enter 打开　 Esc 关闭</div>}
  </div>}
 </div>;
}
