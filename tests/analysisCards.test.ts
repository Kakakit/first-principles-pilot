import {test} from 'node:test';
import assert from 'node:assert/strict';
import {analysisConsumers,matchingSourceIds,comparisonRuns} from '../src/analysisCards';
import type {Analysis,ExtensionManifest} from '../src/extensionModel';
import {makeStep,newProject,parseWorkspace,canConnect} from '../src/model';
import {copyDraftNode} from '../src/nodeTypes';
test('card comparison respects the chosen version, falls back to the newest completed run and excludes inputs',()=>{
 const node=makeStep('analysis');
 node.data.analysisBinding={resultId:'a',runIds:['a','b','b','missing'],report:{analysisId:'c',nodeId:'parent',path:'wf.json'}};
 const results=new Map(['a','b','c'].map((id,i)=>[id,{id,created:'2026-12-0'+(i+1),summary:id,sources:[],name:id}]));
 assert.deepEqual(comparisonRuns(node,results).runs.map(r=>r.id),['b','a']);
 assert.equal(comparisonRuns(node,results).preferred,'a');
 results.delete('a');
 assert.equal(comparisonRuns(node,results).preferred,'b');
 results.delete('b');
 assert.equal(comparisonRuns(node,results).preferred,undefined);
});
test('analysis cards keep version references on reopen and drop them when copied',()=>{
 const p=newProject('analysis'),a=makeStep('analysis'),b=makeStep('analysis'),scf=makeStep('scf');
 p.nodes.push(a,b,scf);
 a.data.analysisBinding={resultId:'record'};
 b.data.analysisBinding={report:{nodeId:a.id,analysisId:'record',path:'wf.json'}};
 assert.ok(canConnect(p.nodes,[],scf.id,a.id));
 assert.ok(canConnect(p.nodes,[],a.id,b.id));
 assert.equal(canConnect(p.nodes,[{source:a.id,target:b.id,id:'edge'}],b.id,a.id),false);
 assert.equal(canConnect(p.nodes,[],a.id,scf.id),false);
 assert.deepEqual(parseWorkspace(JSON.stringify({activeId:p.id,projects:[p]})).projects[0].nodes[2].data.analysisBinding,b.data.analysisBinding);
 assert.equal(copyDraftNode(p,b).data.analysisBinding,undefined);
});
test('downstream choices require a declared available output and matching source count',()=>{
 const rule={field:'wf',producer:'orbitals',path:'wf.json',match:'same_sources',source_count:2};
 const extension={id:'consumer',enabled:true,ui_schema:{'ui:projectArtifact':rule}} as unknown as ExtensionManifest;
 const record={state:'COMPLETED',extension_id:'orbitals',outputs:[{path:'wf.json',available:true}],sources:[{attempt_id:'a'},{attempt_id:'b'}]} as Analysis;
 assert.equal(analysisConsumers(record,[extension]).length,1);
 assert.deepEqual(analysisConsumers({...record,sources:[]},[extension]),[]);
 assert.deepEqual(analysisConsumers({...record,outputs:[]},[extension]),[]);
 assert.ok(matchingSourceIds(record.sources,[{kind:'attempt',attempt_id:'b'},{kind:'attempt',attempt_id:'a'}]));
});

test('opening a later run retains the original card history without duplicate references',async()=>{
 const {cardRunIds}=await import('../src/analysisCards');
 const legacy={resultId:'old'};
 assert.deepEqual(cardRunIds(legacy,'new'),['old','new']);
 assert.deepEqual(cardRunIds({runIds:['old','new'],resultId:'new'},'old'),['old','new']);
});

test('compact placement avoids siblings and multi-report consumers expose the matching role',async()=>{
 const {analysisPosition}=await import('../src/analysisCards');
 const parent=makeStep('scf',{x:30,y:20});
 const first=makeStep('analysis',analysisPosition([parent],parent));
 const second=analysisPosition([first,parent],parent);
 assert.equal(second.x,parent.position.x);
 assert.ok(second.y>=first.position.y+56);
 const rules=['occupation','centroid'].map(field=>({field,path:field+'.json',producer:field,match:'project'}));
 const extension={enabled:true,ui_schema:{'ui:projectArtifacts':rules}} as unknown as ExtensionManifest;
 const record={state:'COMPLETED',extension_id:'occupation',outputs:[{path:'occupation.json',available:true}],sources:[]} as unknown as Analysis;
 assert.deepEqual(analysisConsumers(record,[extension]).map(c=>c.rule.field),['occupation']);
});
