import {validateManualGroups,groupBonds,reciprocalMeans,distanceMeans,groupCsv} from './groups.js';
import * as echarts from 'echarts/core';
import {ScatterChart,HeatmapChart,LineChart,CustomChart} from 'echarts/charts';
import {GridComponent,TooltipComponent,LegendComponent,DataZoomComponent,TitleComponent,VisualMapComponent} from 'echarts/components';
import {CanvasRenderer} from 'echarts/renderers';
import {bonds,selectBonds,selectJ,orderRows,orbitalRows,sumOrbitals,csv,shells,validateFilters} from './model.js';
echarts.use([ScatterChart,HeatmapChart,LineChart,CustomChart,GridComponent,TooltipComponent,LegendComponent,DataZoomComponent,TitleComponent,VisualMapComponent,CanvasRenderer]);
const $=id=>document.getElementById(id),protocol='fpilot.extension-view.v1';
const waiting=new Map();let sequence=0;
window.addEventListener('message',event=>{if(event.source!==window.parent||event.data?.protocol!==protocol||event.data.kind!=='response')return;const pending=waiting.get(event.data.id);if(!pending)return;waiting.delete(event.data.id);event.data.error?pending.reject(Error(event.data.error)):pending.resolve(event.data.value);});
async function bridge(kind,payload={}){
 if(window.parent===window){if(kind==='read-file')return fetch(payload.path).then(r=>{if(!r.ok)throw Error('数据文件读取失败');return r.json();});if(kind==='read-state')return {revision:0,value:{}};if(kind==='save-state')throw Error('请在工作台内保存手动分组');}
 const id=String(++sequence);return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{waiting.delete(id);reject(Error('展示通信超时，请重试'));},20000);waiting.set(id,{resolve:value=>{clearTimeout(timer);resolve(value);},reject:e=>{clearTimeout(timer);reject(e);}});window.parent.postMessage({protocol,kind,id,...payload},'*');});
}
const element=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
const num=value=>Number.isFinite(value)?Number(value.toPrecision(7)).toString():'—';
const download=(name,content,type,encoding='text')=>{if(window.parent!==window){void bridge('download',{name,content,media_type:type,encoding}).then(()=>message('已发起下载：'+name)).catch(error);return;}const blob=encoding==='base64'?Uint8Array.from(atob(content),c=>c.charCodeAt(0)):content;const url=URL.createObjectURL(new Blob([blob],{type}));const a=element('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),5000);};
const error=e=>{$('error').hidden=false;$('error').textContent=e.message||String(e);};
const atomLabel=(index)=>{const a=meta.atoms.find(a=>a.index===index);return (a?.symbol||'?')+' · 原子 '+index;};
let savedBase={},saveQueue=Promise.resolve(),manualGroups=new Map();
const selectedWf=new Set();
let meta,all=[],map=new Map(),tableRows=[],plotRows=[],page=0,sort='absJ',direction='desc',selected=null,epoch=0,layout='single',selectedShell=null,activeMatrix=[],heat;
const f={pairs:[],mode:'total',atomI:'',atomJ:'',rMin:'',rMax:'9',jMin:'',jMax:'',Rx:'',Ry:'',Rz:'',oi:[],oj:[],gi:'',gj:''};
let chartGroups=[],comparison=false,graphNames={},legendVisible={},displayedKeys=[];
const seriesColors={total:'hsl(215, 30%, 20%)',tt:'hsl(205, 75%, 42%)',te:'hsl(30, 85%, 45%)',et:'hsl(150, 50%, 35%)',ee:'hsl(275, 50%, 48%)',unknown:'hsl(215, 12%, 55%)'};
const cache=new Map(),colors=['#147c96','#ce6744','#7456a6','#368354','#ba841c','#4678bb'];
const pairCaption=name=>name.replace('–',' ↔ '),chart=echarts.init($('chart'));
new ResizeObserver(()=>{chart.resize();heat?.resize();}).observe(document.body);
new ResizeObserver(()=>{if(window.parent!==window)window.parent.postMessage({protocol,kind:'resize',height:document.documentElement.scrollHeight},'*');}).observe(document.body);
function message(text){$('message').textContent=text;}
async function part(path){if(!cache.has(path))cache.set(path,bridge('read-file',{path}).catch(e=>{cache.delete(path);throw e;}));return cache.get(path);}
function saveView(changes){
 const next=saveQueue.then(async()=>{const value={...savedBase,...changes};const state=await bridge('save-state',{value});savedBase=value;return state;});
 saveQueue=next.catch(()=>{});return next;
}
function field(label,key,options){
 const l=element('label',label),input=options?element('select'):element('input');
 if(options)for(const [value,title] of options){const opt=element('option',title);opt.value=value;input.append(opt);}
 else{input.type='number';input.step='any';input.placeholder='不限';}
 input.value=f[key];input.dataset.filter=key;input.setAttribute('aria-label',label);
 const change=()=>{f[key]=input.value;selectedShell=null;page=0;if(['mode','atomI','atomJ'].includes(key))orbitalControls();void update().catch(error);};
 input.addEventListener('change',change);if(!options)input.addEventListener('input',change);
 l.append(input);$('filters').append(l);return l;
}
function controls(){
 $('pairs').replaceChildren();$('filters').replaceChildren();$('quantity-controls').replaceChildren();
 for(const [name,count] of Object.entries(meta.element_pairs).sort(([a],[b])=>a.localeCompare(b))){
  const button=element('button',pairCaption(name)+' · '+count+' 条');button.dataset.pair=name;button.setAttribute('aria-pressed',String(f.pairs.includes(name)));
  button.onclick=()=>{f.pairs=comparison?(f.pairs.includes(name)?f.pairs.filter(p=>p!==name):[...f.pairs,name]):[name];selectedShell=null;selected=null;page=0;$('detail').hidden=true;controls();void update().catch(error);};$('pairs').append(button);
 }
 $('quantity-controls').append(field('显示内容','mode',[...(meta.orbital_count?[['manual','总 J ＋ 手动 WF 组'],['orbital','高级：所选单轨道贡献']]:[]),['total','仅总 Jᵢⱼ']]),field('最大距离 d < / Å','rMax'));
 const atoms=[['','全部原子'],...meta.atoms.map(a=>[String(a.index),atomLabel(a.index)])];
 field('原子 i（原始方向）','atomI',atoms);field('原子 j（原始方向）','atomJ',atoms);
 field('距离下界 d ≥ / Å','rMin');field('总 J 下界 ≥ / meV','jMin');field('总 J 上界 ≤ / meV','jMax');
 for(const [index,key] of ['Rx','Ry','Rz'].entries())field(key+'（原始晶格整数）',key,[['','不限'],...[...new Set(all.map(r=>r.R[index]))].sort((a,b)=>a-b).map(v=>[String(v),String(v)])]);
 orbitalControls();
}
function orbitalName(atom,oi){
 const row=map.get(atom+':'+oi);
 return [row?.group,row?.wannier_index?'WF '+row.wannier_index:'','orb_'+oi].filter(Boolean).join(' · ');
}
function indexOrbitals(){
 map=new Map(manualGroups);
 for(const row of meta.basis_rows||[]){
  const key=row.atom_index+':'+row.orbital_index;
  map.set(key,{...row,...manualGroups.get(key),source:'assigned_basis.txt'});
 }
}
function orbitalControls(){
 const host=$('orbital-controls');host.replaceChildren();
 if(!meta.orbital_count){host.append(element('p','本次没有轨道分解产物，可继续查看总 J。'));return;}
 host.append(element('p','以下选择只影响“高级：所选单轨道贡献”模式；总 J 与手动轨道组图使用完整矩阵。'));
 const grid=element('div');grid.className='orbital-fields';
 for(const end of ['i','j']){
  const fs=element('fieldset');fs.append(element('legend','原子 '+end+' 的轨道'));
  const active=meta.atoms.filter(a=>!f[end==='i'?'atomI':'atomJ']||a.index===Number(f[end==='i'?'atomI':'atomJ'])),maximum=Math.max(0,...active.map(a=>a.orbitals));
  const allButton=element('button','全选'),noneButton=element('button','清空');
  allButton.onclick=()=>{f['o'+end]=Array.from({length:maximum},(_,i)=>i+1);orbitalControls();void update().catch(error);};noneButton.onclick=()=>{f['o'+end]=[];orbitalControls();void update().catch(error);};fs.append(allButton,noneButton);
  for(let oi=1;oi<=maximum;oi++){
   const label=element('label'),check=element('input');check.type='checkbox';check.checked=f['o'+end].includes(oi);check.setAttribute('aria-label','轨道 '+end+' '+oi);
   check.addEventListener('change',()=>{f['o'+end]=check.checked?[...f['o'+end],oi]:f['o'+end].filter(v=>v!==oi);selectedShell=null;page=0;void update().catch(error);if(selected!==null)void showBond(selected).catch(error);});
   label.append(check,element('span','orb_'+oi));fs.append(label);
  }
  const groups=[...new Set([...manualGroups.values()].map(r=>r.group).filter(Boolean))],label=element('label','手动分组'),select=element('select');select.setAttribute('aria-label','轨道分组 '+end);
  for(const group of ['',...groups]){const opt=element('option',group||'不限制分组');opt.value=group;select.append(opt);}select.value=f['g'+end];select.onchange=()=>{f['g'+end]=select.value;selectedShell=null;void update().catch(error);};label.append(select);fs.append(label);grid.append(fs);
 }
 host.append(grid);
}
async function orbitalData(pair){return (await Promise.all(meta.orbital_parts.filter(p=>p.pair===pair).map(p=>part(p.path)))).flat();}
async function update(){
 validateFilters(f);$('error').hidden=true;const ticket=++epoch;let base=selectJ(selectBonds(all,f),f),raw=base;
 let entries=[];if(f.mode!=='total'&&meta.orbital_count){
  message('正在整理所选元素对的完整轨道数据…');entries=(await Promise.all(meta.orbital_parts.filter(p=>f.pairs.includes(p.pair)).map(p=>part(p.path)))).flat();if(ticket!==epoch)return;
 }
 let grouped;
 if(f.mode==='orbital'){
  raw=orbitalRows(entries,base,f.oi,f.oj,map,f.gi,f.gj);const sums=new Map(sumOrbitals(raw).map(b=>[b.id,b]));grouped=base.filter(b=>sums.has(b.id)).map(b=>({...b,J:sums.get(b.id).J,values:{},matrixSum:null}));
 }else grouped=groupBonds(base,entries,manualGroups,meta.atoms,f.mode==='manual');
 const manual=f.mode==='manual',independent=reciprocalMeans(grouped,manual);chartGroups=distanceMeans(independent,Number($('shell-tolerance').value),manual);plotRows=base;
 if(selectedShell){const group=chartGroups.find(g=>g.pair===selectedShell.pair&&g.minR===selectedShell.minR&&g.maxR===selectedShell.maxR);if(group){const ids=new Set(group.memberIds);raw=raw.filter(r=>ids.has(r.id));}else selectedShell=null;}
 tableRows=orderRows(raw,sort,direction);renderShells(chartGroups);draw();table();
 $('empty').hidden=independent.length>0;$('current').textContent=f.pairs.map(pairCaption).join('、')+' · '+(f.rMin||'0')+' ≤ d < '+(f.rMax||'不限')+' Å'+(selectedShell?' · 明细已定位到所选距离组':'');
 const delta=chartGroups.map(g=>g.delta?Math.max(Math.abs(g.delta.min),Math.abs(g.delta.max)):null).filter(v=>v!==null),strong=grouped.length?grouped.reduce((a,b)=>Math.abs(a.J)>Math.abs(b.J)?a:b):null;
 $('stats').replaceChildren(...[['原始记录 / 独立连接',base.length+' / '+independent.length],['距离组',chartGroups.length],['最强 |J|',strong?num(Math.abs(strong.J))+' meV · '+num(strong.r)+' Å':'—'],['矩阵和 − 总 J',delta.length?(Math.max(...delta)<1e-10?'≈ 0 meV':num(Math.max(...delta))+' meV'):'未分组']].map(([title,value])=>{const card=element('div');card.className='stat';card.append(element('span',title),element('strong',value));return card;}));
 $('group-note').textContent=manual?(manualGroups.size?`手动分组已覆盖 ${manualGroups.size} 个 WF。任一端未分组的矩阵元素计入「未分组贡献」。`:'展开「手动 WF 分组」，勾选轨道并保存组名。'):meta.orbital_count?'点击原始交换明细查看分轨道矩阵。':'本次仅输出总 J。';
 message('先在当前筛选内平均互反项，再按距离组取平均；原始记录按 |J| 排序后分页。'+(f.mode==='orbital'?'高级单轨道模式使用所选矩阵元素和。':''));
 if(selected!==null&&!base.some(r=>r.id===selected)){$('detail').hidden=true;selected=null;}
}
function draw(){
 const names=f.pairs,facets=comparison,columns=facets?Math.max(1,Math.min(3,Math.floor(($('chart').clientWidth||800)/384))):1,rows=Math.max(1,Math.ceil(names.length/columns)),height=facets?rows*384:512;
 $('chart').style.height=height+'px';chart.resize();
 const seriesKeys=['total'];
 if(f.mode==='manual')seriesKeys.push(...[...new Set(chartGroups.flatMap(g=>Object.keys(g.series)))].filter(k=>k!=='total').sort());
 displayedKeys=seriesKeys;graphNames={total:'总 Jᵢⱼ'};
 if(f.mode==='manual')graphNames={total:'总 Jᵢⱼ',...Object.fromEntries(seriesKeys.slice(1).map(key=>[key,key==='unknown'?'未分组贡献':JSON.parse(key).map(name=>`「${name}」`).join(' → ')]))};
 if(f.mode==='orbital')graphNames.total='所选单轨道贡献';
 const ranges=chartGroups.flatMap(g=>seriesKeys.flatMap(k=>g.series[k]?[g.series[k].min,g.series[k].max]:[])),yMin=Math.min(0,...ranges),yMax=Math.max(0,...ranges),pad=Math.max((yMax-yMin)*.08,.001),xMax=f.rMax!==''?Number(f.rMax):Math.max(1,...chartGroups.map(g=>g.maxR))*1.03;
 const grid=[],xAxis=[],yAxis=[],title=[],series=[];
 for(let index=0;index<Math.max(1,names.length);index++){
  const col=index%columns,row=Math.floor(index/columns),width=100/columns,pair=names[index],data=chartGroups.map((g,gi)=>({...g,index:gi})).filter(g=>g.pair===pair);
  grid.push({left:(col*width+width*(facets ? .2 : .13))+'%',width:(width*(facets ? .72 : .81))+'%',top:row*(facets?384:512)+48,height:facets?256:352});
  xAxis.push({type:'value',gridIndex:index,min:0,max:xMax,name:'原子间距离 d / Å',nameLocation:'middle',nameGap:32});
  yAxis.push({type:'value',gridIndex:index,min:yMin-pad,max:yMax+pad,name:'J / meV',nameLocation:'middle',nameGap:facets?48:64,axisLabel:{formatter:v=>num(v)}});
  title.push({text:pairCaption(pair||'未选择元素对')+' · 距离组平均',left:(col*width+width*(facets ? .2 : .13))+'%',top:row*(facets?384:512)+8,textStyle:{fontSize:16,color:'hsl(215, 30%, 20%)'}});
  for(const [seriesIndex,key] of seriesKeys.entries()){const color=seriesColors[key]||colors[(seriesIndex-1)%colors.length],name=graphNames[key];
   series.push({id:pair+':'+key,name,type:'line',smooth:false,connectNulls:false,xAxisIndex:index,yAxisIndex:index,symbol:'circle',symbolSize:8,lineStyle:{width:key==='total'?3:2,color},itemStyle:{color},data:data.map(g=>[g.r,g.series[key]?.mean??null,g.index])});
   series.push({id:pair+':'+key+':range',name,type:'custom',silent:true,xAxisIndex:index,yAxisIndex:index,tooltip:{show:false},renderItem:(_p,api)=>{const a=api.coord([api.value(0),api.value(1)]),b=api.coord([api.value(0),api.value(2)]);return {type:'group',children:[{type:'line',shape:{x1:a[0],y1:a[1],x2:b[0],y2:b[1]},style:{stroke:color,lineWidth:1,opacity:.5}},...[-1,1].map((_,j)=>({type:'line',shape:{x1:a[0]-4,y1:j?a[1]:b[1],x2:a[0]+4,y2:j?a[1]:b[1]},style:{stroke:color,lineWidth:1,opacity:.5}}))]};},encode:{x:0,y:[1,2]},data:data.filter(g=>g.series[key]).map(g=>[g.r,g.series[key].min,g.series[key].max,g.index])});
  }
 }
 chart.setOption({animation:false,title,grid,xAxis,yAxis,legend:{type:'scroll',bottom:0,data:seriesKeys.map(k=>graphNames[k]),selected:Object.fromEntries(seriesKeys.map(k=>[graphNames[k],legendVisible[k]!==false]))},tooltip:{trigger:'item',formatter:p=>{const g=chartGroups[p.data[2]],box=element('div');box.style.whiteSpace='pre-line';if(!g)return '';box.textContent=pairCaption(g.pair)+'\nd='+num(g.r)+' Å · '+g.connectionCount+' 个独立连接 / '+g.sourceCount+' 条原始项\n'+seriesKeys.filter(k=>g.series[k]).map(k=>graphNames[k]+': '+num(g.series[k].mean)+' meV ['+num(g.series[k].min)+', '+num(g.series[k].max)+']').join('\n')+'\n误差棒：同距离连接最小—最大范围；点击查看原始项';return box;}},dataZoom:facets?[]:[{type:'inside',filterMode:'none'},{type:'slider',bottom:48,height:16,filterMode:'none'}],series},{notMerge:true});
 $('chart-note').textContent='点为互反平均后的距离组算术平均，误差棒为同距离连接范围。'+(f.mode==='manual'?'手动通道按原 WF 矩阵元素求和；点击图例切换通道。':'');
}
function selectDistanceGroup(group){$('raw-records').open=true;selectedShell=group;page=0;const ticket=epoch+1;void update().then(()=>{if(epoch!==ticket||selectedShell!==group)return;const members=all.filter(b=>group.memberIds.includes(b.id));if(members.length)void showBond(members.reduce((a,b)=>Math.abs(a.J)>Math.abs(b.J)?a:b).id).catch(error);}).catch(error);}
function renderShells(groups){
 const t=element('table'),head=element('thead'),tr=element('tr');for(const title of ['元素对','距离范围 / Å','平均 J / meV','最小—最大 / meV','独立 / 原始项','矩阵和−总 J / meV','明细'])tr.append(element('th',title));head.append(tr);t.append(head);const body=element('tbody');
 for(const group of groups){const row=element('tr');if(selectedShell?.pair===group.pair&&selectedShell.minR===group.minR)row.className='selected';for(const value of [pairCaption(group.pair),num(group.minR)+'–'+num(group.maxR),num(group.series.total.mean),num(group.series.total.min)+'–'+num(group.series.total.max),group.connectionCount+' / '+group.sourceCount,num(group.delta?.mean)])row.append(element('td',value));const td=element('td'),button=element('button','查看连接');button.onclick=()=>selectDistanceGroup(group);td.append(button);row.append(td);body.append(row);}
 t.append(body);$('shells').replaceChildren(t);
}
function table(){
 const orb=f.mode==='orbital',columns=[['i','原子 i'],['j','原子 j'],['R','晶格平移 R'],['r','距离 d / Å'],...(orb?[['oi','轨道 i'],['oj','轨道 j']]:[]),['J',orb?'轨道 J / meV':'Jᵢⱼ / meV'],['absJ','|J| / meV']];
 const t=element('table'),head=element('thead'),tr=element('tr');
 for(const [key,title] of columns){const th=element('th'),button=element('button',title+(sort===key?(direction==='asc'?' ↑':' ↓'):''));button.setAttribute('aria-label','排序 '+title);button.onclick=()=>{direction=sort===key?(direction==='asc'?'desc':'asc'):['J','absJ'].includes(key)?'desc':'asc';sort=key;tableRows=orderRows(tableRows,sort,direction);page=0;syncSort();table();};th.append(button);tr.append(th);}head.append(tr);t.append(head);const body=element('tbody'),pages=Math.max(1,Math.ceil(tableRows.length/100));page=Math.min(page,pages-1);
 for(const r of tableRows.slice(page*100,(page+1)*100)){
  const row=element('tr');row.dataset.bond=r.id;row.tabIndex=0;if(r.id===selected)row.className='selected';row.onclick=()=>void showBond(r.id).catch(error);row.onkeydown=e=>{if(e.key==='Enter')void showBond(r.id).catch(error);};
  for(const [key] of columns){let value=r[key];if(key==='i'||key==='j')value=atomLabel(value);else if(key==='R')value='['+r.R.join(', ')+']';else if(key==='oi'||key==='oj')value=orbitalName(r[key==='oi'?'i':'j'],value);else if(key==='absJ')value=num(Math.abs(r.J));else if(typeof value==='number')value=num(value);const td=element('td',value??'—');if(typeof r[key]==='number')td.title=String(r[key]);row.append(td);}body.append(row);
 }
 t.append(body);$('table').replaceChildren(t);$('rows-count').textContent=tableRows.length+' 行（完整排序）';$('page-label').textContent=(page+1)+' / '+pages;$('prev').disabled=page===0;$('next').disabled=page>=pages-1;
}
function syncSort(){$('sort').value=sort+':'+direction;}
async function showBond(id){
 selected=id;table();const bond=all.find(r=>r.id===id);if(!bond)return;
 $('detail').hidden=false;$('detail-title').textContent=atomLabel(bond.i)+' → '+atomLabel(bond.j)+' · d='+num(bond.r)+' Å · J='+num(bond.J)+' meV';$('detail-note').textContent='原始 R=['+bond.R.join(', ')+']。行对应原子 i，列对应原子 j；WF 编号取自 assigned_basis.txt。';
 if(!meta.orbital_count){$('heatmap').hidden=true;$('matrix-note').textContent='本次未输出轨道分解。';return;}
 const values=(await orbitalData(bond.pair)).filter(v=>v[0]===id);if(selected!==id)return;
 activeMatrix=orbitalRows(values,[bond],f.oi,f.oj,map,f.gi,f.gj);const is=[...new Set(activeMatrix.map(r=>r.oi))].sort((a,b)=>a-b),js=[...new Set(activeMatrix.map(r=>r.oj))].sort((a,b)=>a-b),range=Math.max(.000001,...activeMatrix.map(r=>Math.abs(r.J))),sum=activeMatrix.reduce((s,r)=>s+r.J,0);
 $('heatmap').hidden=false;if(!heat)heat=echarts.init($('heatmap'));heat.resize();
 heat.setOption({animation:false,tooltip:{formatter:params=>{const r=activeMatrix[params.data[3]],box=element('div');box.style.whiteSpace='pre-line';box.textContent=r?orbitalName(r.i,r.oi)+' → '+orbitalName(r.j,r.oj)+'\n'+r.J+' meV':'';return box;}},grid:{left:160,right:50,top:30,bottom:110},xAxis:{type:'category',data:js.map(oi=>orbitalName(bond.j,oi)),axisLabel:{rotate:25,fontSize:11},name:'轨道 j'},yAxis:{type:'category',data:is.map(oi=>orbitalName(bond.i,oi)),axisLabel:{fontSize:11},name:'轨道 i'},visualMap:{dimension:2,min:-range,max:range,orient:'horizontal',left:'center',bottom:0,calculable:true,inRange:{color:['#3267ad','#f8fafc','#bf493f']}},series:[{type:'heatmap',data:activeMatrix.map((r,index)=>[js.indexOf(r.oj),is.indexOf(r.oi),r.J,index]),label:{show:true,formatter:p=>num(p.data[2]),fontSize:11}}]},{notMerge:true});
 $('matrix-note').textContent='所选矩阵元素和='+num(sum)+' meV；原始总 J='+num(bond.J)+' meV；差值='+num(sum-bond.J)+' meV。轨道和可能不等于总 J，保留原始值。';
 const t=element('table'),h=element('tr');for(const title of ['轨道 i','轨道 j','贡献 / meV','|贡献| / meV'])h.append(element('th',title));const head=element('thead');head.append(h);t.append(head);const body=element('tbody');for(const r of orderRows(activeMatrix,'absJ','desc')){const row=element('tr');for(const v of [orbitalName(r.i,r.oi),orbitalName(r.j,r.oj),num(r.J),num(Math.abs(r.J))])row.append(element('td',v));body.append(row);}t.append(body);$('contributions').replaceChildren(t);
}
chart.on('click',params=>{if(Array.isArray(params.data)&&chartGroups[params.data[2]])selectDistanceGroup(chartGroups[params.data[2]]);});
chart.on('legendselectchanged',event=>{for(const [key,name] of Object.entries(graphNames))legendVisible[key]=event.selected[name]!==false;});
$('prev').onclick=()=>{page--;table();};$('next').onclick=()=>{page++;table();};
$('sort').onchange=()=>{[sort,direction]=$('sort').value.split(':');tableRows=orderRows(tableRows,sort,direction);page=0;table();};
$('shell-tolerance').onchange=()=>{const value=Number($('shell-tolerance').value);if(!Number.isFinite(value)||value<0){error(Error('距离容差须为非负有限数'));return;}selectedShell=null;void update().catch(error);};
$('clear-shell').onclick=()=>{selectedShell=null;void update().catch(error);};
for(const name of ['facets','overlay'])$(name).onclick=()=>{comparison=name==='facets';if(!comparison)f.pairs=f.pairs.slice(0,1);$('facets').setAttribute('aria-pressed',String(comparison));$('overlay').setAttribute('aria-pressed',String(!comparison));selectedShell=null;controls();void update().catch(error);};
$('same-cell').onclick=()=>{f.Rx='0';f.Ry='0';f.Rz='0';selectedShell=null;page=0;controls();void update().catch(error);};
$('all-cells').onclick=()=>{f.Rx='';f.Ry='';f.Rz='';selectedShell=null;page=0;controls();void update().catch(error);};
$('reset').onclick=()=>{Object.assign(f,{pairs:Object.keys(meta.element_pairs).sort().slice(0,1),mode:'total',atomI:'',atomJ:'',rMin:'',rMax:String(meta.default_max_distance_A||9),jMin:'',jMax:'',Rx:'',Ry:'',Rz:'',gi:'',gj:''});sort='absJ';direction='desc';selectedShell=null;selected=null;$('detail').hidden=true;page=0;syncSort();controls();void update().catch(error);};
$('png').onclick=()=>download('TB2J-Jij-vs-distance.png',chart.getDataURL({type:'png',pixelRatio:2,backgroundColor:'#fff'}).split(',')[1],'image/png','base64');
$('heat-png').onclick=()=>{if(heat)download('TB2J-orbital-matrix.png',heat.getDataURL({type:'png',pixelRatio:2,backgroundColor:'#fff'}).split(',')[1],'image/png','base64');};
$('csv').onclick=()=>download('TB2J-filtered-'+(f.mode==='orbital'?'orbitals':'exchange')+'.csv',csv(tableRows,f.mode==='orbital'),'text/csv;charset=utf-8');
$('matrix-csv').onclick=()=>download('TB2J-selected-orbital-matrix.csv',csv(activeMatrix,true),'text/csv;charset=utf-8');
$('groups-csv').onclick=()=>download('TB2J-distance-group-means.csv',groupCsv(chartGroups,graphNames,displayedKeys.filter(k=>legendVisible[k]!==false),f.mode==='manual'),'text/csv;charset=utf-8');
const groupEntries=()=>Object.fromEntries([...manualGroups].map(([key,row])=>[key,row.group]));
function refreshWfSelection(){
 $('wf-selected').textContent=`已勾选 ${selectedWf.size} 项 · 已分组 ${manualGroups.size} 项`;
 for(const id of ['wf-assign','wf-unassign','wf-clear'])$(id).disabled=!selectedWf.size;
}
function renderWfGroups(){
 $('manual-wf').hidden=!meta.orbital_count;
 if(!meta.orbital_count)return;
 const filter=$('wf-atom'),previous=filter.value;
 filter.replaceChildren(...[['','全部原子'],...meta.atoms.filter(a=>a.orbitals).map(a=>[String(a.index),atomLabel(a.index)])].map(([value,label])=>{const opt=element('option',label);opt.value=value;return opt;}));
 if([...filter.options].some(option=>option.value===previous))filter.value=previous;
 const basis=new Map((meta.basis_rows||[]).map(r=>[r.atom_index+':'+r.orbital_index,r]));
 const table=element('table'),head=element('thead'),h=element('tr'),body=element('tbody');
 for(const title of ['勾选','原子','原始轨道','手动组'])h.append(element('th',title));
 head.append(h);table.append(head,body);
 for(const atom of meta.atoms){
  if(filter.value&&Number(filter.value)!==atom.index)continue;
  for(let orb=1;orb<=atom.orbitals;orb++){
   const key=atom.index+':'+orb,wf=basis.get(key)?.wannier_index;
   const checkbox=element('input');checkbox.type='checkbox';checkbox.dataset.wf=key;checkbox.checked=selectedWf.has(key);
   const identity=wf?`WF ${wf} · orb_${orb}`:`orb_${orb}`;
   checkbox.setAttribute('aria-label',`${atomLabel(atom.index)} ${identity}`);
   checkbox.onchange=()=>{if(checkbox.checked)selectedWf.add(key);else selectedWf.delete(key);refreshWfSelection();};
   const row=element('tr'),selection=element('td');selection.append(checkbox);row.append(selection);
   for(const value of [atomLabel(atom.index),identity,manualGroups.get(key)?.group||'未分组'])row.append(element('td',value));
   body.append(row);
  }
 }
 $('wf-grid').replaceChildren(table);refreshWfSelection();
}
$('wf-atom').onchange=renderWfGroups;
$('wf-select-all').onclick=()=>{for(const checkbox of $('wf-grid').querySelectorAll('[data-wf]'))selectedWf.add(checkbox.dataset.wf);renderWfGroups();};
$('wf-clear').onclick=()=>{selectedWf.clear();renderWfGroups();};
async function changeWfGroup(remove){
 const status=$('wf-edit-status'),name=$('wf-group-name').value.trim(),count=selectedWf.size;
 if(!count)return;
 if(!remove&&!name){status.textContent='请先填写组名。';$('wf-group-name').focus();return;}
 const changes=groupEntries();
 for(const key of selectedWf){if(remove)delete changes[key];else changes[key]=name;}
 $('wf-controls').disabled=true;
 for(const checkbox of $('wf-grid').querySelectorAll('[data-wf]'))checkbox.disabled=true;
 try{
  status.textContent='正在保存分组…';
  await saveView({manual_groups:changes});
  manualGroups=validateManualGroups(changes,meta.atoms);indexOrbitals();
  selectedWf.clear();f.mode='manual';selectedShell=null;page=0;controls();renderWfGroups();
  status.textContent=remove?`已取消 ${count} 项分组。`:`已将 ${count} 项保存到「${name}」。`;
  await update();if(selected!==null)await showBond(selected);
 }catch(e){status.textContent=e.message;}
 finally{$('wf-controls').disabled=false;for(const checkbox of $('wf-grid').querySelectorAll('[data-wf]'))checkbox.disabled=false;}
}
$('wf-assign').onclick=()=>void changeWfGroup(false);
$('wf-unassign').onclick=()=>void changeWfGroup(true);

async function main(){
 meta=await part('index.json');if(meta.schema!=='fpilot.tb2j-view.v1')throw Error('无法识别绘图数据版本');
 f.pairs=Object.keys(meta.element_pairs).sort().slice(0,1);f.rMax=String(meta.default_max_distance_A||9);const [chunks,state]=await Promise.all([Promise.all(meta.exchange_parts.map(p=>part(p.path))),bridge('read-state')]);all=bonds(chunks.flat(),meta.atoms);if(all.length!==meta.exchange_count)throw Error('完整数据数量不一致，停止显示截断结果');
 savedBase=state.value||{};syncSort();
 manualGroups=validateManualGroups(savedBase.manual_groups,meta.atoms);indexOrbitals();if(manualGroups.size&&meta.orbital_count)f.mode='manual';renderWfGroups();const maximum=Math.max(0,...meta.atoms.map(a=>a.orbitals));f.oi=Array.from({length:maximum},(_,i)=>i+1);f.oj=[...f.oi];controls();
 $('summary').textContent=meta.exchange_count+' 条完整交换项 · '+meta.orbital_count+' 个轨道矩阵元素 · '+(meta.mode==='spinor'?'SOC':'共线')+' · meV / Å';$('calculation').textContent=(meta.calculation_max_distance_A?'本次计算最大距离：d < '+meta.calculation_max_distance_A+' Å。':'原运行未设置计算截断距离。')+' 当前是已有结果的显示筛选，修改不会重算。';
 $('basis').textContent=meta.basis_text||'未保存基底对应文件，仅展示原子内 orb 编号。';
 for(const note of meta.label_notes||[]){const p=element('p',note);p.className='help';$('label-notes').append(p);}for(const warning of meta.warnings){const p=element('p',warning);p.className='warning';$('validation').append(p);}$('validation').append(element('p','程序完成；数值收敛：'+(meta.validation.numerical_convergence||'NOT_EVALUATED')+'；物理验证：'+(meta.validation.physical||'NOT_PERFORMED')+'；方向验证：'+(meta.validation.direction_validation||'NOT_EVALUATED')));await update();
}
if(window.parent!==window)window.parent.postMessage({protocol,kind:'ready'},'*');main().catch(e=>{error(e);if(window.parent!==window)window.parent.postMessage({protocol,kind:'failed',error:e.message},'*');});
