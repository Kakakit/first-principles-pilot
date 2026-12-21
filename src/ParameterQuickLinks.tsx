import {Crosshair} from 'lucide-react';

export default function ParameterQuickLinks({tags,onLocate}:{tags:string[];onLocate:(tag:string)=>void}){
 if(!tags.length)return null;
 return <div className="parameter-quick" role="group" aria-label="定位常用参数">
  <span><Crosshair size={14} aria-hidden/>常用</span>
  {tags.map(tag=><button key={tag} type="button" aria-label={'定位 '+tag} onClick={()=>onLocate(tag)}>{tag}</button>)}
 </div>;
}
