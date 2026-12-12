import {test} from 'node:test';
import assert from 'node:assert/strict';
import {moveLayoutItem,stageModules,withoutModule,type Library} from '../src/parameterModules';

const base:Library={
 modules:[{id:'mine',name:'常用',tags:['ENCUT','PREC']}],fields:{},
 stages:{dos:{shown:['mine'],hidden:['2'],members:{'0':['ENCUT','EDIFF','NELM']}},scf:{shown:['mine'],hidden:[]}}
};

test('mixed module order survives hiding and restoring a group, scoped to a stage',()=>{
 const next=moveLayoutItem(base,'dos',{id:'mine'},{id:'system:3',after:true});
 assert.deepEqual(stageModules(next,'dos').filter(m=>m.visible).map(m=>m.id),
  ['system:0','system:3','mine','system:1','system:4','system:5']);
 next.stages.dos.hidden=[];
 assert.equal(stageModules(next,'dos')[3].id,'system:2');
 assert.deepEqual(stageModules(next,'scf'),stageModules(base,'scf'));
});

test('moving across modules deduplicates the destination and retains stage independence',()=>{
 const next=moveLayoutItem(base,'dos',{id:'system:0',tag:'ENCUT'},{id:'mine',tag:'PREC',after:true});
 const saved:Library=JSON.parse(JSON.stringify(next));
 assert.deepEqual(stageModules(saved,'dos')[0].tags,['PREC','ENCUT']);
 assert.deepEqual(stageModules(saved,'dos')[1].tags,['EDIFF','NELM']);
 assert.deepEqual(stageModules(saved,'scf')[0].tags,['ENCUT','PREC']);
 const moved=moveLayoutItem(saved,'dos',{id:'mine',tag:'PREC'},{id:'mine',tag:'ENCUT',after:true});
 assert.deepEqual(stageModules(moved,'dos')[0].tags,['ENCUT','PREC']);
 const cleaned=withoutModule(moved,'mine');
 assert.equal(cleaned.stages.dos.members?.['custom:mine'],undefined);
 assert.deepEqual(base.stages.dos.members?.['0'],['ENCUT','EDIFF','NELM']);
});
