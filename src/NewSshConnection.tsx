import {useState} from 'react';
import {KeyRound} from 'lucide-react';

const emptyHost={host:'',user:'',port:'22'};
type Host=typeof emptyHost;
function address(value:Host){return {host:value.host.trim(),user:value.user.trim(),port:value.port.trim()};}
function validPort(port:string){return /^\d{1,5}$/.test(port)&&+port>0&&+port<=65535;}
function valid(value:Host){return !!value.host&&!!value.user&&validPort(value.port);}
function Address({value,onChange}:{value:Host;onChange:(value:Host)=>void}){
 return <div className="ssh-address">{(['host','user','port'] as const).map(key=><label key={key}>{{host:'服务器地址',user:'登录用户名',port:'SSH 端口'}[key]}
  <input required value={value[key]} autoCapitalize="none" spellCheck={false} inputMode={key==='port'?'numeric':'text'}
   placeholder={{host:'IP 或主机名',user:'服务器账号',port:'22'}[key]} onChange={e=>onChange({...value,[key]:e.target.value})}/></label>)}</div>;
}
type Props={aliases:string[];onStart:(data:object)=>void;onVerify:(alias:string)=>void;onEdit:()=>void};
export default function NewSshConnection({aliases,onStart,onVerify,onEdit}:Props){
 const [target,setTarget]=useState(emptyHost),[jump,setJump]=useState(emptyHost),[via,setVia]=useState(false);
 const [jumpAlias,setJumpAlias]=useState(''),[name,setName]=useState(''),[attempted,setAttempted]=useState(false);
 const server=address(target),gateway=address(jump);
 const suggested=server.host?'fp-'+server.host.replace(/[^A-Za-z0-9.-]/g,'-').slice(0,48):'';
 const alias=name.trim()||suggested;
 const complete=valid(server)&&(!via||jumpAlias||valid(gateway));
 return <div className="ssh-new" onChange={()=>{setAttempted(false);onEdit();}}>
  <Address value={target} onChange={setTarget}/>
  <label className="ssh-name">连接名称（可选）<input placeholder={suggested||'根据服务器地址自动生成'} value={name} maxLength={52} onChange={e=>setName(e.target.value)}/></label>
  <label className="ssh-via"><input type="checkbox" checked={via} onChange={e=>setVia(e.target.checked)}/>需要经过跳板机</label>
  {via&&<fieldset><legend>跳板机</legend>{aliases.length>0&&<label>连接<select value={jumpAlias} onChange={e=>setJumpAlias(e.target.value)}><option value="">填写跳板机地址</option>{aliases.map(a=><option key={a}>{a}</option>)}</select></label>}{!jumpAlias&&<Address value={jump} onChange={setJump}/>}</fieldset>}
  <div className="ssh-guide"><strong><KeyRound size={17} aria-hidden/>在这台电脑记住登录</strong>
   <ol><li>打开助手，在系统终端核对地址，输入 1 并回车。</li>
    <li>首次连接时向管理员核对指纹，匹配后输入 yes，再输入服务器密码。输入时屏幕不会显示字符。</li>
    <li>助手自动登记公钥并验证免密连接，通过后在这里确认计算目录。</li></ol>
   <small>不保存服务器密码。选 1 或 3 生成的私钥不另设口令，请仅在个人电脑上使用。需要口令保护选 2，学校门户登记选 3。</small>
  </div>
  {(!validPort(server.port)||via&&!jumpAlias&&!validPort(gateway.port))&&<p role="alert">端口须为 1 到 65535 的整数。</p>}
  <div className="button-row">
   <button type="button" className="button primary" disabled={!complete} onClick={()=>{setAttempted(true);onStart({alias,target:server,...(via?{jump:jumpAlias||gateway}:{})});}}>{attempted?'重新打开免密助手':'打开免密登录助手'}</button>
   {attempted&&<button type="button" className="button" onClick={()=>onVerify(alias)}>已完成登记，重新验证</button>}
  </div>
 </div>;
}
