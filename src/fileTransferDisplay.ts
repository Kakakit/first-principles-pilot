import {requestJson} from './apiClient';
import type {TransferItem,TransferJob} from './projectTransfers';

export type ListedFile={path:string;size_bytes:number;modified_at?:string|null};
export function transferSize(bytes:number){
 if(bytes<1024)return bytes+' B';
 if(bytes<1024**2)return (bytes/1024).toFixed(1)+' KiB';
 if(bytes<1024**3)return (bytes/1024**2).toFixed(1)+' MiB';
 return (bytes/1024**3).toFixed(2)+' GiB';
}
export function transferPercent(job:TransferJob){
 if(job.state==='COMPLETED')return 100;
 if(job.size_bytes<=0)return 0;
 // All bytes may be present before the remote version and local copy have been verified.
 return Math.min(99,Math.max(0,Math.floor(100*job.bytes_transferred/job.size_bytes)));
}
export function transferStatus(job:TransferJob){
 if(job.state==='RUNNING'&&job.bytes_transferred===job.size_bytes)return '正在核对';
 return ({PENDING:'排队中',RUNNING:'下载中',COMPLETED:'已下载',FAILED:'下载失败',CANCELLED:'已暂停'} as Record<string,string>)[job.state]||job.state;
}
export function matchesFile(file:ListedFile,item:TransferItem['reference']){
 return item.artifact_id===file.path&&item.version.size_bytes===file.size_bytes&&item.version.modified_at===file.modified_at;
}
export function fileKey(file:ListedFile){
 return JSON.stringify([file.path,file.size_bytes,file.modified_at]);
}
export function inlineTransfers(files:ListedFile[],jobs:TransferJob[],producerId:string,kind:string){
 const visible=new Map(files.map(file=>[file.path,file]));
 const result=new Map<string,TransferJob>();
 for(const job of jobs){
  const file=visible.get(job.name);
  if(file&&job.download_dir&&job.producer_kind===kind&&job.producer_id===producerId&&job.reference&&matchesFile(file,job.reference)&&!result.has(job.name)){
   result.set(job.name,job);
  }
 }
 return result;
}
export async function transferCatalog(projectId:string,kind:string,id:string):Promise<TransferItem[]>{
 const query=new URLSearchParams({project_id:projectId,producer_kind:kind,producer_id:id});
 return (await requestJson('/api/artifact-refs?'+query)).items;
}
export async function downloadFiles(projectId:string,kind:string,id:string,files:ListedFile[],directory:string){
 await requestJson('/api/file-transfers/downloads',{
  project_id:projectId,producer_kind:kind,producer_id:id,directory,
  files:files.map(({path,size_bytes,modified_at})=>({path,size_bytes,modified_at}))
 });
}
export async function transferAction(key:string,operation:'retry'|'cancel'){
 await requestJson('/api/file-transfers/'+key+'/'+operation,{});
}
