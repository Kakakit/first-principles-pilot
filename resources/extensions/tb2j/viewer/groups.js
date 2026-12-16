// Native WF matrix sums and reversible display aggregation; no probability weighting.
export const percent=value=>Number.isFinite(value)?(value*100).toFixed(4)+'%':'—';
const mean=xs=>xs.reduce((s,x)=>s+x,0)/xs.length;

export const CHANNELS=['tt','te','et','ee'];
export const manualChannel=(left,right)=>JSON.stringify([left,right]);
export function validateManualGroups(value,atoms){
 const bounds=new Map(atoms.map(a=>[a.index,a.orbitals])),result=new Map();
 for(const [key,name] of Object.entries(value||{})){
  const [atom,orb]=key.split(':').map(Number);
  if(key===atom+':'+orb&&Number.isInteger(orb)&&orb>0&&orb<=bounds.get(atom)&&typeof name==='string'&&name.trim()&&name.trim().length<=80)result.set(key,{group:name.trim()});
 }
 return result;
}
export function groupBonds(bonds,entries,membership,atoms,manual=false){
 const byid=new Map(bonds.map(b=>[b.id,{...b,values:manual?{}:{tt:0,te:0,et:0,ee:0,unknown:0},matrixSum:0,cells:new Set()}]));
 for(const v of entries){const b=byid.get(v[0]);if(!b)continue;const key=v[1]+':'+v[2];if(b.cells.has(key))throw Error('轨道矩阵元素重复');if(!Number.isFinite(v[3]))throw Error('轨道交换数值无效');b.cells.add(key);b.matrixSum+=v[3];const gi=membership.get(b.i+':'+v[1])?.group,gj=membership.get(b.j+':'+v[2])?.group;const channel=gi&&gj?(manual?manualChannel(gi,gj):gi+gj):'unknown';b.values[channel]=(b.values[channel]??0)+v[3];}
 const sizes=new Map(atoms.map(a=>[a.index,a.orbitals]));
 return [...byid.values()].map(b=>{const expected=sizes.get(b.i)*sizes.get(b.j),complete=expected>0&&b.cells.size===expected;return {...b,complete,matrixSum:complete?b.matrixSum:null,values:Object.fromEntries(Object.entries(b.values).map(([k,v])=>[k,complete?v:null]))};});
}
function oriented(b,manual){
 const reverse=b.si>b.sj||b.si===b.sj&&(b.i>b.j||b.i===b.j&&b.R.join(',')>b.R.map(x=>-x).join(','));
 const i=reverse?b.j:b.i,j=reverse?b.i:b.j,R=reverse?b.R.map(v=>-v):b.R;
 const values=manual?(reverse?Object.fromEntries(Object.entries(b.values).map(([k,v])=>[k==='unknown'?k:manualChannel(...JSON.parse(k).reverse()),v])):b.values):{...b.values,te:b.values?.[reverse?'et':'te']??null,et:b.values?.[reverse?'te':'et']??null};
 return {...b,i,j,R,key:JSON.stringify([i,j,R]),values};
}
const availableChannels=rows=>[...new Set(rows.flatMap(v=>Object.keys(v.values)))];
const channelValue=(row,key,manual)=>manual&&row.complete?(row.values[key]??0):row.values?.[key];
export function reciprocalMeans(rows,manual=false){
 const bins=new Map(),seen=new Set();
 for(const original of rows){const native=JSON.stringify([original.i,original.j,original.R]);if(seen.has(native))throw Error('重复的原始交换键');seen.add(native);const b=oriented(original,manual);if(!bins.has(b.key))bins.set(b.key,[]);bins.get(b.key).push({...b,native:original});}
 return [...bins.values()].map(members=>{const b=members[0],keys=manual?availableChannels(members):[...CHANNELS,'unknown'];const complete=members.every(v=>Number.isFinite(v.matrixSum));const values=Object.fromEntries(keys.map(k=>[k,members.every(v=>Number.isFinite(channelValue(v,k,manual)))?mean(members.map(v=>channelValue(v,k,manual))):null]));return {...b,r:mean(members.map(v=>v.r)),J:mean(members.map(v=>v.J)),complete,matrixSum:complete?mean(members.map(v=>v.matrixSum)):null,values,memberIds:members.map(v=>v.id),sourceCount:members.length,members:members.map(v=>v.native)};});
}
const stats=xs=>xs.length?{mean:mean(xs),min:Math.min(...xs),max:Math.max(...xs)}:null;
export function distanceMeans(rows,tolerance=.001,manual=false){
 if(!Number.isFinite(tolerance)||tolerance<0)throw Error('距离容差须为非负有限数');const result=[];
 for(const pair of [...new Set(rows.map(v=>v.pair))].sort()){
  const sorted=rows.filter(r=>r.pair===pair).sort((a,b)=>a.r-b.r),bins=[];
  for(const b of sorted){if(!bins.length||b.r-bins.at(-1)[0].r>tolerance)bins.push([]);bins.at(-1).push(b);}
  const keys=manual?availableChannels(sorted):[...CHANNELS,'unknown'];
  for(const bs of bins){const series={total:stats(bs.map(b=>b.J))};for(const key of keys)series[key]=bs.every(b=>Number.isFinite(channelValue(b,key,manual)))?stats(bs.map(b=>channelValue(b,key,manual))):null;
   const delta=manual?(bs.every(b=>b.complete)?stats(bs.map(b=>b.matrixSum-b.J)):null):bs.every(b=>CHANNELS.every(k=>Number.isFinite(b.values?.[k])))?stats(bs.map(b=>CHANNELS.reduce((s,k)=>s+b.values[k],0)-b.J)):null;
   result.push({pair,r:mean(bs.map(b=>b.r)),minR:bs[0].r,maxR:bs.at(-1).r,connectionCount:bs.length,sourceCount:bs.reduce((s,b)=>s+b.sourceCount,0),memberIds:bs.flatMap(b=>b.memberIds),series,delta});
  }
 }
 return result;
}
export function groupNames(pair,atoms,sites=[]){
 const elements=pair.split('–'),names=elements.map(symbol=>{const ids=atoms.filter(a=>a.symbol===symbol).map(a=>a.index),cn=[...new Set(ids.map(id=>sites.find(s=>s.atom===id)?.coordination))];return cn.length===1&&cn[0]===6?{t:'t₂g',e:'e_g'}:cn.length===1&&cn[0]===4?{t:'t₂',e:'e'}:{t:'三重组',e:'二重组'};});
 return {total:'总 Jᵢⱼ',...Object.fromEntries(CHANNELS.map(k=>[k,names[0][k[0]]+' → '+names[1][k[1]]])),unknown:'未确定贡献'};
}
export function groupCsv(groups,names,keys=Object.keys(names),manual=false){
 const q=x=>'"'+String(x??'').replaceAll('"','""')+'"',header=['元素对','平均距离_A','距离下界_A','距离上界_A','通道','平均J_meV','最小J_meV','最大J_meV','独立连接数','原始记录数','原始记录索引',manual?'矩阵和减总J_meV':'四通道和减总J_meV'];
 const rows=groups.flatMap(g=>Object.entries(g.series).filter(([k,s])=>s&&keys.includes(k)).map(([k,s])=>[g.pair,g.r,g.minR,g.maxR,names[k]||k,s.mean,s.min,s.max,g.connectionCount,g.sourceCount,JSON.stringify(g.memberIds),g.delta?.mean]));return '\ufeff'+[header,...rows].map(r=>r.map(q).join(',')).join('\r\n');
}
