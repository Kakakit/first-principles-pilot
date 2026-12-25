import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {demoWorkspace,parseWorkspace,makeStep} from '../src/model.ts';
import {effectiveParameters,ionicCriterion,checkParameters,upstreamStructure,parameterTables} from '../src/parameters.ts';
const fixture=()=>JSON.parse(readFileSync(new URL('./fixtures/Si.structure.json',import.meta.url),'utf8'));
function sample(){const w=demoWorkspace();w.projects[0].nodes[0].data.structure=fixture();return w;}
test('shared physics survives stage preset; node override and explicit unset have provenance',()=>{
 const w=sample(),p=w.projects[0],node=p.nodes[2];p.parameters={version:1,shared:{values:{ENCUT:'520',NSW:'100',ISPIN:'2'}}};node.data.parameters={values:{ENCUT:'600'},preset:'basic'};
 const e=effectiveParameters(p,node);assert.deepEqual(e.ENCUT,{value:'600',source:'节点覆盖'});assert.deepEqual(e.NSW,{value:'0',source:'旧版预设'});assert.equal(e.ISPIN.value,'2');
 node.data.parameters.values.ENCUT=null;assert.deepEqual(effectiveParameters(p,node).ENCUT,{value:null,source:'节点覆盖'});
 delete node.data.parameters.values.ENCUT;assert.deepEqual(effectiveParameters(p,node).ENCUT,{value:'520',source:'共享设置'});
});
test('legacy displayed defaults do not become scientific values; templates roundtrip',()=>{
 const w=sample(),p=w.projects[0],n=p.nodes[1];assert.equal(n.data.params.functional,'PBE');assert.equal(effectiveParameters(p,n).XC_FUNCTIONAL.value,null);
 p.parameters={version:1,shared:{values:{EDIFF:'1e-6'}},templates:[{name:'my precision',layer:{values:{ENCUT:'510'}}}]};
 assert.deepEqual(parseWorkspace(JSON.stringify(w)).projects[0].parameters,p.parameters);
});
test('fractional structure edit retains magnetic identity; another source is not mapped by position',()=>{
 const p=sample().projects[0],n=p.nodes[1],s=p.nodes[0].data.structure!;p.parameters={version:1,shared:{values:{ISPIN:'2'},moments:{[s.atoms[0].id]:'2',[s.atoms[1].id]:'-2'}}};
 const before=parameterTables(p,n);s.atoms[1].fractional[0]=.3;assert.deepEqual(parameterTables(p,n),before);
 s.atoms.forEach(a=>a.id='new:'+a.id);assert.ok(checkParameters(p,n).some(i=>i.message.includes('部分原子')));
 assert.equal(parameterTables(p,n).moments[s.atoms[0].id],undefined);
});
test('multiple upstream structure roots are ambiguous even when one is not imported',()=>{
 const p=sample().projects[0],n=p.nodes[1];assert.equal(upstreamStructure(p,n)?.atoms.length,2);
 const other=makeStep('structure');p.nodes.push(other);p.edges.push({id:'extra',source:other.id,target:n.id});assert.equal(upstreamStructure(p,n),undefined);
});
test('DFT+U requires explicit orbitals and U/J and supports non-spin-polarized +U',()=>{
 const p=sample().projects[0],n=p.nodes[2];p.parameters={version:1,shared:{values:{ISPIN:'1',LDAU:'true',LDAUTYPE:'2'}}};n.data.parameters={preset:'basic',values:{}};
 assert.ok(checkParameters(p,n).some(i=>i.message.includes('LDAUL')));
 p.parameters.shared.hubbard={Si:{l:'1',u:'3',j:'0'}};
 assert.equal(checkParameters(p,n).filter(i=>i.level==='error').length,0);
 p.parameters.shared.hubbard.Si.u='bad';assert.ok(checkParameters(p,n).some(i=>i.message.includes('U/J')));
});
test('method meaning and numerical bounds checked without inventing scientific defaults',()=>{
 const p=sample().projects[0],n=p.nodes[1];n.data.parameters={preset:'basic',values:{NSW:'20',EDIFFG:'-0.02',EDIFF:'0'}};
 assert.equal(checkParameters(p,n).filter(i=>i.level==='error').length,0);
 n.data.parameters.values.NSW='2.5';assert.ok(checkParameters(p,n).some(i=>i.message.includes('NSW')));
 const band=p.nodes[3];band.data.parameters={values:{ISMEAR:'-5'}};assert.ok(checkParameters(p,band).some(i=>i.message.includes('能带路径')));
});
test('parameter resolution does not mutate shared settings or adjacent stages',()=>{
 const p=sample().projects[0];p.parameters={version:1,shared:{values:{ENCUT:'480'}}};const original=structuredClone(p);
 effectiveParameters(p,p.nodes[1]);checkParameters(p,p.nodes[2]);assert.deepEqual(p,original);
});

