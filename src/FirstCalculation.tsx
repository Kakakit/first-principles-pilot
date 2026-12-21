import {statusLabel} from './statusLabels';
import {createContext,useContext,useEffect,useState} from 'react';
import {createPortal} from 'react-dom';
import {LocateFixed,X} from 'lucide-react';
import './first-calculation.css';

type Guide={panel:boolean;slot:HTMLDivElement|null;exit:()=>void;configure:()=>void};
export const FirstCalculation=createContext<Guide|null>(null);

type HintProps={step:number;title:string;text:string;target?:string;action?:string;go?:()=>void;back?:()=>void};
function locate(selector:string){
 const field=document.querySelector<HTMLElement>(selector);
 if(!field)return;
 for(let parent=field.parentElement;parent;parent=parent.parentElement){
  if(parent instanceof HTMLDetailsElement)parent.open=true;
 }
 field.scrollIntoView({block:'center',inline:'nearest'});
 if(field.matches('button,input,textarea,select,summary'))field.focus({preventScroll:true});
}
export function Hint({step,title,text,target,action,go,back}:HintProps){
 const guide=useContext(FirstCalculation);
 useEffect(()=>{
  const root=guide?.slot?.parentElement;
  if(!root||!target)return;
  const selector=target;
  // The structure page and the configuration footer can mount after this hint.
  let el:HTMLElement|null=null;
  const observer=new MutationObserver(mark);
  function mark(){
   el=document.querySelector<HTMLElement>(selector);
   if(el){el.classList.add('first-target');observer.disconnect();}
  }
  observer.observe(root,{childList:true,subtree:true});
  mark();
  return ()=>{observer.disconnect();el?.classList.remove('first-target');};
 },[target,guide?.slot,step,title]);
 if(!guide?.slot)return null;
 return createPortal(<aside className="first-guide" aria-label="首次计算引导">
  <span className="first-count">首次计算 · {step}/8</span>
  <div aria-live="polite"><strong>{title}</strong><span>{text}</span></div>
  {back&&<button className="text-button" onClick={back}>上一步</button>}
  {target&&<button className="text-button" onClick={()=>locate(target)}><LocateFixed size={14}/>定位</button>}
  {go&&<button className="button primary" onClick={go}>{action}</button>}
  <button className="icon-btn" aria-label="退出首次计算引导" title="退出引导，已保存的内容保留" onClick={guide.exit}><X size={16}/></button>
 </aside>,guide.slot);
}

export function ConfigurationGuide({potcar,reason,report,blocked,reviewed,frozen,ready}:{
 potcar:boolean;reason:boolean;report:boolean;blocked:boolean;reviewed:boolean;frozen:boolean;ready:boolean;
}){
 const [part,setPart]=useState(0);
 const preview='[data-action-field="input.preview"]';
 if(frozen)return <Hint step={6} title="使用刚冻结的版本" text="点击「用此版本准备运行」，进入运行与监控。此时还没有提交任务。" target="[data-first=use-input]"/>;
 if(blocked)return <Hint step={5} title="修正审查问题" text="点击底部「查看 … 个问题」，按提示定位并修改，再审查一次。" target={preview}/>;
 if(!report&&part===0)return <Hint step={4} title="核对静态自洽参数" text="点击参数搜索框，输入 XC_FUNCTIONAL 或 ENCUT，按回车定位。核对泛函、截断能和磁性设置。" target='[aria-label="搜索已支持参数"]' action="去看 k 点与赝势" go={()=>{setPart(1);locate('[data-config-section="k 点与赝势"]');}}/>;
 if(!report&&part===1)return <Hint step={4} title="设置 k 点网格" text="在「k 点与赝势」核对采样方式、网格和中心，再选择赝势。" target='[data-config-section="k 点与赝势"]' back={()=>{setPart(0);locate('[aria-label="搜索已支持参数"]');}} action="去选赝势" go={()=>{setPart(2);locate('[data-action-field="input.potcar"]');}}/>;
 if(!report&&!potcar)return <Hint step={4} title="按元素选择 POTCAR" text="先在电子设置选好泛函，再核对元素版本，点击「按所选版本生成并应用 POTCAR」。也可展开手动导入。" target='[data-action-field="input.potcar"]' back={()=>setPart(1)}/>;
 if(!reason)return <Hint step={5} title="填写计算理由" text="在「最终输入」填写本次选择或修改的理由，例如本次计算目的和参数依据。" target='[data-action-field="input.reason"]' back={!report?()=>setPart(1):undefined}/>;
 if(!report)return <Hint step={5} title="审查输入" text="核对已应用的赝势，点击底部「审查输入」，查看生成的文件与提示。" target={preview} back={()=>setPart(1)}/>;
 if(!ready)return <Hint step={5} title="核对输入来源" text="当前输入还有依赖项。请检查结构来源和文件提示，首次静态自洽应使用新计算所需的完整输入。" target={preview}/>;
 if(!reviewed)return <Hint step={5} title="逐项检查文件" text="展开预览核对 INCAR、POSCAR、KPOINTS 和赝势映射。确认无误后勾选「我已核对」。" target='[data-action-field="input.review"]'/>;
 return <Hint step={5} title="冻结输入版本" text="点击底部「冻结已审查输入」保存这个版本。修改参数后需要重新审查。" target={preview}/>;
}

