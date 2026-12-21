import RecordPlaceholder from './RecordPlaceholder';
import {useContext,useEffect,useState} from 'react';
import {NewAnalysisContext,PinAnalysisContext} from './analysisCards';
import {requestJson,errorMessage} from './apiClient';
import {analysisLabel,readableSource,type Analysis,type ExtensionManifest} from './extensionModel';

export default function AttemptAnalyses({projectId,nodeId,attemptId,stage,completed}:{projectId:string;nodeId:string;attemptId:string;stage?:string;completed:boolean}){
  const create=useContext(NewAnalysisContext),open=useContext(PinAnalysisContext);
  const [records,setRecords]=useState<Analysis[]>([]),[packages,setPackages]=useState<ExtensionManifest[]>([]);
  const [error,setError]=useState(''),[revision,refresh]=useState(0),[loaded,setLoaded]=useState(false);
  const [choice,setChoice]=useState('');
  useEffect(()=>{
    const controller=new AbortController(),options={signal:controller.signal};
    const q=new URLSearchParams({project_id:projectId,attempt_id:attemptId});
    setLoaded(false);setError('');
    Promise.all([requestJson('/api/extension-host/analyses?'+q,undefined,undefined,options),requestJson('/api/extension-host/packages',undefined,undefined,options)])
      .then(([history,catalog])=>{if(!controller.signal.aborted){setRecords(history.analyses);setPackages(catalog.packages);setLoaded(true);}})
      .catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e));});
    return ()=>controller.abort();
  },[projectId,attemptId,revision]);
  const applicable=packages.filter(p=>p.enabled&&p.contexts.includes('attempt')&&(!p.stages.length||p.stages.includes(stage||'')));
  return <section className="workspace-card"><div className="handoff-heading"><h3>相关分析</h3><button className="text-button" onClick={()=>refresh(v=>v+1)}>刷新</button></div>
    {error&&<p role="alert">{error}</p>}{!loaded&&!error&&<RecordPlaceholder layout="list" label="正在读取本次运行的分析记录"/>}
    {loaded&&!records.length&&<p>这次运行还没有分析记录。</p>}
    {loaded&&records.map(r=><p key={r.id}><button className="button" disabled={!open} onClick={()=>open?.(r)}>{r.manifest.name} · {new Date(r.created_at).toLocaleString()} · {analysisLabel(r.state)}</button>
      {r.sources.filter(s=>s.attempt_id!==attemptId).map(s=>readableSource(s.name)).join('、')}</p>)}
    {loaded&&completed&&create&&<><label className="field">新建分析<select value={choice} onChange={e=>setChoice(e.target.value)}><option value="">选择分析操作</option>{applicable.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <button className="button" disabled={!applicable.some(p=>p.id===choice)} onClick={()=>{const ext=applicable.find(p=>p.id===choice);if(ext)create(nodeId,attemptId,ext);}}>创建卡片并设置参数</button></>}
  </section>;
}
