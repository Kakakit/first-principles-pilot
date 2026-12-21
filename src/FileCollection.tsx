import RecordPlaceholder from './RecordPlaceholder';
import {useEffect,useState} from 'react';
import {errorMessage} from './apiClient';
import {transferCatalog} from './fileTransferDisplay';
import RunFileTable,{type Artifact} from './RunFileTable';

export default function CatalogFiles({projectId,kind,id}:{projectId:string;kind:'attempt'|'analysis';id:string}){
 const [files,setFiles]=useState<Artifact[]|null>(null);
 const [error,setError]=useState('');
 const [revision,reload]=useState(0);
 useEffect(()=>{
  let current=true;
  setError('');
  void transferCatalog(projectId,kind,id).then(items=>{
   if(current)setFiles(items.map(({reference:r,label})=>({
    path:r.artifact_id,name:label,category:kind==='analysis'?'分析结果':'运行文件',
    size_bytes:r.version.size_bytes??0,modified_at:r.version.modified_at,previewable:false
   })));
  }).catch(cause=>{if(current)setError(errorMessage(cause));});
  return ()=>{current=false;};
 },[projectId,kind,id,revision]);
 return <section className="result-files catalog-downloads" aria-label="结果文件">
  {error?<p role="alert">{error}<button className="text-button" onClick={()=>reload(n=>n+1)}>重试</button></p>
   :files===null?<RecordPlaceholder layout="list" label="正在读取文件列表"/>
   :files.length?<RunFileTable projectId={projectId} kind={kind} attemptId={id} files={files}/>
   :<p>暂无可下载文件，请在原结果页刷新文件列表。</p>}
 </section>;
}