export function RunGuide({open,input,alias,node,probe,busy,confirmation,record,uncertain,missingScript,historyError,custom,hasNodes}:{
 open:boolean;input:boolean;custom:boolean;hasNodes:boolean;missingScript:boolean;historyError:boolean;alias?:string;node:string;probe:boolean;busy:boolean;confirmation:boolean;
 record?:{state:string;job_id?:string};uncertain:boolean;
}){
 const guide=useContext(FirstCalculation);
 const [resources,setResources]=useState(false);
 if(!guide)return null;
 if(confirmation)return <Hint step={8} title="核对最终提交内容" text="检查输入版本、主机、资源、目录和脚本。确认无误后再点击弹窗底部的提交按钮。"/>;
 if(busy)return <Hint step={7} title="正在处理" text="请等待本次操作返回，不要重复点击。"/>;
 if(uncertain&&(!record||record.state==='PREPARED'))return <Hint step={8} title="先核对提交回执" text="请刷新记录并核对服务器回执，确认提交结果前请勿重复提交。"/>;
 if(record?.state==='UNKNOWN')return <Hint step={8} title="先核查原任务" text="提交结果尚未确认。点击「刷新任务状态」核查原作业，请勿重复提交。"/>;
 if(historyError)return <Hint step={8} title="先读取运行记录" text="运行记录读取失败。请查看页面提示并重试读取，核实是否已有任务。"/>;
 if(record&&record.state!=='PREPARED')return <Hint step={8} title="查看运行记录" text={(record.job_id?'作业号 '+record.job_id+' · ':'')+'当前状态 '+statusLabel(record.state)+'。在「运行与监控」查看进度和日志。'} action="结束引导" go={guide.exit}/>;
 if(!open)return <Hint step={6} title="打开任务准备区" text="展开「准备新任务」，核对本次使用的冻结版本。" target=".task-preparation > summary"/>;
 if(!input)return <Hint step={6} title="选择冻结输入" text="在「输入版本」选择刚才的版本。没有可选版本时，返回计算配置审查并冻结。" target="[data-first=bundle]" action="返回配置" go={guide.configure}/>;
 if(custom)return <Hint step={7} title="核对命令与运行环境" text="确认冻结版本、服务器与自定义命令后，点击「准备提交」审阅脚本。" target="[data-first=prepare]"/>;
 if(missingScript)return <Hint step={6} title="选择任务脚本" text="在「服务器与脚本」选择对应的任务脚本。如果列表为空，先去全局设置导入。" target=".script-picker select"/>;
 if(!resources||!alias)return <Hint step={6} title="核对输入、服务器和脚本" text="检查冻结版本，选择分支服务器和运行脚本，核对作业名称、队列或分区、运行时间。" target='[aria-label="服务器与脚本"]' action={alias?'去选资源':undefined} go={alias?()=>{setResources(true);locate('[aria-label="服务器与资源"]');}:undefined}/>;
 if(!node)return <Hint step={7} title="选择计算节点" text="点击「检测节点」，从「已检测节点」选择，也可以手动填写本次计算节点。核对 CPU 和 GPU 请求。" target={hasNodes?'[aria-label="已检测节点"]':probe?'[data-action-field="run.node"]':'[data-first=probe]'} back={()=>setResources(false)}/>;
 return <Hint step={7} title="准备提交" text="核对本次节点、核数和提交方式，点击「准备提交」查看最终脚本。此步不会提交。" target="[data-first=prepare]" back={()=>setResources(false)}/>;
}
