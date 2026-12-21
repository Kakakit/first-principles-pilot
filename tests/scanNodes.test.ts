import test from 'node:test';
import assert from 'node:assert/strict';
import {makeStep,newProject,canConnect,parseWorkspace} from '../src/model';
import {calculationKind,calculationDefaults,upgradeScan,meshDraftText,scanRequestDimension,splitScanValues,type ScanDimension} from '../src/scanNodes';

test('independent scan retains canvas identity and validates physical connections',()=>{
 const p=newProject('scan'),s=p.nodes[0],scan=makeStep('scan'),dos=makeStep('dos'),iface=makeStep('vasp-wannier');p.nodes.push(scan,dos,iface);
 assert.equal(calculationKind(scan,p),'scf');assert.ok(canConnect(p.nodes,p.edges,s.id,scan.id));assert.ok(canConnect(p.nodes,p.edges,scan.id,dos.id));
 const w90=calculationDefaults(scan,'wannier90');p.nodes=p.nodes.map(n=>n.id===scan.id?w90:n);
 assert.equal(w90.data.kind,'scan');assert.equal(w90.data.stageSequence,8);assert.ok(canConnect(p.nodes,p.edges,iface.id,w90.id));assert.equal(canConnect(p.nodes,p.edges,s.id,w90.id),false);
 assert.equal(parseWorkspace(JSON.stringify({activeId:p.id,projects:[p]})).projects[0].nodes[1].data.kind,'scan');
});
test('explicit legacy upgrade copies settings and reconnects upstream without changing base',()=>{
 const p=newProject('old'),s=p.nodes[0],base=makeStep('relax'),scan=makeStep('scan');delete scan.data.scanSpec;base.data.parameters={values:{ENCUT:'520',NSW:'100'}};
 p.nodes.push(base,scan);p.edges=[{id:'a',source:s.id,target:base.id},{id:'b',source:base.id,target:scan.id}];const original=structuredClone(p);
 const result=upgradeScan(p,scan),changed=result.nodes.find(n=>n.id===scan.id)!;
 assert.deepEqual(p,original);assert.equal(calculationKind(changed,result),'relax');assert.equal(result.edges.find(e=>e.target===scan.id)!.source,s.id);
 assert.equal(changed.data.parameters!.values.ENCUT,'520');assert.equal(changed.data.stageSequence,scan.data.stageSequence);assert.deepEqual(result.nodes.find(n=>n.id===base.id),base);
});

test('scan value lists preserve vectors, VASP quotes and incomplete editing text',()=>{
 assert.deepEqual(splitScanValues('Normal, Fast'),['Normal',' Fast']);
 assert.deepEqual(splitScanValues('0 0 1, 1 0 0'),['0 0 1',' 1 0 0']);
 assert.deepEqual(splitScanValues('"a,b", "c,d"'),['"a,b"',' "c,d"']);
 assert.deepEqual(splitScanValues('400,'),['400','']);
 assert.deepEqual(splitScanValues('"incomplete,'),['"incomplete,']);
});

test('mesh drafts round-trip whitespace, partial rows and legacy arrays without changing the request format',()=>{
 const legacy:ScanDimension={kind:'kmesh',meshes:[[7,7,7],[8,8,8]]};
 assert.equal(meshDraftText(legacy),'7 7 7\n8 8 8');
 assert.deepEqual(scanRequestDimension(legacy,0),legacy);
 const p=newProject('mesh'),node=makeStep('scan');p.nodes.push(node);
 const meshText=' 7  7 7 \n\n8\t8 8\n  \n';
 node.data.scanDraft={dimensions:[{kind:'kmesh',meshText}]};
 const restored=parseWorkspace(JSON.stringify({activeId:p.id,projects:[p]}));
 const saved=restored.projects[0].nodes[1].data.scanDraft as {dimensions:ScanDimension[]};
 assert.equal(meshDraftText(saved.dimensions[0]),meshText);
 assert.deepEqual(saved.dimensions.map(scanRequestDimension),[legacy]);
 assert.equal(meshDraftText(saved.dimensions[0]),meshText);
 assert.equal(meshDraftText({...legacy,meshText:''}),'');
});

test('an incomplete mesh reports the physical line and never reuses a previous valid mesh',()=>{
 for(const raw of ['7 7','7 q 7','8 0 8','1 2 1001','9 9 9 9','1.5 2 3']){
  const d:ScanDimension={kind:'kmesh',meshText:'7 7 7\r\n\r\n'+raw,meshes:[[7,7,7]]};
  assert.throws(()=>scanRequestDimension(d,1),/维度 2 .*第 3 行/);
  assert.ok(meshDraftText(d).endsWith(raw));
 }
 for(const meshText of [' \n','1 2 3\n'.repeat(65)])assert.throws(()=>scanRequestDimension({kind:'kmesh',meshText},0),/1–64/);
 assert.throws(()=>scanRequestDimension({kind:'poscar',sampling:'count',point_count:''},0),/取样点数/);
 assert.deepEqual(scanRequestDimension({kind:'poscar',sampling:'step',point_count:''},0),{kind:'poscar',sampling:'step'});
});
