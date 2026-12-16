import {test} from 'node:test';
import assert from 'node:assert/strict';
import {comparisonRuns,removeAnalysisRun,cardRunIds} from '../src/analysisCards';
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
 assert.equal(canConnect(p.nodes,[],a.id,b.id),false);
 p.edges.push({id:'legacy',source:a.id,target:b.id});
 const reopened=parseWorkspace(JSON.stringify({activeId:p.id,projects:[p]})).projects[0];
 assert.deepEqual(reopened.edges,p.edges);
 assert.equal(canConnect(p.nodes,[{source:a.id,target:b.id,id:'edge'}],b.id,a.id),false);
 assert.equal(canConnect(p.nodes,[],a.id,scf.id),false);
 assert.deepEqual(parseWorkspace(JSON.stringify({activeId:p.id,projects:[p]})).projects[0].nodes[2].data.analysisBinding,b.data.analysisBinding);
 assert.equal(copyDraftNode(p,b).data.analysisBinding,undefined);
});
test('opening a later run retains the original card history without duplicate references',async()=>{
 const {cardRunIds}=await import('../src/analysisCards');
 const legacy={resultId:'old'};
 assert.deepEqual(cardRunIds(legacy,'new'),['old','new']);
 assert.deepEqual(cardRunIds({runIds:['old','new'],resultId:'new'},'old'),['old','new']);
});

test('compact placement avoids siblings',async()=>{
 const {analysisPosition}=await import('../src/analysisCards');
 const parent=makeStep('scf',{x:30,y:20});
 const first=makeStep('analysis',analysisPosition([parent],parent));
 const second=analysisPosition([first,parent],parent);
 assert.equal(second.x,parent.position.x);
 assert.ok(second.y>=first.position.y+56);

});

test('removing a run drops all references, falls back to the previous run and preserves the source',()=>{
 const project=newProject('test'),a=makeStep('analysis'),b=makeStep('analysis');
 a.data.analysisBinding={attemptId:'source',resultId:'failed',runIds:['first','failed']};
 b.data.analysisBinding={resultId:'first',runIds:['failed','first']};
 project.nodes=[a,b];
 const initial={projects:[project],activeId:project.id};
 const next=removeAnalysisRun(initial,'failed');
 for(const node of next.projects[0].nodes){
  assert.deepEqual(cardRunIds(node.data.analysisBinding),['first']);
  assert.equal(node.data.analysisBinding?.resultId,'first');
 }
 assert.equal(removeAnalysisRun(next,'failed'),next);
 const cleared=removeAnalysisRun(next,'first').projects[0].nodes[0].data.analysisBinding;
 assert.deepEqual(cardRunIds(cleared),[]);
 assert.equal(cleared?.attemptId,'source');
 assert.equal(a.data.analysisBinding.resultId,'failed');
});
