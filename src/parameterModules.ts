import {useEffect,useSyncExternalStore} from 'react';
import {requestJson,errorMessage} from './apiClient';

export type PersonalField = {tag:string; label:string; kind:'text'|'boolean'|'list'; choices:[string,string][]};
export type PersonalModule = {id:string; name:string; tags:string[]};
export type IncarTemplate={name:string;incar:string};
export type Layout = {defaults?:Record<string,string>;shown:string[]; hidden:string[];order?:string[];members?:Record<string,string[]>};
export type Library = {templates?:IncarTemplate[];modules:PersonalModule[];fields:Record<string,PersonalField>;stages:Record<string,Layout>};
const empty:Library={modules:[],fields:{},stages:{}};
export const defaultLayout:Layout={shown:[],hidden:[]};
const endpoint='/api/workbench-settings';
const listeners=new Set<()=>void>();
let state={library:empty,workspaceRoot:'$HOME/fpilot',revision:0,ready:false,busy:false,message:''};
function publish(next:Partial<typeof state>){
 state={...state,...next};listeners.forEach(fn=>fn());
}
function subscribe(fn:()=>void){listeners.add(fn);return ()=>{listeners.delete(fn);};}
function accept(saved:{workspace_root?:string;parameter_modules?:Library;parameter_modules_revision?:number}){
 publish({workspaceRoot:saved.workspace_root||'$HOME/fpilot',library:saved.parameter_modules??empty,revision:saved.parameter_modules_revision??0,ready:true});
}
export async function reloadLibrary(){
 if(state.busy)return;
 publish({busy:true,message:''});
 try{accept(await requestJson(endpoint));}
 catch(err){publish({ready:false,message:errorMessage(err)});}
 finally{publish({busy:false});}
}
export function useModuleLibrary(){
 useEffect(()=>{
  if(!state.ready)void reloadLibrary();
  const refresh=()=>{void reloadLibrary();};
  window.addEventListener('focus',refresh);
  window.addEventListener('fpilot:settings-changed',refresh);
  return ()=>{window.removeEventListener('focus',refresh);window.removeEventListener('fpilot:settings-changed',refresh);};
 },[]);
 return useSyncExternalStore(subscribe,()=>state);
}
export async function updateLibrary(change:(lib:Library)=>Library,baseRevision=state.revision){
 if(!state.ready||state.busy)return false;
 publish({busy:true,message:''});
 try{
  const saved=await requestJson(endpoint,{parameter_modules:change(state.library),parameter_modules_revision:baseRevision},'PUT');
  if(saved.parameter_modules_revision!==baseRevision+1)throw Error('当前工作台服务尚未加载参数模块功能，请重启本机工作台。');
  accept(saved);return true;
 }catch(err){publish({message:errorMessage(err)});return false;}
 finally{publish({busy:false});}
}
const legacyKey='fpilot.incar-modules.v1';
export function legacyLibrary():Library|null{
 try{if(localStorage.getItem(legacyKey+'.imported')==='yes')return null;
 const data=JSON.parse(localStorage.getItem(legacyKey)||'null');
 return data?.modules?.length?{modules:data.modules,fields:data.fields,stages:data.stages}:null;
 }catch{return null;}
}
export function importLegacy(lib:Library,legacy:Library):Library{
 const modules=[...lib.modules,...legacy.modules.filter(m=>!lib.modules.some(global=>global.id===m.id))];
 return {...lib,modules,fields:{...legacy.fields,...lib.fields},stages:{...legacy.stages,...lib.stages}};
}
export function toggleMember(values:string[],value:string){
 return values.includes(value)?values.filter(item=>item!==value):[...values,value];
}
export function withoutModule(lib:Library,id:string):Library{
 const stages=Object.fromEntries(Object.entries(lib.stages).map(([key,layout])=>{
  const members={...layout.members};
  delete members[memberKey(id)];
  return [key,{...layout,members,order:layout.order?.filter(item=>item!==id),shown:layout.shown.filter(item=>item!==id)}];
 }));
 return {...lib,modules:lib.modules.filter(m=>m.id!==id),stages};
}

