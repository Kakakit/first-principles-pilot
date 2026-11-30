import {useEffect,useRef,useState} from 'react';
import {parseStructureFile} from './parseStructureFile';
import {templateChain,type BatchInput} from './structureBatch';
import {type Project,type Step,uid} from './model';
import {useDialogFocus} from './useDialogFocus';

type Row={id:string;name:string;structure?:BatchInput['structure'];error?:string;included:boolean};
export default function StructureBatchDialog({project,selection,close,create}:{project:Project;selection:string[];close:()=>void;create:(rows:BatchInput[],ids:string[])=>void}){
  const [rows,setRows]=useState<Row[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const request=useRef<AbortController|null>(null),created=useRef(false);
  useDialogFocus(true,'.structure-batch-dialog',close);
  useEffect(()=>()=>request.current?.abort(),[]);
  const [ids,setIds]=useState(selection);
  let chain:Step[]=[];let templateError='';
  try{chain=templateChain(project,ids);}catch(e){templateError=(e as Error).message;}
  const stages=chain?.length||0;
  const ready=rows.flatMap(r=>r.included&&r.structure?[{name:r.name,structure:r.structure}]:[]);
  const over=project.nodes.length+stages*ready.length>500||project.edges.length+(stages-1)*ready.length>2000;
  const load=async(files:File[],replace?:string)=>{
    if(request.current||!files.length)return;
    const controller=new AbortController();request.current=controller;setBusy(true);setError('');
    const seen=new Set(rows.filter(r=>r.id!==replace).map(r=>r.name));
    try{
      for(const file of files){
        if(controller.signal.aborted)break;
        const path=file.webkitRelativePath||file.name;
        let name=path,index=1;
        while(seen.has(name))name=path+' ('+(++index)+')';
        seen.add(name);
        const row:Row={id:replace||uid(),name,included:true};
        try{row.structure=await parseStructureFile(file,/\.cif$/i.test(file.name)?'cif':'poscar',controller.signal);}
        catch(e){row.error=(e as Error).message;row.included=false;}
        if(!controller.signal.aborted)setRows(old=>replace?old.map(r=>r.id===replace?row:r):[...old,row]);
      }
    }finally{if(!controller.signal.aborted)setBusy(false);request.current=null;}
  };
  const commit=()=>{
    if(created.current||busy||!ready.length||over||templateError)return;
    created.current=true;
    try{create(ready,ids);close();}catch(e){setError((e as Error).message);created.current=false;}
  };
  return <div className="modal-backdrop"><section className="modal structure-batch-dialog" role="dialog" aria-modal="true" aria-labelledby="batch-draft-title"
    onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();void load(Array.from(e.dataTransfer.files));}}>
    <h2 id="batch-draft-title">应用到多个结构</h2>
    <label>选择一条流程<select defaultValue="" onChange={e=>{
      if(!e.target.value){setIds(selection);return;}
      const parents=new Set<string>(),pending=[e.target.value];
      while(pending.length){const id=pending.pop()!;if(parents.has(id))continue;parents.add(id);for(const edge of project.edges)if(edge.target===id)pending.push(edge.source);}
      setIds([...parents]);
    }}><option value="">使用画布选区</option>{project.nodes.filter(n=>n.data.executionMode==='vasp'&&n.data.kind!=='structure').map(n=><option value={n.id} key={n.id}>截至 {n.data.label}</option>)}</select></label>
    <p>{templateError||chain?.map(n=>n.data.label).join(' → ')}</p>
    <p>复制节点参数与规则网格。逐位点磁矩表、节点 POSCAR 修改、显式 k 点、节点赝势和 Wannier 投影需要逐项重设。历史运行引用将清除。请核对项目共享设置及手写 INCAR 中的 MAGMOM、LDAU 顺序。</p>
    <label>添加结构文件（也可拖入）<input type="file" multiple disabled={busy} onChange={e=>{void load(Array.from(e.target.files||[]));e.target.value='';}}/></label>
    <label>按目录导入 POSCAR、CONTCAR 和 CIF<input type="file" multiple ref={el=>el?.setAttribute('webkitdirectory','')} disabled={busy} onChange={e=>{const files=Array.from(e.target.files||[]).filter(f=>/^(POSCAR|CONTCAR)([._-].*)?$|\.(vasp|poscar|cif)$/i.test(f.name));if(!files.length)setError('目录中未找到结构文件');void load(files);e.target.value='';}}/></label>
    {rows.length>0&&<div className="batch-row-list"><table><thead><tr><th>采用</th><th>文件</th><th>结构预览</th></tr></thead><tbody>{rows.map(row=><tr key={row.id}><td><input type="checkbox" aria-label={'采用 '+row.name} checked={row.included} disabled={!row.structure||busy} onChange={()=>setRows(old=>old.map(r=>r===row?{...r,included:!r.included}:r))}/></td><td>{row.name}</td><td>{row.structure?<details><summary>{row.structure.formula} · {row.structure.atoms.length} 个原子</summary><ol>{chain.map((n,i)=><li key={n.id}>{n.data.label} · {i===0?row.name:'上游：'+chain[i-1].data.label}{n.data.parameters?.values.ENCUT?' · ENCUT '+n.data.parameters.values.ENCUT+' eV':''}</li>)}</ol>{row.structure.warnings.join('；')}</details>:<>{row.error}<label>替换<input type="file" disabled={busy} onChange={e=>{if(e.target.files?.[0])void load([e.target.files[0]],row.id);}}/></label></>}</td></tr>)}</tbody></table></div>}
    <p role="status">{busy?'正在解析 · ':''}{ready.length} 个结构 · {Math.max(0,stages-1)*ready.length} 个计算节点 · {rows.filter(r=>r.error).length} 个文件解析失败</p>
    {(error||over)&&<p role="alert">{error||'生成后超过项目容量，请减少勾选的结构。'}</p>}
    <div className="recipe-actions"><button className="button primary" disabled={!ready.length||busy||over||!!templateError} onClick={commit}>创建批量草稿</button><button className="button" onClick={close}>关闭</button></div>
  </section></div>;
}
