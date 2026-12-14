import {definitions,knownTags} from './parameters';

export type ParameterMatch={tag:string;label:string;context?:string};
const labels=new Map(definitions.map(d=>[d.tag,d.label]));
const tableLabels:Record<string,string>={MAGMOM:'初始磁矩',LDAUL:'U/J 轨道角动量',LDAUU:'U/J · U 值',LDAUJ:'U/J · J 值'};
export const tableTags=Object.keys(tableLabels);
export function parameterLabel(tag:string,fields:Record<string,{label:string}>){
 return fields[tag]?.label||labels.get(tag)||tableLabels[tag]||'';
}

export function searchParameters(items:ParameterMatch[],query:string){
 const key=query.trim().toUpperCase();
 if(!key)return items;
 const rank=(tag:string)=>{const name=tag.toUpperCase();return name===key?0:name.startsWith(key)?1:name.includes(key)?2:3;};
 return items.filter(item=>item.tag.toUpperCase().includes(key)||item.label.toUpperCase().includes(key))
  .sort((a,b)=>rank(a.tag)-rank(b.tag)||a.tag.localeCompare(b.tag));
}

// Preserve offsets for the textarea, including semicolon-separated tags. Ignore
// commented assignments and text inside quoted multiline values such as LOCPROJ.
export function indexIncar(text:string){
 const entries=new Map<string,{offset:number;line:number}>();
 let line=1,offset=0,quoted=false;
 for(const raw of text.split('\n')){
  for(let i=0;i<raw.length;i++){
   if(!quoted&&(i===0||raw[i-1]===';')){
    const match=/^(\s*)([a-z][a-z_0-9/]*)\s*=/i.exec(raw.slice(i));
    if(match){
     const tag=match[2].toUpperCase();
     if(!entries.has(tag))entries.set(tag,{offset:offset+i+match[1].length,line});
    }
   }
   if(raw[i]==='"')quoted=!quoted;
   if(!quoted&&(raw[i]==='!'||raw[i]==='#'))break;
  }
  line++;offset+=raw.length+1;
 }
 return entries;
}

export function incarMatches(entries:ReturnType<typeof indexIncar>,fields:Record<string,{label:string}>,mode:'find'|'add',query:string){
 const tags=mode==='find'?[...entries.keys()]:[...new Set([...knownTags,...Object.keys(fields)])].filter(tag=>!entries.has(tag));
 return searchParameters(tags.map(tag=>{
  const hit=entries.get(tag);
  return {tag,label:parameterLabel(tag,fields),context:hit?'第 '+hit.line+' 行':undefined};
 }),query);
}

// Index only top-level scalar assignments. Values inside projections, kpoints
// and other blocks must not masquerade as file parameters.
export function indexWin(text:string){
 const found=new Map<string,{line:number;offset:number}>();
 let block=false,offset=0,line=1;
 for(const raw of text.replace(/\r\n?/g,'\n').split('\n')){
  if(/^\s*begin\s+/i.test(raw))block=true;
  else if(/^\s*end\s+/i.test(raw))block=false;
  else if(!block){
   const hit=/^(\s*)([a-z][a-z0-9_]*)(?:\s*[:=]|\s+[^#!\s])/i.exec(raw);
   if(hit&&!found.has(hit[2].toLowerCase()))found.set(hit[2].toLowerCase(),{line,offset:offset+hit[1].length});
  }
  offset+=raw.length+1;line++;
 }
 return found;
}
