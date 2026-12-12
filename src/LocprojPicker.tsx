import {orbitals,radialMethods,readProjections,writeProjections} from './locproj';
import type {Projection} from './locproj';
import type {StructureDocument} from './structure';

export default function LocprojPicker({structure,poscar,value,onChange}:{structure?:StructureDocument;poscar?:string;value:string|null;onChange:(value:string|null)=>void}){
 const sites=readProjections(value);
 const lines=poscar?.trim().split(/\r?\n/);
 const symbols=lines?.[5]?.trim().split(/\s+/),counts=lines?.[6]?.trim().split(/\s+/).map(Number);
 const elements=symbols&&counts&&counts.length===symbols.length&&symbols.every(s=>/^[A-Z][a-z]?$/.test(s))&&counts.every(n=>Number.isSafeInteger(n)&&n>=0&&n<=1500)
  ?symbols.flatMap((el,i)=>Array<string>(counts[i]).fill(el)):structure?.atoms.map(a=>a.element)??[];
 const groups=new Map<string,number[]>();
 elements.forEach((el,i)=>{if(!groups.has(el))groups.set(el,[]);groups.get(el)!.push(i+1);});
 function change(ids:number[],field:keyof Projection,v:string){
  const next=new Map(sites);
  for(const id of ids){
   if(!v)next.delete(id);
   else next.set(id,{orbital:'d',method:'Pr',...next.get(id),[field]:v});
  }
  onChange(writeProjections(next));
 }
 function row(label:string,ids:number[]){
  const values=ids.map(id=>sites?.get(id));
  const common=(field:keyof Projection)=>values.every(p=>p?.[field]===values[0]?.[field])?values[0]?.[field]??'':'mixed';
  return <tr key={label}><th scope="row">{label}</th><td><select aria-label={label+' 轨道'} value={common('orbital')} onChange={e=>change(ids,'orbital',e.target.value)}><option value="">未投影</option>{common('orbital')==='mixed'&&<option value="mixed">各位点不同</option>}{orbitals.map(o=><option key={o}>{o}</option>)}</select></td><td><select aria-label={label+' 投影方式'} disabled={values.every(p=>!p)} value={common('method')} onChange={e=>change(ids.filter(id=>sites?.has(id)),'method',e.target.value)}>{!common('method')&&<option value="">—</option>}{common('method')==='mixed'&&<option value="mixed">各位点不同</option>}{radialMethods.map(([id,name])=><option key={id} value={id}>{id} · {name}</option>)}</select></td></tr>;
 }
 const editable=sites&&![...sites.keys()].some(id=>id>elements.length);
 return <div className="locproj-picker">{editable&&elements.length>0&&<><table><thead><tr><th>元素（原子数）</th><th>轨道</th><th>投影方式</th></tr></thead><tbody>{[...groups].map(([el,ids])=>row(el+'（'+ids.length+'）',ids))}</tbody></table><details><summary>按 POSCAR 位点调整</summary><table><tbody>{elements.map((el,i)=>row(el+' #'+(i+1),[i+1]))}</tbody></table></details></>}
 {!elements.length&&<small>连接结构后可按元素设置投影。</small>}{!editable&&value&&<small>已有投影定义可在 INCAR 原文中编辑。</small>}{value&&<><pre>{value}</pre><button type="button" className="text-button" onClick={()=>onChange(null)}>清除此投影</button></>}</div>;
}
