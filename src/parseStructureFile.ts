import {requestJson,requestTimeouts} from './apiClient';
import {validateStructure,verifySource} from './structure';

export async function parseStructureFile(file:File,format:'poscar'|'cif',signal?:AbortSignal){
  if(file.size>256*1024)throw new Error('结构文件不能超过 256 KiB。');
  const bytes=new Uint8Array(await file.arrayBuffer());
  let binary='';
  for(const byte of bytes)binary+=String.fromCharCode(byte);
  const doc=await requestJson('/api/structures/parse',{filename:file.name,format,base64:btoa(binary)},undefined,{signal,timeoutMs:requestTimeouts.local});
  validateStructure(doc);
  await verifySource(doc);
  return doc;
}
