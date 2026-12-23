import {useEffect,useRef,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import {saveBytes} from './structure';
import {causes,restarts,newPlan,newRule,moveRule,describeRule,type Plan,type Rule,type Library,type MatchRow} from './failureRules';
import {statusLabel} from './statusLabels';
import './failure-rules.css';

const path='/api/failure-rules';
type Seed=Pick<Rule,'name'|'cause'|'patch'|'stage'|'restart'>&{example?:string;removed?:string[]};
type History={id:string;job_id?:string;state:string;stage_slug?:string};

function Trial({plan}:{plan:Plan}){
 const [query,setQuery]=useState(''),[rows,setRows]=useState<History[]>([]),[page,setPage]=useState(0),[more,setMore]=useState(false);
 const [result,setResult]=useState<{id:string;row?:MatchRow}>(),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const epoch=useRef(0);
 useEffect(()=>{epoch.current++;setResult(undefined);setBusy(false);},[plan]);
 async function run(item?:History,offset=0){
  const key=++epoch.current;
  setBusy(true);setError('');setResult(undefined);
  try{
   if(item){
    const value=await requestJson(path+'/trial',{plan,attempt_id:item.id});
    if(key===epoch.current)setResult({id:item.id,row:value.row});
   }else{
    const value=await requestJson(path+'/history?q='+encodeURIComponent(query)+'&offset='+offset);
    if(key===epoch.current){setRows(value.items);setMore(value.more);setPage(offset);if(!value.items.length)setError('没有匹配的历史运行');}
   }
  }catch(e){if(key===epoch.current)setError(errorMessage(e));}
  finally{if(key===epoch.current)setBusy(false);}
 }
 const row=result?.row;
 return <details className="fr-trial"><summary>用历史任务试匹配</summary>
  <p>按当前编辑内容试算，只读本机记录。留空可列出最近的 VASP 和能窗任务。</p>
  <div className="fr-actions"><input type="search" aria-label="历史作业号或运行 ID" placeholder="作业号或运行 ID" value={query} onKeyDown={e=>{if(e.key==='Enter')void run();}} onChange={e=>{setQuery(e.target.value);setRows([]);setResult(undefined);setPage(0);setMore(false);}}/>
  <button className="button" disabled={busy} onClick={()=>void run()}>查找任务</button></div>
  {error&&<p role="alert">{error}</p>}
  {result&&<div role="status" className="fr-note">{row?<><strong>{row.reason}</strong> · {row.rule?.name||row.stop||'需人工核查'}
   {row.rule&&<p>{describeRule(row.rule)}</p>}{(row.matches?.length||0)>1&&<p>按优先级命中 {row.matches?.join('、')}</p>}</>:'未发现可匹配的异常。'}</div>}
  <div className="fr-history">{rows.map(r=><button key={r.id} className="button" disabled={busy} aria-pressed={result?.id===r.id} onClick={()=>void run(r)}>{r.job_id||r.id.slice(-10)} · {r.stage_slug} · {statusLabel(r.state)} · 试匹配</button>)}</div>
  <div className="fr-actions">{page>0&&<button className="text-button" onClick={()=>void run(undefined,page-20)}>上一页</button>}{more&&<button className="text-button" onClick={()=>void run(undefined,page+20)}>下一页</button>}</div>
 </details>;
}

function Editor({rule:r,change}:{rule:Rule;change:(patch:Partial<Rule>)=>void}){
 const field=(key:'name'|'server'|'keyword'|'node'|'walltime'|'project_id'|'node_id',label:string,placeholder='')=><label>{label}<input value={r[key]} placeholder={placeholder} onChange={e=>change({[key]:e.target.value})}/></label>;
 return <div className="fr-editor">
  <div className="fr-grid">{field('name','规则名称')}
   <label>计算类型<select value={r.stage} onChange={e=>change({stage:e.target.value,...((e.target.value==='wannier90')!==(r.stage==='wannier90')?{cause:'failed',restart:'keep'}:{})})}>{['*','scf','relax','dos','bands','vasp-wannier','wannier90'].map(k=><option value={k} key={k}>{k==='*'?'全部 VASP 计算':k.toUpperCase()}</option>)}</select></label>
  </div>
  <details><summary>限制适用范围{[r.server,r.project_id,r.node_id].filter(Boolean).length?' · 已限定':' · 不限'}</summary>
   <div className="fr-grid">{field('server','服务器别名')}{field('project_id','项目 ID')}{field('node_id','计算节点 ID')}</div>
  </details>
  <h4>满足以下全部条件</h4>
  <div className="fr-grid"><label>异常类型<select value={r.cause} onChange={e=>change({cause:e.target.value as Rule['cause']})}>{Object.entries(causes).filter(([k])=>r.stage==='wannier90'?!['nelm','nsw','zbrent'].includes(k):!['disentangle','localize'].includes(k)).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
   {field('keyword','回执或日志包含',r.cause==='keyword'?'必填，按原文匹配':'选填，不区分大小写')}</div>
  {r.keyword||r.cause==='keyword'?<small>仅检查本机回执、备注及已缓存的 OUTCAR、vasp.out 末尾片段。缺少日志时请先在结果页预览文件。</small>:null}
  <label>原 {r.stage==='wannier90'?'.win（num_iter、dis_num_iter）':'INCAR'} 参数条件<textarea rows={2} value={r.condition} placeholder="可留空。每行一个 TAG = 值，逐项相等时匹配" onChange={e=>change({condition:e.target.value})}/></label>
  <h4>命中后</h4>
  <div className="fr-grid"><label>处理方式<select value={r.action} onChange={e=>change({action:e.target.value as Rule['action']})}><option value="review">生成方案，逐项确认</option><option value="notify">仅在监控中提醒</option></select></label>
  {r.action==='review'&&<label>续算方式<select value={r.restart} onChange={e=>change({restart:e.target.value as Rule['restart']})}>{Object.entries(restarts).filter(([k])=>r.stage==='wannier90'?['keep','checkpoint'].includes(k):k!=='checkpoint').map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>}</div>
  {r.action==='review'&&<>
   <label>本次 {r.stage==='wannier90'?'.win（num_iter、dis_num_iter）':'INCAR'} 修改<textarea rows={3} placeholder="沿用原参数，或每行填写一个 TAG = 值" value={r.patch} onChange={e=>change({patch:e.target.value})}/></label>
   <details open={Boolean(r.node||r.cores||r.walltime)||undefined}><summary>更改计算资源</summary>
    <div className="fr-grid">{field('node','计算节点名','沿用原节点')}{field('walltime','最长运行时间','HH:MM:SS')}
    <label>核数<input type="number" min="1" placeholder="沿用原核数" value={r.cores||''} onChange={e=>change({cores:Number(e.target.value)})}/></label></div>
   </details>
   <div className="fr-grid"><label>本规则最多重算次数<input type="number" min="1" max="20" value={r.limit||''} onChange={e=>change({limit:Number(e.target.value)})}/></label>
   <label>达到上限后<select value={r.exhausted} onChange={e=>change({exhausted:e.target.value as Rule['exhausted']})}><option value="stop">交给人工处理</option><option value="next">匹配下一条规则</option></select></label></div>
  </>}
 </div>;
}

export default function FailureRuleSettings({seedId}:{seedId?:string}){
 const [library,setLibrary]=useState<Library>(),[active,setActive]=useState(''),[editing,setEditing]=useState('');
 const [busy,setBusy]=useState(false),[dirty,setDirty]=useState(false),[notice,setNotice]=useState(''),[error,setError]=useState('');
 const [seed,setSeed]=useState<Seed>(),[reload,refresh]=useState(0);
 const upload=useRef<HTMLInputElement>(null);
 useEffect(()=>{
  let stopped=false;
  setError('');setBusy(true);
  void (async()=>{
   try{
    const value:Library=await requestJson(path);
    const source:Seed|undefined=seedId?await requestJson(path+'/seed/'+encodeURIComponent(seedId)):undefined;
    if(stopped)return;
    setSeed(source);setLibrary(value);setActive(value.plans[0]?.id||'');setEditing('');setDirty(false);
   }catch(e){if(!stopped)setError(errorMessage(e));}
   finally{if(!stopped)setBusy(false);}
  })();
  return ()=>{stopped=true;};
 },[seedId,reload]);
 const plans=library?.plans||[],plan=plans.find(p=>p.id===active);
 const update=(next:Plan[])=>{if(library){setLibrary({...library,plans:next});setDirty(true);setNotice('');setError('');}};
 const change=(patch:Partial<Plan>)=>update(plans.map(p=>p===plan?{...p,...patch}:p));
 function add(p:Plan){update([...plans,p]);setActive(p.id);setEditing(p.rules[0]?.id||'');}
 function addRule(r:Rule){
  if(plan){change({rules:[...plan.rules,r]});setEditing(r.id);}
  else add({...newPlan(),rules:[r]});
 }
 async function save(){
  if(!library)return;
  setBusy(true);setError('');
  try{
   const value:Library=await requestJson(path,{plans,revision:library.revision});
   setLibrary(value);setDirty(false);setNotice('规则库已保存。已授权计划继续使用各自的冻结版本。');
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 }
 async function readFile(file:File){
  setBusy(true);
  try{
   if(file.size>1048576)throw new Error('导入文件超过 1 MiB');
   const p=JSON.parse(await file.text());
   const checked:Plan=await requestJson(path+'/validate',p);
   add({...checked,id:crypto.randomUUID(),rules:checked.rules.map(r=>({...r,id:crypto.randomUUID()}))});
  }catch(e){setError(errorMessage(e));}finally{setBusy(false);}
 }
 return <section className="fr" id="failure-rules">
  <h3>失败处理规则</h3><p>按顺序匹配 VASP 和 Wannier90 能窗异常。默认逐项确认，可在提交新计划时单独授权自动恢复。UNKNOWN 和主动取消的任务不会生成重算方案。</p>
  <div className="fr-actions fr-toolbar"><button className="button primary" disabled={busy||!dirty} onClick={()=>void save()}>保存规则库</button>
   <button className="button" disabled={!library||busy} onClick={()=>add(newPlan())}>新建方案</button>
   <input hidden type="file" accept=".json" ref={upload} onChange={e=>{const file=e.target.files?.[0];if(file)void readFile(file);e.target.value='';}}/>
   <button className="text-button" disabled={!library||busy} onClick={()=>upload.current?.click()}>导入方案</button>
   {plan&&<button className="text-button" onClick={()=>saveBytes('failure-plan.json',JSON.stringify(plan,null,2))}>导出当前方案</button>}
   {dirty&&<small>有未保存的修改</small>}
  </div>
  {error&&<p role="alert">{error} <button className="text-button" onClick={()=>{if(!dirty||confirm('放弃未保存的修改，重新读取规则库？'))refresh(n=>n+1);}}>重新加载</button></p>}
  {notice&&<p role="status">{notice}</p>}
  <fieldset disabled={busy}>
   {plan&&<div className="fr-grid"><label>当前方案<select value={plan.id} onChange={e=>{setActive(e.target.value);setEditing('');}}>{plans.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
    <label>方案名称<input value={plan.name} onChange={e=>change({name:e.target.value})}/></label>
    <label>单项累计重算上限<input type="number" min="1" max="20" value={plan.limit||''} onChange={e=>change({limit:Number(e.target.value)})}/></label></div>}
   {seed&&<div className="fr-note"><strong>从问题记录创建 · {seed.name}</strong>
    <p>{seed.example?'已找到关联的收敛运行 '+seed.example+'，仅带入新增和修改的参数，请核对来源。':'没有可核验的收敛重算，需自行填写处理动作。'}</p>
    {!!seed.removed?.length&&<p>未带入删除项 {seed.removed.join('、')}</p>}
    <button className="button" onClick={()=>{const {name,stage,cause,patch,restart}=seed;addRule({...newRule(),name,stage,cause,patch,restart,enabled:false});setSeed(undefined);}}>添加为停用规则</button></div>}
   {!plan&&library&&<p>还没有方案。新建方案后可添加多条规则，按优先级逐项匹配。</p>}
   {plan&&<>
    <div className="fr-actions"><button className="button" onClick={()=>addRule(newRule())}>添加规则</button>
    <button className="text-button" onClick={()=>{if(confirm('从规则库移除此方案？保存后生效，冻结版本保留。')){const next=plans.filter(p=>p!==plan);update(next);setActive(next[0]?.id||'');}}}>移除方案</button></div>
    {plan.rules.map((rule,index)=>{
     const modify=(patch:Partial<Rule>)=>change({rules:plan.rules.map(r=>r===rule?{...rule,...patch}:r)});
     const move=(to:number)=>change({rules:moveRule(plan.rules,index,to)});
     return <article key={rule.id} className="fr-rule">
      <div className="fr-actions" draggable onDragStart={e=>e.dataTransfer.setData('text/x-fpilot-rule',rule.id)} onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();change({rules:moveRule(plan.rules,plan.rules.findIndex(r=>r.id===e.dataTransfer.getData('text/x-fpilot-rule')),index)});}}>
       <input type="checkbox" aria-label={'启用 '+rule.name} checked={rule.enabled} onChange={e=>modify({enabled:e.target.checked})}/>
       <button className="text-button fr-name" aria-expanded={editing===rule.id} onClick={()=>setEditing(editing===rule.id?'':rule.id)}>{index+1} · {rule.name||'未命名规则'}</button>
       <button className="text-button" disabled={!index} onClick={()=>move(index-1)}>上移</button>
       <button className="text-button" disabled={index===plan.rules.length-1} onClick={()=>move(index+1)}>下移</button>
       <button className="text-button" onClick={()=>addRule({...rule,id:crypto.randomUUID(),name:rule.name+' 副本'})}>复制</button>
       <button className="text-button" onClick={()=>change({rules:plan.rules.filter(r=>r!==rule)})}>移除</button>
      </div>
      {editing===rule.id?<Editor rule={rule} change={modify}/>:<p>{causes[rule.cause]} · {describeRule(rule)}</p>}
     </article>;
    })}
    <Trial plan={plan}/>
   </>}
  </fieldset>
 </section>;
}