export const systemGroups:[string,string[]][]=[
  ['电子设置',['XC_FUNCTIONAL','ENCUT','EDIFF','PREC','ALGO','ISMEAR','SIGMA','NELM','NBANDS','LREAL','LASPH','AMIX','BMIX','AMIX_MAG','BMIX_MAG']],
  ['离子与晶胞',['NSW','IBRION','ISIF','EDIFFG']],
  ['DFT+U',['LDAU','LDAUTYPE','LMAXMIX']],
  ['磁性与 SOC',['ISPIN','LSORBIT','LNONCOLLINEAR','SAXIS','GGA_COMPAT','LORBMOM']],
  ['来源与重启',['ISTART','ICHARG','LWAVE','LCHARG','ISYM','LORBIT','LOCPROJ','NEDOS','EMIN','EMAX']],
  ['并行参数',['NCORE','KPAR']]
 ];

export function memberKey(id:string){
 return id.startsWith('system:')?id.slice(7):'custom:'+id;
}

export function copyStageLayout(lib:Library,source:string,targets:string[]):Library{
 const layout=lib.stages[source]??defaultLayout;
 const members={...layout.members};
 // Custom modules without overrides inherit their tags from the shared library.
 // Freeze that membership for the copies so later edits stay in their stage.
 for(const module of lib.modules){
  members[memberKey(module.id)]??=module.tags;
 }
 const stages={...lib.stages};
 for(const target of targets){
  if(target===source)continue;
  const copy=structuredClone({...layout,members});
  delete copy.defaults;
  if(stages[target]?.defaults)copy.defaults=stages[target].defaults;
  stages[target]=copy;
 }
 return {...lib,stages};
}

export function stageModules(lib:Library,stage:string){
 const layout=lib.stages[stage]??defaultLayout;
 const builtins=[0,3,2,1,4,5].map(i=>({id:'system:'+i,name:systemGroups[i][0],tags:systemGroups[i][1]}));
 const byId=new Map([...lib.modules,...builtins].map(m=>[m.id,m]));
 const order=new Set([...(layout.order??[]),...byId.keys()]);
 const modules=[];
 for(const id of order){
  const module=byId.get(id);
  if(!module)continue;
  const key=memberKey(id);
  const visible=id.startsWith('system:')?!layout.hidden.includes(key):layout.shown.includes(id);
  modules.push({...module,visible,tags:layout.members?.[key]??module.tags});
 }
 return modules;
}

export type LayoutItem={id:string;tag?:string};
export type DropPosition=LayoutItem & {after:boolean};

function insertAt(items:string[],item:string,anchor:string|undefined,after:boolean){
 if(item===anchor)return items;
 const next=items.filter(value=>value!==item);
 const offset=anchor===undefined?next.length:next.indexOf(anchor)+Number(after);
 next.splice(offset,0,item);
 return next;
}

export function moveLayoutItem(lib:Library,stage:string,source:LayoutItem,target:DropPosition):Library{
 const modules=stageModules(lib,stage);
 const from=modules.find(m=>m.id===source.id&&m.visible);
 const to=modules.find(m=>m.id===target.id&&m.visible);
 if(!from||!to)return lib;
 const layout=lib.stages[stage]??defaultLayout;
 let next:Layout;
 if(source.tag===undefined){
  if(from===to)return lib;
  const order=insertAt(modules.map(m=>m.id),from.id,to.id,target.after);
  next={...layout,order};
 }else{
  const tag=source.tag;
  if(!from.tags.includes(tag)||target.tag&&!to.tags.includes(target.tag))return lib;
  if(from===to&&tag===target.tag)return lib;
  const members={...layout.members};
  if(from!==to)members[memberKey(from.id)]=from.tags.filter(t=>t!==tag);
  members[memberKey(to.id)]=insertAt(to.tags,tag,target.tag,target.after);
  next={...layout,members};
 }
 return {...lib,stages:{...lib.stages,[stage]:next}};
}
