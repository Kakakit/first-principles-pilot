import {Ban,ChevronRight,CircleAlert,CircleCheck,CircleDashed,CirclePause,CircleX,Clock3,FileCheck2,LoaderCircle,TriangleAlert,Square} from 'lucide-react';
import {statusLabel} from './statusLabels';
import './canvas-status.css';

const icons={running:LoaderCircle,done:CircleCheck,failed:CircleX,waiting:Clock3,paused:CirclePause,
  check:TriangleAlert,draft:CircleDashed,ready:FileCheck2,cancelled:Ban,ended:Square,unavailable:CircleAlert};
const tones:Record<string,keyof typeof icons>={
 RUNNING:'running',COMMAND_RUNNING:'running',DISPATCHING:'running',EXITING:'running',ACTIVE:'running',
 COMPLETED:'done',DONE:'done',COMPLETE:'ended',COMMAND_EXITED:'ended',FAILED:'failed',
 QUEUED:'waiting',SUBMITTED:'waiting',PENDING:'waiting',RECOVERY_PENDING:'waiting',
 HELD:'paused',PAUSED:'paused',UNKNOWN:'check',BLOCKED:'check',CANCELLED:'cancelled',
 NOT_APPLICABLE:'cancelled',FROZEN:'ready',PREPARED:'ready',UNREADABLE:'unavailable'
};
const captions:Record<string,string>={DRAFT:'未提交',LOADING:'读取中',UNREADABLE:'状态暂不可读',NOT_APPLICABLE:'不适用',UNKNOWN:'待核查'};
type Props={state:string;label?:string;onOpen?:()=>void;compact?:boolean;title?:string};
export default function CanvasStatus({state,label,onOpen,compact,title}:Props){
 const tone=tones[state]??'draft',Icon=icons[tone];
 const text=label??captions[state]??statusLabel(state);
 const content=<><Icon size={compact?15:16} strokeWidth={2.25} aria-hidden="true"/>{!compact&&text}{onOpen&&!compact&&<ChevronRight size={13} aria-hidden="true"/>}</>;
 const props={'data-tone':tone,className:'canvas-status'+(compact?' compact':''),title:title||text,'aria-label':compact?title||text:undefined};
 return onOpen?<button {...props} type="button" className={props.className+' nodrag nopan'} onClick={event=>{event.stopPropagation();onOpen();}}>{content}</button>
  :<span {...props} role={compact?'img':undefined}>{content}</span>;
}
