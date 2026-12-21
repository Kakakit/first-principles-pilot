// Keep native details/summary navigation. Only browsers without intrinsic-size
// transitions need a measured animation for an explicit user toggle.
export function installDisclosureMotion(root:HTMLElement){
 if(CSS.supports('selector(details::details-content)')&&CSS.supports('interpolate-size:allow-keywords'))return;
 if(!Element.prototype.animate)return;
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');
 const active=new WeakMap<HTMLDetailsElement,{animation:Animation;opening:boolean}>();
 root.addEventListener('click',event=>{
  if(event.defaultPrevented||reduced.matches||!(event.target instanceof Element))return;
  if(event.target.closest('a,button,input,textarea,select,[contenteditable=true]'))return;
  const heading=event.target.closest('summary'),panel=heading?.parentElement;
  if(!heading||!(panel instanceof HTMLDetailsElement)||!panel.closest('.green-workbench')||
     panel.matches('.project-menu,.recent-visits,.workflow-templates,.configuration-presets'))return;
  event.preventDefault();
  const prior=active.get(panel),opening=prior?!prior.opening:!panel.open;
  const start=panel.getBoundingClientRect().height;
  prior?.animation.cancel();
  if(opening)panel.open=true;
  const style=getComputedStyle(panel);
  const border=parseFloat(style.borderTopWidth)+parseFloat(style.borderBottomWidth);
  const end=opening?panel.getBoundingClientRect().height:heading.offsetHeight+border;
  const animation=panel.animate([{height:start+'px',overflow:'clip'},{height:end+'px',overflow:'clip'}],
    {duration:180,easing:'cubic-bezier(.2,.7,.2,1)'});
  active.set(panel,{animation,opening});
  animation.onfinish=()=>{
   if(active.get(panel)?.animation!==animation)return;
   active.delete(panel);
   if(!opening)panel.open=false;
  };
 });
}
