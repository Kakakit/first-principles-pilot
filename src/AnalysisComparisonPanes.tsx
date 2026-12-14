import {useRef,useState,type ReactNode,type UIEvent} from 'react';

function columnWidth(track:HTMLDivElement){
 const [a,b]=track.children;
 return b ? b.getBoundingClientRect().left-a.getBoundingClientRect().left : track.clientWidth;
}

export default function AnalysisComparisonPanes({count,children}:{count:number;children:ReactNode}){
 const track=useRef<HTMLDivElement>(null);
 const [first,setFirst]=useState(0);
 const [linked,setLinked]=useState(true);
 const written=useRef(new WeakMap<HTMLElement,number>());
 const start=Math.min(first,Math.max(0,count-2));
 const move=(step:number)=>{
  const el=track.current;
  if(el)el.scrollTo({left:(start+step)*columnWidth(el),behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
 };
 const sync=(event:UIEvent<HTMLDivElement>)=>{
  const pane=event.target;
  if(!linked||!(pane instanceof HTMLElement)||pane.parentElement!==event.currentTarget)return;
  // Ignore the scroll event emitted by a peer we just moved.
  const expected=written.current.get(pane);
  written.current.delete(pane);
  if(expected!==undefined&&Math.abs(pane.scrollTop-expected)<1)return;
  const range=pane.scrollHeight-pane.clientHeight;
  if(range<=0)return;
  const progress=Math.max(0,Math.min(1,pane.scrollTop/range));
  for(const peer of event.currentTarget.children){
   if(peer===pane||!(peer instanceof HTMLElement))continue;
   const top=progress*(peer.scrollHeight-peer.clientHeight);
   if(Math.abs(peer.scrollTop-top)<0.5)continue;
   peer.scrollTop=top;
   written.current.set(peer,peer.scrollTop);
  }
 };
 return <>
  {count>1&&<div className="analysis-pane-controls">
   <label><input type="checkbox" checked={linked} onChange={e=>setLinked(e.target.checked)}/>同步滚动</label>
   {count>2&&<div className="action-row">
    <button type="button" className="text-button" disabled={!start} onClick={()=>move(-1)}>前一个</button>
    <span aria-live="polite">{start+1}–{start+2} / {count}</span>
    <button type="button" className="text-button" disabled={start>=count-2} onClick={()=>move(1)}>后一个</button>
   </div>}
  </div>}
  <div ref={track} className="analysis-comparison-panes" onScrollCapture={sync}
   onScroll={e=>{const el=e.currentTarget;if(e.target===el)setFirst(Math.round(el.scrollLeft/columnWidth(el))||0);}}>
   {children}
  </div>
 </>;
}
