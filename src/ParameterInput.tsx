import {useId,useState} from 'react';
import {ionicCriterion,type Definition} from './parameters';
function Criterion({value,onChange}:{value:string|null;onChange:(value:string|null)=>void}) {
 const [emptyMode,setEmptyMode]=useState('force');
 const mode=value===null?emptyMode:value==='0'?'steps':value.startsWith('-')?'force':'energy';
 const magnitude=value===null?'':value.replace(/^[+-]/,'');
 return <div className="criterion"><select aria-label="离子停止依据" value={mode} onChange={e=>{setEmptyMode(e.target.value);onChange(ionicCriterion(e.target.value,mode==='steps'?'':magnitude));}}><option value="force">力的模（负 EDIFFG）</option><option value="energy">能量变化（正 EDIFFG）</option><option value="steps">仅步数（EDIFFG=0）</option></select>{mode!=='steps'&&<label>阈值 / {mode==='force'?'eV/Å':'eV'}<input aria-label="离子停止阈值" inputMode="decimal" value={magnitude} onChange={e=>onChange(ionicCriterion(mode,e.target.value))}/></label>}{value!==null&&value!=="0"&&Number(value)===0&&<p role="alert">阈值必须大于 0；仅按步数停止请显式选择“仅步数”。</p>}</div>;
}
export default function Input({definition:d,value,onChange}:{definition:Definition;value:string|null;onChange:(value:string|null)=>void}) {
 const listId=useId();
 if(d.allow_positive_integer)return <><input list={listId} aria-label={d.tag} value={value??''} onChange={e=>onChange(e.target.value||null)} placeholder="选择模式或输入正整数阶数"/><datalist id={listId}>{d.choices?.map(([v,label])=><option key={v} value={v}>{label}</option>)}</datalist></>;
 if(d.type==='ediffg')return <Criterion value={value} onChange={onChange}/>;
 if(d.choices?.length===2&&d.choices.some(([v])=>v==='true')&&d.choices.some(([v])=>v==='false')){
  return <div role="group" aria-label={d.tag} tabIndex={-1} className="boolean-parameter">
   {d.choices.map(([v,label])=><button key={v} type="button" title={label} aria-pressed={value===v} onClick={()=>onChange(v)}>{v==='true'?'开启':'关闭'}</button>)}
   <button type="button" aria-pressed={value===null} onClick={()=>onChange(null)}>未设置</button>
   {value!==null&&value!=='true'&&value!=='false'&&<small>{value} · 手动文本</small>}
  </div>;
 }
 if(d.type==='enum')return <select aria-label={d.tag} value={value??''} onChange={e=>onChange(e.target.value||null)}><option value="">未设置</option>{value&&!d.choices!.some(([v])=>v===value)&&<option value={value}>{value} · 手动文本</option>}{d.choices!.map(([v,label])=><option key={v} value={v}>{label}</option>)}</select>;
 return <input aria-label={d.tag} inputMode="decimal" value={value??''} onChange={e=>onChange(e.target.value||null)} placeholder="未设置"/>;
}
