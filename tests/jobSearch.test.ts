import test from 'node:test';
import assert from 'node:assert/strict';
import {jobLocation,jobQuery} from '../src/jobSearch';
import type {Project} from '../src/model';

const projects=['a','b'].map(id=>({id,name:id,nodes:['scf','scan','wannier90'].map(kind=>({id:kind,data:{label:kind,kind}}))})) as Project[];
const job={id:'history',project_id:'b',node_id:'scf',job_id:'25301',state:'RUNNING'};
test('job navigation preserves the project, owner and exact attempt',()=>{
 assert.deepEqual(jobLocation(projects,job)?.route,{page:'run',projectId:'b',nodeId:'scf',attemptId:'history',runScope:'node'});
 assert.equal(jobLocation(projects,{...job,state:'COMPLETED'})?.route.page,'results');
 for(const owner_node_id of ['scan','wannier90']){
  const route=jobLocation(projects,{...job,owner_node_id})?.route;
  assert.equal(route?.nodeId,owner_node_id);
  assert.equal(route?.page,'results');
 }
 assert.equal(jobLocation(projects,{...job,project_id:'removed'}),null);
 assert.equal(jobLocation(projects,{...job,node_id:'removed'}),null);
});
test('job number queries accept pasted scheduler IDs and masks',()=>{
 for(const id of ['253','253xx','253*','25307.server','25307_3','253[4].pbs'])assert.equal(jobQuery(' #'+id+' '),id);
 assert.equal(jobQuery(' '),'');
 assert.equal(jobQuery('没有作业号'),'');
});
