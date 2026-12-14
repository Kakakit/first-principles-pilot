import {useCallback,useId,useImperativeHandle,useEffect,useLayoutEffect,useRef,useState} from 'react';
import InputPreviewDivider from './InputPreviewDivider';
import {useIssueField} from './useActionCheck';
import type {ReactNode} from 'react';

// Include the sticky layout toolbar when positioning a module under the section index.
function sectionInset(panel:HTMLElement){
 const toolbar=panel.querySelector<HTMLElement>('.module-layout-editor>header');
 return toolbar&&getComputedStyle(toolbar).position==='sticky'?toolbar.offsetHeight:0;
}

type Props={
 part?:string;
 hasFiles?:boolean;
 baseline?:boolean;
 onHistory:()=>void;
 layoutRef?:React.Ref<()=>void>;
 children:(footer:HTMLDivElement|null,preview:HTMLDivElement|null,showPreview:()=>void,editor:{open:boolean;close:()=>void})=>ReactNode;
};
export default function ConfigurationPage({part,children,onHistory,layoutRef,hasFiles=true,baseline=false}:Props){
 const [editing,setEditing]=useState(false);
 const savedScroll=useRef(0);
 const body=useRef<HTMLDivElement>(null);
 useImperativeHandle(layoutRef,()=>()=>{
  if(!editing)savedScroll.current=body.current?.scrollTop||0;
  setEditing(true);
  body.current?.scrollTo({top:0});
 },[editing]);
 const closeEditor=()=>{
  setEditing(false);
  requestAnimationFrame(()=>body.current?.scrollTo({top:savedScroll.current}));
 };
 const previewId=useId();
 const [preview,setPreview]=useState<HTMLDivElement|null>(null);
 const split=useRef<HTMLDivElement>(null);
 const [compact,setCompact]=useState(false);
 const [visible,setVisible]=useState({narrow:false,wide:true});
 const mode=compact?'narrow':'wide';
 const showFiles=hasFiles&&!editing&&visible[mode];
 const setShowFiles=(open:boolean)=>setVisible(old=>({...old,[mode]:open}));
 useLayoutEffect(()=>{
  const pane=split.current!;
  const measure=()=>setCompact(pane.clientWidth<=840);
  measure();
  const observer=new ResizeObserver(measure);
  observer.observe(pane);
  return ()=>observer.disconnect();
 },[]);
 useIssueField(field=>{if(['parameter.incar','input.constraints','input.poscar','input.kpoints-edit'].includes(field))setShowFiles(true);});
 const [footer,setFooter]=useState<HTMLDivElement|null>(null);
 const [sections,setSections]=useState<string[]>([]);
 const [active,setActive]=useState('');
 const jump=useCallback((label:string,smooth:boolean)=>{
  const panel=body.current;
  const section=Array.from(panel?.querySelectorAll<HTMLElement>('[data-config-section]')||[]).find(el=>el.dataset.configSection===label);
  if(panel&&section)panel.scrollTo({top:panel.scrollTop+section.getBoundingClientRect().top-panel.getBoundingClientRect().top-sectionInset(panel)-8,
   behavior:smooth&&!matchMedia('(prefers-reduced-motion: reduce)').matches?'smooth':'instant'});
 },[]);
 useLayoutEffect(()=>{
  const panel=body.current!;
  let anchors:HTMLElement[]=[];
  const update=()=>{
   const top=panel.getBoundingClientRect().top+sectionInset(panel)+12;
   const visible=anchors.filter(el=>el.getBoundingClientRect().top<=top);
   const last=panel.scrollTop>0&&panel.scrollTop+panel.clientHeight>=panel.scrollHeight-2;
   setActive((last?anchors.at(-1):visible.at(-1)||anchors[0])?.dataset.configSection||'');
  };
  const refresh=()=>{
   anchors=Array.from(panel.querySelectorAll<HTMLElement>(editing?'.module-layout-editor [data-config-section]':'[data-config-section]'));
   const labels=anchors.map(el=>el.dataset.configSection!);
   setSections(old=>old.join('|')===labels.join('|')?old:labels);
   update();
  };
  refresh();
  const observer=new MutationObserver(refresh);
  observer.observe(panel,{childList:true,subtree:true});
  panel.addEventListener('scroll',update,{passive:true});
  return ()=>{observer.disconnect();panel.removeEventListener('scroll',update);};
 },[editing]);
 useEffect(()=>{
  if(part==='source'){
   const frame=requestAnimationFrame(()=>body.current?.querySelector<HTMLElement>('[data-action-field="input.source"]')?.scrollIntoView({block:'start'}));
   return ()=>cancelAnimationFrame(frame);
  }
  const label=part==='files'?'k 点与赝势':'';
  if(part==='physics')body.current?.scrollTo({top:0});
  if(label){const frame=requestAnimationFrame(()=>jump(label,false));return ()=>cancelAnimationFrame(frame);}
 },[part,jump]);
 const nav=useRef<HTMLElement>(null);
 const [overflow,setOverflow]=useState(false);
 useLayoutEffect(()=>{
  const bar=nav.current!;
  const measure=()=>{
   const more=bar.nextElementSibling;
   const available=bar.clientWidth+(more?more.getBoundingClientRect().width+parseFloat(getComputedStyle(bar.parentElement!).columnGap):0);
   setOverflow(bar.scrollWidth>available);
  };
  const observer=new ResizeObserver(measure);
  observer.observe(bar);
  for(const button of bar.children)observer.observe(button);
  measure();
  return ()=>observer.disconnect();
 },[sections]);
 useEffect(()=>{
  const bar=nav.current,button=bar?.querySelector<HTMLElement>('[aria-current]');
  if(!bar||!button)return;
  const rect=button.getBoundingClientRect(),bounds=bar.getBoundingClientRect();
  if(rect.left<bounds.left)bar.scrollLeft+=rect.left-bounds.left;
  if(rect.right>bounds.right)bar.scrollLeft+=rect.right-bounds.right;
 },[active,overflow,sections]);
 return <div className="vasp-configuration">
  <div className="configuration-index">
   {hasFiles&&!editing&&<button type="button" className="file-pane-toggle" aria-expanded={showFiles} aria-controls={previewId} onClick={()=>setShowFiles(!showFiles)}>输入文件</button>}
   <nav ref={nav} className="configuration-parts" aria-label="计算配置区域">{sections.map(label=><button key={label} type="button" className={active===label?'active':''} aria-current={active===label?'location':undefined} onClick={()=>jump(label,true)}>{label}</button>)}</nav>
   {overflow&&<select aria-label="跳转参数模块" value="" onChange={e=>jump(e.target.value,true)}>
    <option disabled value="">更多</option>
    {sections.map(label=><option key={label}>{label}</option>)}
   </select>}
  </div>
  <div ref={split} className="configuration-split">
  <div ref={body} data-navigation-scroll className="configuration-section">{children(footer,preview,()=>setShowFiles(true),{open:editing,close:closeEditor})}</div>
  {showFiles&&<InputPreviewDivider controls={previewId}/>}
  <div id={previewId} ref={setPreview} hidden={!showFiles} className="configuration-file-pane">
   {baseline&&<p className="baseline-note">基础输入 · 各项迭代值请在预览中核对</p>}
  </div></div>
  <div ref={setFooter} hidden={editing} className="configuration-review-bar"><button className="text-button" type="button" onClick={onHistory}>运行审阅与历史</button></div>
 </div>;
}
