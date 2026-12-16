import test from 'node:test';
import assert from 'node:assert/strict';
import {setupItems} from '../src/setupProgress';
import {emptySettings} from '../src/submissionDefaults';
import type {RegisteredProfile} from '../src/executionUi';
import {locationFromHash,locationHash,normalizeLocation} from '../src/navigationHistory';

const profile={alias:'alpha',scheduler:'pbs',selectable:true,runtime_source:'script',runtime_complete:false} as RegisteredProfile;
const proof={alias:'alpha',root:'/scratch/work',checkedAt:'2026-12-16T00:00:00Z'};
const settings={...emptySettings,workspace_root:proof.root,defaults:{'alpha:vasp_std':'s1'}};
const script={alias:'alpha',id:'s1',name:'job',scheduler:'pbs',program:'vasp_std',source:'job.sh'};
test('fresh setup permits independent POTCAR setup and only counts indexed entries',()=>{
 assert.deepEqual(setupItems(undefined,{},emptySettings,undefined,[],0).map(x=>x.done),[false,false,false,false]);
 assert.deepEqual(setupItems(undefined,{},emptySettings,undefined,[],2).map(x=>x.done),[false,false,false,true]);
});
test('check is scoped to the selected host and saved root',()=>{
 assert.ok(setupItems(profile,{},settings,proof,[script],1).every(x=>x.done));
 assert.deepEqual(setupItems({...profile,alias:'beta'},{},settings,proof,[script],1).map(x=>x.done),[false,false,false,true]);
 assert.deepEqual(setupItems(profile,{},{...settings,workspace_root:'/new'},proof,[script],1).map(x=>x.done),[true,false,true,true]);
});
test('an imported script must be saved as a compatible default or a registered runtime must be complete',()=>{
 const ready=(scripts:typeof script[])=>setupItems(profile,{},settings,proof,scripts,1)[2].done;
 for(const change of [{id:'other'},{scheduler:'slurm'},{alias:'beta'},{program:'wannier90'}])assert.equal(ready([{...script,...change}]),false);
 assert.equal(ready([]),false);
 assert.equal(setupItems(profile,{},emptySettings,proof,[script],1)[2].done,false);
 assert.equal(setupItems({...profile,runtime_source:'registered',runtime_complete:true},{},emptySettings,proof,[],1)[2].done,true);
});
test('checklist and targeted server settings survive history round trips',()=>{
 for(const destination of [{section:'setup'},{section:'server',focus:'setup-scripts',alias:'alpha',program:'vasp_std'}]){
  const route=normalizeLocation({page:'settings',...destination});
  assert.equal(route.section,destination.section);
  assert.deepEqual(locationFromHash(locationHash(route)),route);
 }
});
