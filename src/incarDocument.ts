import {readProjections} from './locproj';
// Form edits cover ordinary scalar assignments. Quoted blocks and continuations
// stay in the full-file editor, where their original spelling is preserved.
const projectionBlock=/^([ \t]*LOCPROJ[ \t]*=[ \t]*)("[^"#;!=]*")(?=[ \t]*(?:[#!;]|\r?$))/gim;
export function simpleIncar(text:string){
 const blocks=new Map<string,string>();
 let marker='__FPILOT_PROJECTION_';
 while(text.includes(marker))marker+='_';
 text=text.replace(projectionBlock,(whole,prefix,quoted)=>{
  if(!readProjections(quoted))return whole;
  const key=marker+blocks.size;
  blocks.set(key,quoted);return prefix+key;
 });
 if(/["{}\\]/.test(text.replace(/[#!][^\n]*/g,'')))return null;
 const values:Record<string,string>={};
 for(const line of text.split(/\r?\n/)){
  for(const part of line.split(/[#!]/,1)[0].split(';')){
   const match=part.match(/^\s*([\w/]+)\s*=\s*(.*?)\s*$/);
   if(match)values[match[1].toUpperCase()]=blocks.get(match[2])??match[2];
  }
 }
 return values;
}

export function changeAssignment(text:string,tag:string,value:string|null){
 if(tag==='LOCPROJ')text=text.replace(projectionBlock,(whole,prefix,quoted)=>readProjections(quoted)?prefix+'existing':whole);
 const name=tag==='XC_FUNCTIONAL'?'GGA':tag;
 const written=value==='true'?'.TRUE.':value==='false'?'.FALSE.':tag==='XC_FUNCTIONAL'&&value==='PBE'?'PE':tag==='XC_FUNCTIONAL'&&value==='PBEsol'?'PS':tag==='XC_FUNCTIONAL'&&value==='LDA'?null:value;
 let found=false;
 const result=text.split(/(\r?\n)/).map(line=>{
  const comment=line.search(/[#!]/),end=comment<0?line.length:comment;
  return line.slice(0,end).split(';').map(part=>{
   const match=part.match(/^(\s*([\w/]+)\s*=\s*)(.*?)(\s*)$/);
   if(match?.[2].toUpperCase()!==name)return part;
   found=true;
   return written===null?'':match[1]+written+match[4];
  }).join(';')+line.slice(end);
 }).join('');
 return found||written===null?result:result+(result&&!result.endsWith('\n')?'\n':'')+name+' = '+written+'\n';
}

export async function readIncarFile(file:File){
 if(file.size>262144)throw Error('文件超过 256 KiB。');
 const raw=await file.text();
 if(!raw.trim())throw Error('文件为空。');
 if(raw.includes('\0'))throw Error('请输入普通文本。');
 return raw;
}
