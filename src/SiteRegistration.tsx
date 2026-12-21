import './ssh-assistant.css';
import {useSshAssistant} from './SshAssistant';
import NewSshConnection from './NewSshConnection';
import DisclosureLabel from './DisclosureLabel';
import {useEffect,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import type {ServerConfig,RegisteredProfile} from './executionUi';

const initial={alias:'',scheduler:'pbs',resource_policy:'scheduler_queue',command_mode:'opaque',queue:'',python:'',mpi_executable:'',vasp_executable:'',ncl_executable:'',environment_script:'',module:'',remote_workspace_root:'$HOME/fpilot',runtime_source:'script',pyw90_python:'',pyw90_package:''};
type Connection={resolved:Record<string,string>;python?:{path:string;version:number[]};schedulers?:string[];note:string;connected?:boolean;workspace?:{ready:boolean;absolute_path?:string;existing_parent?:string;note?:string}};

export default function SiteRegistration({onRegistered}:{onRegistered:(config:ServerConfig,profiles:RegisteredProfile[])=>void}){
  const [form,setForm]=useState(initial),[aliases,setAliases]=useState<string[]>([]),[message,setMessage]=useState(''),[busy,setBusy]=useState(false),[connection,setConnection]=useState<Connection|null>(null);
  const [temporary,setTemporary]=useState(false),[offerReauth,setOfferReauth]=useState(false);
  const [mode,setMode]=useState<'existing'|'new'>('new');
  const [reading,setReading]=useState(true);
  useEffect(()=>{void requestJson('/api/sites').then(v=>{setAliases(v.ssh_aliases);if(v.ssh_aliases.length)setMode("existing");if(v.ssh_aliases.length===1)setForm(old=>old.alias?old:{...old,alias:v.ssh_aliases[0]});}).catch(e=>setMessage(errorMessage(e))).finally(()=>setReading(false));},[]);
  useEffect(()=>{void requestJson('/api/workbench-settings').then(v=>setForm(old=>({...old,remote_workspace_root:v.workspace_root||'$HOME/fpilot'}))).catch(()=>{});},[]);
  const field=(key:keyof typeof initial,value:string)=>setForm(old=>({...old,[key]:value}));
  const assistant=useSshAssistant((alias,session)=>void run(session?'session':'connect',alias));
  function clearFeedback(){assistant.clear();setMessage('');setOfferReauth(false);}
  function start(data:object){
    clearFeedback();setConnection(null);setTemporary(false);void assistant.start(data);
  }
  async function run(action:'parse'|'connect'|'register'|'session',alias=form.alias){
    setBusy(true);setMessage('');
    try{
      assistant.clear();
      let value=mode==='new'?{...form,alias,python:''}:form;
      if(mode==='new'){
        const sites=await requestJson('/api/sites');
        setAliases(sites.ssh_aliases);
        if(!sites.ssh_aliases.includes(alias))throw new Error('尚未保存本机 SSH 连接。请打开免密登录助手，在终端核对地址并确认。');
        setForm(value);
      }
      if(action==='parse'){
        const result=await requestJson('/api/sites/check-ssh',{alias:form.alias});setConnection(result);setMessage(result.note);return;
      }
      if(action==='connect'||action==='session'||action==='register'&&(!connection?.workspace?.ready||form.python!==(connection?.python?.path||''))){
        const result:Connection=await requestJson('/api/sites/test-connection',{alias,python:value.python,remote_workspace_root:form.remote_workspace_root,fresh:action==='connect'||action==='register'&&!temporary});
        setConnection(result);value={...value,python:result.python?.path||value.python};
        if(action!=='register'&&result.schedulers?.length===1)value={...value,scheduler:result.schedulers[0]};
        setForm(value);setMessage(result.connected?'':result.note);
        if(action==='connect'||action==='session'){setTemporary(action==='session');setOfferReauth(false);setMode('existing');return;}
        if(!result.workspace?.ready)throw new Error('工作目录未通过检查，请修改后再保存。');
      }
      const result=await requestJson('/api/sites',value);
      onRegistered(result.config,result.registered_profiles);window.dispatchEvent(new Event('fpilot:settings-changed'));
      setMessage(value.python?'服务器已登记，请确认新项目的默认计算目录。':'服务器基本信息已保存。请在服务器详情中核对可用的远端 Python。');
    }catch(e){if(action==='connect'||action==='session'){setConnection(null);setOfferReauth(true);}setMessage(errorMessage(e));}finally{setBusy(false);}
  }
  if(reading)return <p role="status">正在读取本机 SSH 配置…</p>;
  const step=connection?.connected?2:assistant.feedback||busy||offerReauth?1:0;
  return <section className="input-submit-card site-registration"><h3>添加服务器</h3>
    <ol className="ssh-steps" aria-label="添加服务器步骤">
      {['填写连接','认证与验证','确认目录'].map((item,i)=>{
        return <li key={item} aria-current={step===i?'step':undefined} data-done={i<step}><span>{i<step?'✓':i+1}</span>{item}</li>;
      })}
    </ol>
    {assistant.feedback}
    {busy&&<p role="status">正在检查服务器配置…</p>}{message&&<p role={offerReauth?'alert':'status'}>{message}</p>}
    <fieldset disabled={busy||assistant.waiting}>
      <div hidden={!!connection?.connected}>
      <div className="button-row" role="group" aria-label="连接方式">{(['new','existing'] as const).map(m=><button className="button" key={m} aria-pressed={mode===m} onClick={()=>{assistant.clear();setMode(m);setConnection(null);setOfferReauth(false);setTemporary(false);setMessage('');}}>{m==='existing'?'使用已有 SSH 连接':'首次配置免密登录'}</button>)}</div>
      <div hidden={mode!=='new'}><NewSshConnection aliases={aliases} onStart={start} onEdit={clearFeedback} onVerify={alias=>void run('connect',alias)}/></div>
      {mode==='existing'&&<>
      <label className="workbench-field-line"><span className="field-line-name">本机 SSH 别名</span><input list="fpilot-ssh-aliases" value={form.alias} onChange={e=>{clearFeedback();setForm({...form,alias:e.target.value,python:''});setConnection(null);setOfferReauth(false);setTemporary(false);}}/></label>
      <datalist id="fpilot-ssh-aliases">{aliases.map(a=><option key={a} value={a}/>)}</datalist>
      <div className="button-row"><button className="button" disabled={!form.alias} onClick={()=>void run('parse')}>查看连接信息</button><button className="button" disabled={!form.alias} onClick={()=>void run('connect')}>验证并继续</button><button className="button" disabled={!form.alias} onClick={()=>start({setup:form.alias})}>配置免密登录</button></div>
      </>}
      </div>
      {connection?.connected&&<button type="button" className="text-button" onClick={()=>{setConnection(null);clearFeedback();setTemporary(false);}}>更换连接</button>}
      {connection&&<p>{connection.connected?'软件连接已通过':'配置已解析，尚未连接'} · {connection.resolved.user}@{connection.resolved.hostname}:{connection.resolved.port}{connection.python&&` · Python ${connection.python.version.join('.')}：${connection.python.path}`}</p>}
      {connection?.workspace&&<p>{connection.workspace.ready?`工作区检查通过：${connection.workspace.absolute_path}；已有父目录 ${connection.workspace.existing_parent}。尚未创建目录。`:connection.workspace.note}</p>}
      {mode==='existing'&&connection?.connected&&<><h4>检查服务器工作目录</h4>
      <label>服务器工作目录<input value={form.remote_workspace_root} onChange={e=>{field('remote_workspace_root',e.target.value);setConnection(old=>old?{...old,workspace:undefined}:null);}}/></label>
      <p>{temporary?'当前会话可用，失效后需重新认证':'已验证新的后台连接'} · {connection.python?'基础 Python 已发现':'基础 Python 待配置，部分任务查询和传输暂不可用'}。后处理依赖可在首次分析时检查。</p>
      <details open={connection.schedulers?.length!==1||undefined}><DisclosureLabel>调度器与运行方式 · {form.scheduler.toUpperCase()}</DisclosureLabel>
      <div className="submit-grid"><label>执行方式<select value={form.scheduler==='custom'?form.command_mode:form.scheduler} onChange={e=>{
        const value=e.target.value;
        setForm(value==='direct'||value==='opaque'?{...form,scheduler:'custom',command_mode:value,runtime_source:'script'}:{...form,scheduler:value});
      }}><option value="pbs">PBS / Torque</option><option value="slurm">Slurm</option><option value="direct">无调度器 · 直接运行</option><option value="opaque">其它 · 自定义命令</option></select></label>
        {form.scheduler!=='custom'&&<label>默认提交方式<select value={form.resource_policy} onChange={e=>field('resource_policy',e.target.value)}><option value="scheduler_queue">交给调度器排队</option><option value="wait_idle">等待节点空闲后提交</option></select></label>}
        {form.scheduler!=='custom'&&<label>运行方式<select value={form.runtime_source} onChange={e=>field('runtime_source',e.target.value)}><option value="script">导入可用任务脚本（推荐）</option><option value="registered">高级：填写程序和环境路径</option></select></label>}
        {form.scheduler!=='custom'&&<label>{form.scheduler==='pbs'?'队列':'分区'}{form.runtime_source==='script'?'（可由脚本填写）':''}<input value={form.queue} onChange={e=>field('queue',e.target.value)}/></label>}
        </div></details>
      <p>填写你有读写权限的 Linux 绝对目录，不限制目录名。项目也可另外指定绝对目录；已有任务保持原路径。</p>
      <details open={form.runtime_source==='registered'||undefined}><DisclosureLabel>高级路径与服务器 Python</DisclosureLabel>
        <p>连接测试会发现服务器已有 Python 3.8+，供软件查询与传输使用；这与任务脚本中的计算环境分别配置。</p>
        <label className="workbench-field-line"><span className="field-line-name">服务器已有 Python 绝对路径</span><input value={form.python} onChange={e=>field('python',e.target.value)} placeholder="自动发现；找不到时填写"/></label>
        {form.runtime_source==='registered'&&([['vasp_executable','VASP 常规程序绝对路径'],['ncl_executable','VASP SOC 程序绝对路径（可选）'],...(form.scheduler==='pbs'?[['mpi_executable','MPI 启动器绝对路径'],['environment_script','环境脚本绝对路径']]:[['module','module/version']])] as [keyof typeof initial,string][]).map(([key,label])=><label className="workbench-field-line" key={key}><span className="field-line-name">{label}</span><input value={form[key]} onChange={e=>field(key,e.target.value)}/></label>)}
      </details>
      <p>下一步确认新项目的默认计算目录。连接测试不会提交任务。</p>
      <button className="button primary" disabled={!form.alias} onClick={()=>void run('register')}>保存并确认默认目录</button></>}
    </fieldset>

    {offerReauth&&aliases.includes(form.alias)&&!busy&&!assistant.waiting&&<div className="ssh-session">
      <p>学校要求每次输入动态码？可单独验证临时会话，失效后需重新认证。</p>
      <button type="button" className="button" onClick={()=>start({reauth:form.alias})}>在终端临时登录</button>
      <button type="button" className="text-button" onClick={()=>void run('session')}>检查当前会话</button>
    </div>}
  </section>;
}
