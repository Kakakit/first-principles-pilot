import test from 'node:test';
import assert from 'node:assert/strict';
import {makeStep,newProject} from '../src/model';
import {approved,attachReceipts,batchCards,prepareCard,type Catalog,type Review} from '../src/batchAnalysis';
import {extensionDraftKey,extensionDrafts} from '../src/analysisPreset';
import type {ExtensionManifest} from '../src/extensionModel';

function scene(){
  const p=newProject('batch'),card=makeStep('analysis'),source=makeStep('scf');
  const member={batch:'batch',member:'Si',name:'Si'};
  card.data.extensionId='x';card.data.batchMember=member;source.data.batchMember=member;
  card.data.analysisPreset={extensionId:'x',version:'1',options:{threshold:0.1,file:'data:old'}};
  p.nodes.push(source,card);p.edges.push({source:source.id,target:card.id,id:'edge'});
  const manifest={id:'x',version:'1',name:'X',enabled:true,contexts:['attempt'],stages:['scf'],sources:{min:1,max:2},
    execution:{locations:['local','ssh']},ui_schema:{},options_schema:{type:'object',properties:{threshold:{type:'number',default:1},file:{type:'string',format:'data-url'}}}} as ExtensionManifest;
  const catalog:Catalog={packages:[manifest],environment:{local:{python:'/local'},runtimes:{demo:{python:'/cluster'}},overrides:{}},receipts:{},
    attempts:[{id:'a',node_id:source.id,stage:'scf',alias:'demo',name:'test',state:'COMPLETED'}]};
  return {p,card,source,manifest,catalog};
}
test('only completed same-member runs qualify, ambiguous runs never choose latest or replace a pin',()=>{
  const {p,card,source,catalog}=scene();
  const row=catalog.attempts[0];
  catalog.attempts.push({...row,id:'running',state:'RUNNING'},{...row,id:'other',owner_node_id:'scan'},{...row,id:'diff',stage:'dos'});
  const planned=prepareCard(p,card,catalog).request!;
  assert.deepEqual(planned.options,{threshold:0.1});
  assert.equal(planned.sources[0].attempt_id,'a');assert.equal(planned.runtime_python,'/cluster');
  catalog.attempts.push({...row,id:'b'});
  assert.match(prepareCard(p,card,catalog).reason,/多次/);
  assert.equal(prepareCard(p,card,catalog,{attempt:'b',location:'local'}).request?.runtime_python,'/local');
  card.data.analysisBinding={attemptId:'removed'};
  assert.equal(prepareCard(p,card,catalog,{attempt:'a'}).request,undefined);
  assert.deepEqual(batchCards(p,'batch',[]),[card]);
  assert.deepEqual(batchCards(p,'',[source.id,card.id]),[card]);
});
test('configured form, file choice, source order and Python override match the single-card draft',()=>{
  const {p,card,catalog,manifest}=scene();
  card.data.analysisBinding={attemptId:'a'};
  const key=extensionDraftKey(p.id,{kind:'attempt',attempt_id:'a'},card.id,'x');
  extensionDrafts.set(key,{x:{threshold:0.2}});
  extensionDrafts.set(key+':location','local');
  extensionDrafts.set(key+':files',{'0':{structure:'POSCAR'}});
  catalog.environment.overrides.x={local:'/override'};
  manifest.sources.min=2;
  assert.match(prepareCard(p,card,catalog).reason,/补选/);
  catalog.attempts.push({...catalog.attempts[0],id:'extra',node_id:'elsewhere'});
  extensionDrafts.set(key+':extra',['extra']);
  const req=prepareCard(p,card,catalog).request!;
  assert.deepEqual(req.sources.map(r=>r.attempt_id),['a','extra']);
  assert.equal(req.sources[0].files.structure,'POSCAR');
  assert.equal(req.options.threshold,0.2);assert.equal(req.runtime_python,'/override');
  extensionDrafts.set(key+':alias','elsewhere');
  assert.match(prepareCard(p,card,catalog,{location:'ssh'}).reason,/服务器不一致/);
  assert.equal(prepareCard(p,card,catalog).request?.alias,'');
  manifest.ui_schema['ui:projectArtifacts']=[{field:'input',title:'参考',path:'a.json'}];
  assert.match(prepareCard(p,card,catalog).reason,/报告/);
});
test('legacy report files and switches stay out of single and batch options',async()=>{
  const {p,card,catalog,manifest}=scene();
  const {analysisOptions,analysisFormSchema}=await import('../src/analysisPreset');
  manifest.ui_schema['ui:projectArtifact']={field:'file',auto_when:'auto'};
  manifest.options_schema.properties.auto={type:'boolean',default:true};
  manifest.options_schema.additionalProperties=false;
  manifest.options_schema.required=['auto'];
  const draft={threshold:0,auto:true,file:'data:legacy'};
  const key=extensionDraftKey(p.id,{kind:'attempt',attempt_id:'a'},card.id,'x');
  extensionDrafts.set(key,{x:draft});
  const options=analysisOptions(manifest,undefined,draft);
  assert.deepEqual(options,{threshold:0,auto:false});
  const schema=analysisFormSchema(manifest,[]);
  assert.equal(schema.properties.file,undefined);
  assert.equal(schema.properties.auto.const,false);
  assert.equal(manifest.options_schema.properties.auto.default,true);
  assert.ok(Object.keys(options).every(key=>key in schema.properties));
  assert.deepEqual(prepareCard(p,card,catalog).request?.options,options);
  assert.equal(draft.auto,true);
  card.data.analysisBinding={report:{analysisId:'old',path:'x',nodeId:'up'}};
  assert.match(prepareCard(p,card,catalog).reason,/旧版报告/);
  card.data.analysisBinding=undefined;
  const parent=makeStep('analysis');
  p.nodes.push(parent);p.edges.push({source:parent.id,target:card.id,id:'legacy'});
  assert.equal(prepareCard(p,card,catalog).request,undefined);
});
test('only explicitly approved previews can launch; existing and uncertain receipts cannot start again',()=>{
  const {p,card,catalog}=scene();
  for(const status of ['NOT_APPLICABLE','BLOCKED','CHECK_ERROR','UNKNOWN','COMPLETED']){
    assert.equal(approved({status,preview_id:'x',review_id:'y'} as Review),false);
  }
  assert.equal(approved({status:'APPLICABLE',preview_id:'x'} as Review),false);
  assert.equal(approved({status:'BASIC',preview_id:'x',review_id:'y'} as Review),true);
  catalog.receipts[card.id]={state:'UNKNOWN'};
  assert.equal(prepareCard(p,card,catalog).request,undefined);
  assert.equal(attachReceipts(p,catalog.receipts),p);
  const receipts={[card.id]:{state:'QUEUED',analysis_id:'new',attempt_id:'a',extension_id:'x'}};
  const next=attachReceipts(p,receipts);
  assert.deepEqual(next.nodes.at(-1)!.data.analysisBinding,{attemptId:'a',resultId:'new',runIds:['new']});
  assert.equal(attachReceipts(next,receipts),next);
  assert.equal(card.data.analysisBinding,undefined);
  card.data.analysisBinding={runIds:['old']};
  assert.equal(attachReceipts(p,receipts),p);
});

test('a remote source without a registered runtime uses local Python only when allowed',()=>{
 const {p,card,catalog,manifest}=scene();
 catalog.environment.runtimes={other:{python:'/elsewhere',inherited:true}};
 manifest.execution.preferred_location='ssh';
 const local=prepareCard(p,card,catalog);
 assert.equal(local.reason,'');assert.equal(local.request?.location,'local');
 assert.equal(local.request?.alias,'');assert.equal(local.request?.runtime_python,'/local');
 assert.match(prepareCard(p,card,catalog,{location:'ssh'}).reason,/Python/);
 manifest.execution.locations=['ssh'];
 assert.match(prepareCard(p,card,catalog).reason,/Python/);
});