test('DOS and bands default to LORBIT 11 while explicit overrides survive',()=>{
 const p=sample().projects[0];const band=p.nodes[3];assert.equal(effectiveParameters(p,band).LORBIT.value,'11');
 band.data.parameters={values:{LORBIT:'10'}};assert.equal(effectiveParameters(p,band).LORBIT.value,'10');
});

test('SOC requires vector moments, noncollinear spin setting and nonzero SAXIS',()=>{
 const p=sample().projects[0],n=p.nodes[2],atoms=p.nodes[0].data.structure!.atoms;
 p.parameters={version:1,shared:{values:{ISPIN:'1',LSORBIT:'true',SAXIS:'0 0 1'},moments:Object.fromEntries(atoms.map(a=>[a.id,'0 0 3']))}};
 assert.equal(checkParameters(p,n).filter(i=>i.level==='error').length,0);
 p.parameters.shared.values.ISPIN='2';assert.ok(checkParameters(p,n).some(i=>i.message.includes('ISPIN=1')));
 p.parameters.shared.values.ISPIN='1';p.parameters.shared.moments![atoms[0].id]='3';assert.ok(checkParameters(p,n).some(i=>i.message.includes('三个 MAGMOM')));
 p.parameters.shared.moments![atoms[0].id]='0 0 3';p.parameters.shared.values.SAXIS='0 0 0';assert.ok(checkParameters(p,n).some(i=>i.message.includes('SAXIS')));
});

test('zero force/energy thresholds are invalid drafts; only explicit steps accepts zero',()=>{
 assert.equal(ionicCriterion('steps',''),'0');assert.equal(ionicCriterion('force','0'),'-0');assert.equal(ionicCriterion('energy','0.0'),'+0.0');assert.equal(ionicCriterion('force','0.02'),'-0.02');assert.equal(ionicCriterion('force','0.'),'-0.');
 const p=sample().projects[0],n=p.nodes[1];n.data.parameters={preset:'basic',values:{NSW:'20',EDIFFG:'-0'}};assert.ok(checkParameters(p,n).some(i=>i.level==='warning'&&i.message.includes('阈值')));
 n.data.parameters.values.EDIFFG='0';assert.equal(checkParameters(p,n).filter(i=>i.level==='error').length,0);
});

test('VASP-Wannier LORBIT default respects shared and node overrides',()=>{
 const p=sample().projects[0],n=p.nodes[3];n.data.kind='vasp-wannier';assert.equal(effectiveParameters(p,n).LORBIT.value,'11');n.data.parameters={values:{}};
 p.parameters={version:1,shared:{values:{LORBIT:'10'}}};assert.equal(effectiveParameters(p,n).LORBIT.value,'10');
 n.data.parameters={values:{LORBIT:'12'}};assert.equal(effectiveParameters(p,n).LORBIT.value,'12');
});

