import test from 'node:test';
import assert from 'node:assert/strict';
import {makeStep,newProject,parseWorkspace,type Project} from '../src/model';
import {copyToNodes,sourceIssue,sourceRuns} from '../src/copyToNodes';
import {extensionDraftKey,extensionDrafts,cardOptions,analysisPreset} from '../src/analysisPreset';
import {memberOf} from '../src/structureBatch';
import type {ExtensionManifest} from '../src/extensionModel';

function sample(){
  const project=newProject('批量复制',true);
  const template=project.nodes[4];
  const sources=Array.from({length:50},(_,i)=>{
    const node=makeStep('scf',{x:40,y:i*220});
    node.data.batchMember={batch:'B',member:String(i),name:'材料 '+i};
    project.nodes.push(node);
    return node;
  });
  return {project,template,sources};
}
const reload=(p:Project)=>parseWorkspace(JSON.stringify({activeId:p.id,projects:[p]})).projects[0];
test('50 independent copies keep parent membership and portable settings across reload',()=>{
  const {project,template,sources}=sample();
  template.data.parameters={values:{ENCUT:'520'},moments:{Si1:'5'},confirmed_custom_tags:['TAG']};
  template.data.inputDraft={grid:'6 6 6',poscar_text:'x',potcar_id:'old',path_source_attempt_id:'obs'};
  template.data.sourceDraft={mode:'upstream',files:'charge',attempt_id:'old',scan_case_id:'c'};
  template.data.comparisonBaseline={nodeId:'old',attemptId:'old'};
  const before=structuredClone(project);
  const result=copyToNodes(project,template.id,sources.map(n=>({id:n.id})));
  assert.deepEqual(project,before);
  const saved=reload(result.project);
  assert.equal(saved.edges.length,project.edges.length+50);
  const ids=new Set(saved.nodes.map(n=>n.id));
  assert.equal(ids.size,saved.nodes.length);
  for(const [i,node] of saved.nodes.slice(-50).entries()){
    assert.deepEqual(memberOf(node),memberOf(sources[i]));
    assert.deepEqual(saved.edges.filter(e=>e.target===node.id).map(e=>e.source),[sources[i].id]);
    assert.deepEqual(node.data.parameters,{values:{ENCUT:'520'}});
    assert.deepEqual(node.data.inputDraft,{grid:'6 6 6'});
    assert.deepEqual(node.data.sourceDraft,{mode:'upstream',files:'charge'});
    assert.equal(node.data.comparisonBaseline,undefined);
    assert.equal(node.data.stageSequence,5);
  }
  result.added[0].data.parameters!.values.ENCUT='550';
  assert.equal(result.added[1].data.parameters!.values.ENCUT,'520');
  assert.equal(new Set(result.added.map(n=>JSON.stringify(n.position))).size,50);
});
test('invalid or mixed targets fail without modifying any source and limits are enforced',()=>{
  const {project,template,sources}=sample();
  const good={id:sources[0].id};
  const before=structuredClone(project);
  for(const bad of [good,{id:project.nodes[1].id},{id:template.id},{id:'missing'}]){
    assert.throws(()=>copyToNodes(project,template.id,[good,bad]));
    assert.deepEqual(project,before);
  }
  assert.throws(()=>copyToNodes({...project,edges:Array(2000).fill(project.edges[0])},template.id,[good]),/上限/);
  assert.throws(()=>copyToNodes({...project,nodes:[...project.nodes,...Array(445).fill(sources[0])]},template.id,[good]),/上限/);
  const legacy={...project,stagePolicy:undefined};
  const seq=copyToNodes(legacy,template.id,sources.slice(0,2).map(n=>({id:n.id}))).added;
  assert.equal(seq[1].data.stageSequence,seq[0].data.stageSequence+1);
});
test('analysis templates never transfer files, reports, old attempts or incompatible runs',()=>{
  const {project,sources}=sample();
  const card=makeStep('analysis');
  card.data.extensionId='test';
  card.data.analysisBinding={resultId:'stale',attemptId:'old',runIds:['stale'],reports:{wf:{nodeId:'a',analysisId:'b',path:'file'}}};
  project.nodes.push(card);
  const manifest={id:'test',version:'1',enabled:true,contexts:['attempt'],stages:['scf'],options_schema:{properties:{
    cutoff:{type:'number'},elements:{type:'array',items:{type:'string'}},weights:{type:'array',items:{type:'number'}},report:{type:'string'},file:{type:'string',format:'data-url'},path:{type:'string'}}},
    ui_schema:{elements:{'ui:options':{source_enum:'elements'}},'ui:projectArtifacts':[{field:'report'}]}} as ExtensionManifest;
  const key=extensionDraftKey(project.id,{kind:'attempt',attempt_id:'old'},card.id,'test');
  extensionDrafts.set(key,{test:{cutoff:6,elements:['Fe'],weights:[1,2],file:'data:old',path:'/old/data',report:'secret'}});
  const preset=analysisPreset(manifest,cardOptions(project.id,card)!);
  assert.deepEqual(preset.options,{cutoff:6,weights:[1,2]});
  const ctx={manifest,preset,sources:[{id:'new',node_id:sources[0].id,state:'COMPLETED',name:'x',stage:'scf',alias:'host'}]};
  const out=copyToNodes(project,card.id,[{id:sources[0].id,attemptId:'new'},{id:sources[1].id}],ctx);
  const [a,b]=reload(out.project).nodes.slice(-2);
  assert.deepEqual(a.data.analysisBinding,{attemptId:'new'});
  assert.equal(b.data.analysisBinding,undefined);
  assert.deepEqual(b.data.analysisPreset,preset);
  assert.equal(a.data.extensionId,'test');
  assert.throws(()=>copyToNodes(project,card.id,[{id:sources[1].id,attemptId:'new'}],ctx),/不匹配/);
  assert.match(sourceIssue(project,card,project.nodes[4],manifest),/不支持/);
  assert.throws(()=>copyToNodes(project,card.id,[{id:sources[0].id}],{}),/未安装/);
});
test('scan runs belong to the scan and must match its current stage and terminal state',()=>{
  const {project,sources}=sample();
  const scan=makeStep('scan'),card=makeStep('analysis');
  project.nodes.push(scan,card);
  const run={id:'case',owner_node_id:scan.id,node_id:sources[0].id,state:'COMPLETED',name:'case',stage:'scf',alias:'host'};
  const ctx={sources:[run,{...run,id:'other',stage:'dos'},{...run,id:'running',state:'RUNNING'}]};
  assert.deepEqual(sourceRuns(ctx,sources[0],project),[]);
  assert.deepEqual(sourceRuns(ctx,scan,project),[run]);
  const created=copyToNodes(project,card.id,[{id:scan.id,attemptId:run.id}],ctx);
  assert.deepEqual(created.added[0].data.analysisBinding,{attemptId:'case'});
  for(const attemptId of ['other','running'])assert.throws(()=>copyToNodes(project,card.id,[{id:scan.id,attemptId}],ctx),/不匹配/);
});
test('a blocked column uses nearby space without moving the existing cards',()=>{
  const project=newProject('排版',true);
  const parent=makeStep('scf',{x:0,y:0}),template=makeStep('dos',{x:300,y:80});
  project.nodes=[parent,template,makeStep('dos',{x:300,y:300})];project.edges=[];
  const {added}=copyToNodes(project,template.id,[{id:parent.id}]);
  assert.ok(added[0].position.y+174+24<=template.position.y);
  assert.deepEqual(template.position,{x:300,y:80});
});
