import {useRef,useState} from 'react';
import type {DragEvent,KeyboardEvent} from 'react';
import {GripVertical} from 'lucide-react';
import type {LayoutItem,DropPosition,PersonalModule} from './parameterModules';

function position(event:DragEvent<HTMLElement>,module:PersonalModule,source:LayoutItem):DropPosition{
 const section=event.currentTarget;
 const id=module.id;
 if(!source.tag){
  const rect=section.getBoundingClientRect();
  return {id,after:event.clientY>rect.top+rect.height/2};
 }
 const rows=section.querySelectorAll<HTMLElement>('tr[data-layout-tag]');
 for(const row of rows){
  const rect=row.getBoundingClientRect();
  if(event.clientY<rect.bottom)return {id,tag:row.dataset.layoutTag,after:event.clientY>rect.top+rect.height/2};
 }
 return {id,tag:rows[rows.length-1]?.dataset.layoutTag,after:true};
}

export function useParameterDrag(modules:PersonalModule[],move:(source:LayoutItem,target:DropPosition)=>void){
 const source=useRef<LayoutItem|null>(null);
 const [target,setTarget]=useState<DropPosition|null>(null);

 function finish(){
  source.current=null;
  setTarget(null);
 }
 function dropZone(module:PersonalModule){
  function preview(event:DragEvent<HTMLElement>){
   if(!source.current)return;
   event.preventDefault();
   event.dataTransfer.dropEffect='move';
   const next=position(event,module,source.current);
   if(next.id!==target?.id||next.tag!==target.tag||next.after!==target.after)setTarget(next);
  }
  return {
   onDragEnter:preview,
   onDragOver:preview,
   onDragLeave(event:DragEvent<HTMLElement>){
    if(!event.currentTarget.contains(event.relatedTarget as Node|null))setTarget(null);
   },
   onDrop(event:DragEvent<HTMLElement>){
    if(!source.current)return;
    event.preventDefault();
    move(source.current,position(event,module,source.current));
    finish();
   }
  };
 }
 function nudge(item:LayoutItem,offset:number){
  const i=modules.findIndex(m=>m.id===item.id);
  if(i<0)return;
  if(item.tag){
   const tags=modules[i].tags;
   const neighbor=tags[tags.indexOf(item.tag)+offset];
   if(neighbor){move(item,{id:item.id,tag:neighbor,after:offset>0});return;}
  }
  const adjacent=modules[i+offset];
  if(!adjacent)return;
  if(!item.tag)move(item,{id:adjacent.id,after:offset>0});
  else move(item,{id:adjacent.id,tag:offset>0?adjacent.tags[0]:adjacent.tags.at(-1),after:offset<0});
 }
 function handle(item:LayoutItem,label:string){
  return <button type="button" draggable className="layout-grip" aria-label={'拖动'+label}
   title="拖动排序，或使用上下方向键移动"
   onKeyDown={(event:KeyboardEvent<HTMLButtonElement>)=>{
    if(event.key!=='ArrowUp'&&event.key!=='ArrowDown')return;
    event.preventDefault();
    nudge(item,event.key==='ArrowUp'?-1:1);
   }}
   onDragStart={event=>{
    source.current=item;
    event.dataTransfer.effectAllowed='move';
    event.dataTransfer.setData('application/x-fpilot-parameter',label);
    const preview=event.currentTarget.closest(item.tag?'tr':'.layout-actions');
    if(preview)event.dataTransfer.setDragImage(preview,12,12);
   }}
   onDragEnd={finish}><GripVertical size={17}/></button>;
 }
 function indicator(id:string,tag?:string){
  if(target?.id===id&&target.tag===tag)return target.after?'after':'before';
 }
 return {handle,dropZone,indicator,nudge};
}
