import {jobQuery,openJobSearch} from './jobSearch';
import {useId,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {Check,ChevronsUpDown,Search} from 'lucide-react';
import type {ResultAttempt} from './resultWorkspace';
import {attemptName,channelLabel,timeLabel} from './humanLabels';
import {commandMode} from './executionUi';
import {statusLabel} from './statusLabels';
import CanvasStatus from './CanvasStatus';

function describe(row:ResultAttempt){
 const title=row.parameter_summary
  ?[row.batch_reason||'迭代','Case '+(Number(row.case_index??0)+1),row.parameter_summary].join(' · ')
  :attemptName(row);
 const direct=commandMode(row.config)==='direct';
 const meta=[typeof row.seed==='string'&&channelLabel(row.seed),timeLabel(row.created_at),row.config?.alias,
  row.path_schema==='fpilot.external-vasp.v1'?'外部登记':row.job_id?'作业 '+row.job_id:direct?'直接运行':'暂无作业号'].filter(Boolean).join(' · ');
 const status=row.state==='COMPLETED'?(row.path_schema==='fpilot.external-vasp.v1'?'程序结束':direct?'执行结束':'调度结束'):statusLabel(row.state);
 const label=[title,meta,status].join(' · ');
 return {id:row.id,state:row.state,title,meta,status,label,
  search:[label,statusLabel(row.state),row.state,row.input_note,row.id].join(' ').toLowerCase()};
}

export function recordLabel(row:ResultAttempt){return describe(row).label;}

type Props={showCurrentStatus?:boolean;disabled?:boolean;rows:ResultAttempt[];selected:string;onSelect:(id:string)=>void;label?:string;ariaLabel?:string};
export default function RunRecordSelect({rows,selected,onSelect,showCurrentStatus=true,label='运行记录',ariaLabel='运行记录',disabled=false}:Props){
 const uid=useId(),listId=uid+'-list';
 const trigger=useRef<HTMLButtonElement>(null),popup=useRef<HTMLDivElement>(null),input=useRef<HTMLInputElement>(null);
 const [expanded,setExpanded]=useState(false),[query,setQuery]=useState(''),[cursor,setCursor]=useState('');
 const records=useMemo(()=>rows.map(describe),[rows]);
 const current=records.find(r=>r.id===selected);
 const terms=query.trim().toLowerCase().split(/\s+/).filter(Boolean);
 const open=expanded&&!disabled&&records.length>0;
 const matches=terms.length?records.filter(r=>terms.every(t=>r.search.includes(t))):records;
 const index=Math.max(0,matches.findIndex(r=>r.id===cursor));
 const active=matches[index];
 const close=()=>{setExpanded(false);trigger.current?.focus({preventScroll:true});};
 const choose=(id:string)=>{close();onSelect(id);};
 useLayoutEffect(()=>{
  if(!open){setExpanded(false);return;}
  const button=trigger.current!,panel=popup.current!;
  function position(){
   const rect=button.getBoundingClientRect();
   const width=Math.min(innerWidth-24,Math.max(420,rect.width));
   if(rect.bottom<=0||rect.top>=innerHeight){setExpanded(false);return;}
   const above=rect.top,below=innerHeight-rect.bottom;
   const up=below<320&&above>below;
   Object.assign(panel.style,{width:width+'px',left:Math.max(12,Math.min(innerWidth-width-12,rect.left))+'px',
    top:up?'auto':rect.bottom+6+'px',bottom:up?innerHeight-above+6+'px':'auto',
    maxHeight:Math.max(0,Math.min(420,(up?above:below)-18))+'px'});
  }
  const outside=(event:Event)=>{
   if(!panel.contains(event.target as Node)&&!button.contains(event.target as Node))setExpanded(false);
  };
  position();
  panel.showPopover?.();
  input.current?.focus({preventScroll:true});
  window.addEventListener('resize',position);
  document.addEventListener('scroll',position,true);
  document.addEventListener('pointerdown',outside,true);
  document.addEventListener('focusin',outside);
  return ()=>{
   window.removeEventListener('resize',position);
   document.removeEventListener('scroll',position,true);
   document.removeEventListener('pointerdown',outside,true);
   document.removeEventListener('focusin',outside);
  };
 },[open]);
 useLayoutEffect(()=>{
  if(open)document.getElementById(listId+'-'+index)?.scrollIntoView({block:'nearest'});
 },[open,index,listId,active?.id]);
 return <div className="record-picker">
  <span>{label}</span>
  <button className="record-trigger" type="button" ref={trigger} aria-label={ariaLabel} aria-describedby={uid+'-value'}
   disabled={disabled||!records.length} aria-expanded={open} aria-haspopup="dialog" aria-controls={open?uid:undefined}
   title={current?.label} onClick={()=>{setQuery('');setCursor(selected);setExpanded(!open);}}>
   <span id={uid+'-value'}>{current?<><strong>{current.title}</strong><small>{current.meta}</small></>:records.length?'选择运行记录':'暂无运行记录'}</span>
   {current&&showCurrentStatus&&<CanvasStatus state={current.state} label={current.status}/>}<ChevronsUpDown size={16} aria-hidden/>
  </button>
  {open&&<div ref={popup} popover="manual" className="record-popup" role="dialog" aria-label={ariaLabel} id={uid}
   onKeyDown={e=>{
    if(e.nativeEvent.isComposing)return;
    if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();}
    if(e.key==='Tab'){
     const controls=e.currentTarget.querySelectorAll('input,button:enabled');
     if(e.shiftKey&&e.target===controls[0]){e.preventDefault();close();}
     else if(!e.shiftKey&&e.target===controls[controls.length-1])close();
    }
   }}>
   <div className="record-query"><Search aria-hidden size={16}/>
    <input type="search" ref={input} role="combobox" aria-label="搜索运行记录" aria-expanded="true" aria-controls={listId}
     aria-autocomplete="list" aria-activedescendant={active?listId+'-'+index:undefined}
     placeholder="搜索本节点的备注、作业号、服务器或状态" value={query} onChange={e=>{setQuery(e.target.value);setCursor('');}}
     onKeyDown={e=>{
      if(e.nativeEvent.isComposing)return;
      if(e.key==='ArrowUp'||e.key==='ArrowDown'){
       e.preventDefault();const next=index+(e.key==='ArrowUp'?-1:1);
       if(matches[next])setCursor(matches[next].id);
      }
      if(e.key==='Enter'&&active){e.preventDefault();choose(active.id);}
     }}/>
    <small role="status">{matches.length} / {records.length}</small>
   </div>
   {jobQuery(query)&&<button type="button" className="text-button" onClick={()=>{close();openJobSearch(query);}}>在全部项目中搜索作业号「{query.trim()}」</button>}
   <div id={listId} role="listbox" aria-label={label} className="record-options">
    {matches.map((record,i)=><div role="option" id={listId+'-'+i} key={record.id} aria-selected={record.id===selected}
      data-active={i===index} onClick={()=>choose(record.id)}>
     <strong>{record.id===selected&&<Check size={15} aria-hidden/>}{record.title}</strong>
     <CanvasStatus state={record.state} label={record.status}/><small>{record.meta}</small>
    </div>)}
   </div>
   {!matches.length&&<p className="record-missing">本节点已加载的记录中没有匹配项。</p>}
   {selected&&<button className="text-button" type="button" onClick={()=>choose('')}>取消选择</button>}
  </div>}
 </div>;
}
