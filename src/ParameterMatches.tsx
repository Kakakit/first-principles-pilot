import type {ParameterMatch} from './parameterSearch';

export default function ParameterMatches({items,action,onSelect,disabled=false}:{items:ParameterMatch[];action:'定位'|'新增';onSelect:(tag:string)=>void;disabled?:boolean}){
 return <ul className="parameter-matches" aria-label={action+'参数搜索结果'}>
  {items.map(item=><li key={item.tag}>
   <button type="button" disabled={disabled} onClick={()=>onSelect(item.tag)} aria-label={action+' '+item.tag}>
    <span className="parameter-match-name"><code>{item.tag}</code>{item.label&&<span>{item.label}</span>}</span>
    {item.context&&<small>{item.context}</small>}
    <span className="parameter-match-action">{action}</span>
   </button>
  </li>)}
 </ul>;
}
