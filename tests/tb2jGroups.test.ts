import {test} from 'node:test';
import assert from 'node:assert/strict';
import {automaticGroups,groupBonds,reciprocalMeans,distanceMeans,groupNames,percent,groupCsv,compactIdentity,manualChannel,validateManualGroups} from '../resources/extensions/tb2j/viewer/groups.js';
const atoms=[{index:1,symbol:'Cr',orbitals:5},{index:2,symbol:'Fe',orbitals:5}];
function evidence(){return ['up','down'].flatMap(channel=>atoms.flatMap(a=>Array.from({length:5},(_,i)=>({atom_index:a.index,orbital_index:i+1,channel,coverage:.95,owner_fraction:.98,status:'MIXED_REFERENCE_CHARACTER',components:i<3?[{l:2,label:'dxy',relative_weight:.5},{l:2,label:'dxz',relative_weight:.5}]:[{l:2,label:'dz2',relative_weight:.25},{l:2,label:'dx2-y2',relative_weight:.75}]}))));}
const bond=(id=0)=>({id,i:1,j:2,R:[1,0,0],si:'Cr',sj:'Fe',pair:'Cr–Fe',r:3,J:825});
test('automatic groups require subspace weights, both channels and 3+2 counts',()=>{const r=automaticGroups(evidence(),atoms);assert.ok(r.diagnostics.every(d=>d.ready));assert.equal(r.map.get('1:1').group,'t');assert.equal(r.map.get('1:5').group,'e');const bad=evidence();bad[0].coverage=.79;assert.equal(automaticGroups(bad,atoms).map.get('1:2').group,null);const mismatch=evidence();mismatch.at(-1).components=[{l:2,label:'dxy',relative_weight:1}];assert.equal(automaticGroups(mismatch,atoms).diagnostics[1].ready,false);});
test('reciprocal matrices transpose cross channels before averaging',()=>{const first=bond(),second={...bond(1),i:2,j:1,si:'Fe',sj:'Cr',R:[-1,0,0]},entries=[];for(let i=1;i<=5;i++)for(let j=1;j<=5;j++){entries.push([0,i,j,i*10+j]);entries.push([1,i,j,j*10+i]);}const r=reciprocalMeans(groupBonds([first,second],entries,automaticGroups(evidence(),atoms).map,atoms));assert.equal(r.length,1);assert.equal(r[0].sourceCount,2);assert.equal(r[0].values.te,147);assert.equal(r[0].values.et,282);assert.equal(Object.entries(r[0].values).filter(([k])=>k!=='unknown').reduce((s,[,v])=>s+v,0),825);assert.deepEqual(r[0].memberIds,[0,1]);});
test('distance means preserve distinct connections and do not fabricate reverse items',()=>{const a={...bond(),values:{tt:-1,te:0,et:0,ee:0,unknown:0},matrixSum:-1,J:-1};const b={...bond(2),i:3,r:3.0008,J:5,values:{tt:5,te:0,et:0,ee:0,unknown:0},matrixSum:5};const paired=reciprocalMeans([a,b]);const r=distanceMeans(paired,.001);assert.equal(paired.length,2);assert.equal(r[0].connectionCount,2);assert.equal(r[0].sourceCount,2);assert.deepEqual(r[0].series.total,{mean:2,min:-1,max:5});assert.equal(r[0].delta.mean,0);assert.equal(distanceMeans([...paired,{...paired[0],r:3.0016}],.001).length,2);});
test('unassigned contributions are retained and incomplete matrices stay missing',()=>{const b=bond(),entries=Array.from({length:25},(_,n)=>[0,Math.floor(n/5)+1,n%5+1,1]);const r=groupBonds([b],entries,new Map(),atoms)[0];assert.equal(r.values.unknown,25);assert.equal(r.values.tt,0);assert.equal(groupBonds([b],entries.slice(1),new Map(),atoms)[0].values.tt,null);assert.throws(()=>groupBonds([b],[entries[0],entries[0]],new Map(),atoms));});
test('coordination labels fall back to dimensional group names',()=>{assert.equal(groupNames('Cr–Fe',atoms,[{atom:1,coordination:6},{atom:2,coordination:4}]).te,'t₂g → e');assert.equal(groupNames('Cr–Fe',atoms).tt,'三重组 → 三重组');});
test('percentages have four decimals while numeric export stays full precision',()=>{assert.equal(percent(.49986761381501216),'49.9868%');assert.equal(percent(1),'100.0000%');assert.equal(percent(NaN),'—');const x=.12345678901234567,r=distanceMeans(reciprocalMeans([{...bond(),J:x,values:{},matrixSum:null}]));assert.ok(groupCsv(r,{total:'总J'}).includes(String(x)));assert.throws(()=>distanceMeans([],NaN));});
test('duplicate native keys cannot silently double count',()=>{assert.throws(()=>reciprocalMeans([bond(),bond(1)]));});
test('compact view state retains exact group evidence without bulky arrays',()=>{const report={schema:'fpilot.wf-identity.v1',models:[{channel:'up',binding:{},num_wann:1,home_overlap:{real:[[1]]},orbitals:[{wf:1,atom:1,label:'x',status:'x',coverage:1,home_fraction:1,owner_fraction:1,dominant_fraction:.5,components:[{label:'dxy',l:2,relative_weight:.5,unused:Array(100).fill(0)}]}]}]};const c=compactIdentity(report);assert.equal(c.models[0].home_overlap,undefined);assert.equal(c.models[0].orbitals[0].components[0].relative_weight,.5);assert.equal(c.models[0].orbitals[0].components[0].unused,undefined);});

test('manual named WF groups transpose reciprocals, include remainder, and close to native J',()=>{
 const assignment=validateManualGroups({'1:1':' t₂g 混合 ','1:2':'t₂g 混合','2:4':'e_g 混合','2:5':'e_g 混合','2:6':'invalid'},atoms);
 const first=bond(),reverse={...bond(1),i:2,j:1,si:'Fe',sj:'Cr',R:[-1,0,0]};
 const entries=Array.from({length:25},(_,n)=>{const i=Math.floor(n/5)+1,j=n%5+1;return [[0,i,j,i*10+j],[1,j,i,i*10+j]];}).flat();
 const independent=reciprocalMeans(groupBonds([first,reverse],entries,assignment,atoms,true),true);
 const [shell]=distanceMeans(independent,.001,true),key=manualChannel('t₂g 混合','e_g 混合');
 assert.equal(assignment.size,4);
 assert.equal(shell.series[key].mean,78);
 assert.equal(shell.series.unknown.mean,747);
 assert.equal(shell.delta.mean,0);
 assert.equal(shell.connectionCount,1);
 assert.match(groupCsv([shell],{[key]:'t₂g 混合 → e_g 混合'},[key],true),/t₂g 混合 → e_g 混合/);
});
