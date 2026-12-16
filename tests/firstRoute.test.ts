import test from 'node:test';
import assert from 'node:assert/strict';
import {makeStep,newProject} from '../src/model';
import {firstRoute} from '../src/firstRoute';

test('first calculation follows the chosen structure, never reuses a different branch',()=>{
 const project=newProject('guide'),a=project.nodes[0],b=makeStep('structure'),scf=makeStep('scf'),relax=makeStep('relax');
 project.nodes.push(b,scf,relax);
 project.edges.push({id:'a',source:a.id,target:scf.id},{id:'b',source:b.id,target:relax.id});
 assert.equal(firstRoute(project,a.id).connected,true);
 assert.equal(firstRoute(project,b.id,scf.id).calculation,undefined);
 const next=makeStep('scf');
 project.nodes.push(next);
 assert.equal(firstRoute(project,b.id).calculation?.id,next.id);
 assert.equal(firstRoute(project,b.id).connected,false);
 project.edges.push({id:'c',source:b.id,target:next.id});
 assert.equal(firstRoute(project,b.id).connected,true);
 project.edges.pop();
 assert.equal(firstRoute(project,b.id).connected,false);
});
test('multiple direct SCFs respect current selection and loss of a node is recoverable',()=>{
 const project=newProject('guide'),input=project.nodes[0];
 const first=makeStep('scf'),second=makeStep('scf');
 project.nodes.push(first,second);
 project.edges=[first,second].map(n=>({id:n.id,source:input.id,target:n.id}));
 assert.equal(firstRoute(project,input.id,second.id).calculation?.id,second.id);
 project.nodes.pop();
 assert.equal(firstRoute(project,input.id,second.id).calculation?.id,first.id);
 project.nodes=[];project.edges=[];
 assert.equal(firstRoute(project).structure,undefined);
});
