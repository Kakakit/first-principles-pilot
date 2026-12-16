import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {makeStep,newProject,parseWorkspace,uid} from '../src/model';
import {templateRoute,instantiateBatch,routeTo,analysisCalculationIds,memberOf} from '../src/structureBatch';
import type {ExtensionManifest} from '../src/extensionModel';
import {readAnalysisTemplates} from '../src/analysisTemplate';

const structure=JSON.parse(fs.readFileSync(new URL('./fixtures/Si.structure.json',import.meta.url),'utf8'));
const files=Array.from({length:50},(_,i)=>({structure,name:'Si-'+i}));
const manifest={id:'x',enabled:true,version:'1',ui_schema:{},options_schema:{properties:{value:{type:'number'},file:{type:'string',format:'data-url'}}}} as ExtensionManifest;
const preset={extensionId:'x',version:'1',options:{value:0.35,file:'data:old'}};
function example(){
  const project=newProject('route',true);
  const [root,relax,scf,,dos]=project.nodes;
  const a=makeStep('analysis'),b=makeStep('analysis'),c=makeStep('analysis');
  project.nodes.push(c,b,a);
  const edge=(source:string,target:string)=>({id:uid(),source,target});
  project.edges.push(edge(scf.id,a.id),edge(dos.id,b.id),edge(scf.id,c.id),edge(dos.id,c.id));
  for(const [i,n] of [a,b,c].entries()){
    n.data.label='analysis-'+i;n.data.extensionId='x';n.data.analysisPreset=preset;
    n.data.analysisBinding={attemptId:'old',resultId:'old-result',runIds:['old-result']};
  }
  const selection=[...routeTo(project,c.id),a.id,b.id];
  return {project,selection,root,relax,scf,dos,a,b,c,edge};
}
test('50 members preserve the original analysis branches and multiple direct calculation inputs without a single cross-member pin',()=>{
  const {project,selection,scf,dos,a,b,c}=example(),before=structuredClone(project);
  const route=templateRoute(project,selection.reverse());
  assert.equal(route.chain.length,7);assert.equal(route.edges.length,7);
  const result=instantiateBatch(project,selection,files,new Map([[a.id,{manifest,preset}]]));
  assert.deepEqual(project,before);
  const saved=parseWorkspace(JSON.stringify({activeId:result.id,projects:[result]})).projects[0];
  const added=saved.nodes.slice(project.nodes.length),edges=saved.edges.slice(project.edges.length);
  assert.equal(added.length,350);assert.equal(edges.length,350);
  assert.equal(new Set(added.map(n=>JSON.stringify(n.position))).size,350);
  for(const [index,file] of files.entries()){
    const nodes=added.slice(index*7,index*7+7);
    const of=(id:string)=>nodes[route.chain.findIndex(n=>n.id===id)];
    assert.ok(nodes.every(n=>memberOf(n)?.name===file.name&&memberOf(n)?.member===memberOf(nodes[0])?.member));
    assert.deepEqual(edges.slice(index*7,index*7+7).map(e=>[e.source,e.target]),route.edges.map(e=>[of(e.source).id,of(e.target).id]));
    for(const n of [of(a.id),of(b.id),of(c.id)]){
      assert.equal(n.data.analysisBinding,undefined);
      assert.equal(n.data.extensionId,'x');
    }
    assert.deepEqual(of(a.id).data.analysisPreset?.options,{value:0.35});
    assert.equal(of(b.id).data.analysisPreset,undefined);
    assert.deepEqual(analysisCalculationIds(saved,of(c.id)),new Set([of(scf.id).id,of(dos.id).id]));
  }
  const presets=result.nodes.slice(project.nodes.length).filter(n=>n.data.analysisPreset);
  presets[0].data.analysisPreset!.options.value=7;
  assert.equal(presets[1].data.analysisPreset!.options.value,0.35);
});
test('incomplete, cyclic or over-capacity routes cannot partially append cards',()=>{
  const {project,selection,b,c,edge,root,scf,relax,a}=example();
  const before=structuredClone(project);
  assert.throws(()=>templateRoute(project,selection.filter(id=>id!==scf.id)),/选齐/);
  assert.throws(()=>templateRoute({...project,edges:[...project.edges,edge(c.id,a.id)]},selection),/旧版报告/);
  assert.throws(()=>templateRoute({...project,edges:[...project.edges,edge(root.id,a.id)]},selection),/后处理/);
  assert.throws(()=>instantiateBatch({...project,edges:[...project.edges,...Array(1980).fill(edge(root.id,'outside'))]},selection,files.slice(0,2)),/2000/);
  const route=templateRoute(project,[a.id,scf.id,relax.id]);
  assert.deepEqual(route.chain.map(n=>n.id),[root.id,relax.id,scf.id,a.id]);
  assert.deepEqual(project,before);
});
test('only direct calculations feed independent copies and disconnected batch cards stay unbound',()=>{
  const {project,selection,scf,c,edge}=example();
  project.edges=project.edges.filter(e=>e.target!==c.id||e.source===scf.id);
  const next=instantiateBatch(project,selection,files.slice(0,2));
  const added=next.nodes.slice(project.nodes.length);
  const consumer=added.find(n=>n.data.label==='Si-0 · analysis-2')!;
  const direct=added.find(n=>n.data.kind==='scf')!;
  const other=added.findLast(n=>n.data.kind==='scf')!;
  assert.deepEqual(analysisCalculationIds(next,consumer),new Set([direct.id]));
  next.edges=next.edges.filter(e=>e.target!==consumer.id);
  next.edges.push(edge(other.id,consumer.id));
  assert.deepEqual(analysisCalculationIds(next,consumer),new Set());
  assert.equal(analysisCalculationIds(project,makeStep('analysis')),undefined);
});
test('old report chains reopen without automatic rewiring or inherited calculation choices',()=>{
  const {project,selection,a,c,edge}=example();
  project.edges=project.edges.filter(e=>e.target!==c.id);
  project.edges.push(edge(a.id,c.id));
  c.data.analysisBinding!.report={nodeId:a.id,analysisId:'old-result',path:'wf.json'};
  const before=structuredClone(project);
  assert.deepEqual(analysisCalculationIds(project,c),new Set());
  assert.throws(()=>instantiateBatch(project,selection,files.slice(0,1)),/旧版报告/);
  assert.deepEqual(project,before);
  project.edges.pop();
  assert.throws(()=>templateRoute(project,selection),/旧版报告/);
});
test('batched template lookups deduplicate records, filter data URLs and never borrow options from a different version',async t=>{
  const {project,a,b,c}=example();
  c.data.analysisBinding={resultId:'other'};delete c.data.analysisPreset;
  const paths:string[]=[];
  t.mock.method(globalThis,'fetch',async(url:string)=>{
    paths.push(url);
    return Response.json(url.endsWith('packages')?{packages:[manifest]}:{analyses:[
      {id:'old-result',extension_id:'x',manifest,options:{value:0.72,file:'data:old'}},
      {id:'other',extension_id:'x',manifest:{...manifest,version:'2'},options:{value:0.25}}
    ]});
  });
  const templates=await readAnalysisTemplates(project.id,[a,b,c],new AbortController().signal);
  assert.equal(paths.length,2);
  assert.ok(paths.some(p=>p.endsWith('ids=old-result,other')));
  for(const card of [a,b])assert.deepEqual(templates.get(card.id)?.preset?.options,{value:0.72});
  assert.equal(templates.get(c.id)?.preset,undefined);
  assert.match(templates.get(c.id)!.warning!,/版本/);
});