test('complete INCAR and overlay drafts survive workspace export and restore',()=>{
 const workspace=sample(),node=workspace.projects[0].nodes[2];
 node.data.parameters={values:{ENCUT:'450'},incarMode:'complete',completeIncarText:'# complete\nENCUT=520\n',completeIncarFilename:'INCAR.test',manualIncarText:'NELM=100\n'};
 const restored=parseWorkspace(JSON.stringify(workspace)).projects[0].nodes[2].data.parameters!;
 assert.deepEqual(restored,node.data.parameters);
 restored.incarMode='overlay';assert.equal(restored.completeIncarText,'# complete\nENCUT=520\n');
});

test('independent restart files drive recommendations and retain an explicit override',()=>{
 const p=sample().projects[0],n=p.nodes.find(n=>n.data.kind==='scf')!;
 n.data.parameters={values:{}};
 const init=()=>{const e=effectiveParameters(p,n);return [e.ISTART.value,e.ICHARG.value];};
 n.data.sourceDraft={mode:'upstream',purpose:'charge',files:'structure',inherit_structure:true};
 assert.deepEqual(init(),['0','2']);
 for(const [files,expected] of [['charge',['0','1']],['wave',['1','0']],['both',['1','1']]] as const){
  n.data.sourceDraft={mode:'upstream',purpose:'charge',files,inherit_structure:false};
  assert.deepEqual(init(),expected);
 }
 n.data.parameters.values.ISTART='0';
 assert.deepEqual(init(),['0','1']);
 const relax=p.nodes.find(n=>n.data.kind==='relax')!;
 relax.data.sourceDraft={mode:'self',purpose:'continue',files:'wave',inherit_structure:true};
 relax.data.parameters={values:{ISIF:'3'}};
 assert.equal(effectiveParameters(p,relax).ISTART.value,'2');
 const dos=p.nodes.find(n=>n.data.kind==='dos')!;
 dos.data.sourceDraft={mode:'upstream',purpose:'charge',files:'charge',inherit_structure:false};
 assert.equal(effectiveParameters(p,dos).ICHARG.value,'11');
});

test('stage defaults follow new VASP and scan drafts, stay local and yield to explicit input',async()=>{
 const {calculationDefaults}=await import('../src/scanNodes');
 const {taskProject}=await import('../src/resultWorkspace');
 const {copyDraftNode,typeSwitchPreview}=await import('../src/nodeTypes');
 const stages={scf:{defaults:{ENCUT:'510',LCHARG:'false'}},relax:{defaults:{NSW:'80',IBRION:'1'}},dos:{defaults:{LORBIT:'10'}}};
 const p=taskProject('electronic',undefined,stages),scf=p.nodes[1],dos=p.nodes[3];
 stages.scf.defaults.ENCUT='900';
 assert.deepEqual(effectiveParameters(p,scf).ENCUT,{value:'510',source:'阶段默认值'});
 assert.equal(effectiveParameters(p,scf).LCHARG.value,'false');
 assert.equal(effectiveParameters(p,copyDraftNode(p,dos)).LORBIT.value,'10');
 assert.equal(effectiveParameters(p,dos).ENCUT.value,null);
 const scan=makeStep('scan',undefined,undefined,stages);
 assert.equal(effectiveParameters(p,scan).ENCUT.value,'900');
 const preview=typeSwitchPreview(p,scf,'relax',stages.relax.defaults);
 assert.deepEqual(preview.changes.find(c=>c.tag==='ENCUT'),{tag:'ENCUT',before:'510',after:null});
 for(const switched of [calculationDefaults(scan,'relax',stages.relax.defaults),preview.node]){
  const next=effectiveParameters(p,switched);
  assert.equal(next.NSW.value,'80');assert.equal(next.IBRION.value,'1');assert.equal(next.ENCUT.value,null);
 }
 p.parameters={version:1,shared:{values:{ENCUT:'610'}}};
 assert.equal(effectiveParameters(p,scf).ENCUT.value,'610');
 scf.data.parameters!.values.ENCUT=null;
 const saved=parseWorkspace(JSON.stringify({projects:[p],activeId:p.id})).projects[0];
 assert.equal(effectiveParameters(saved,saved.nodes[1]).ENCUT.value,null);
 assert.equal(saved.nodes[1].data.parameters?.stageDefaults?.ENCUT,'510');
});
