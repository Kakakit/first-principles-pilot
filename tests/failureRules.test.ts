import test from 'node:test';
import assert from 'node:assert/strict';
import {needsFailureReview,grantError,newPlan,selectedRules,type Selection,groupRows,moveRule,newRule,describeRule,type MatchRow} from '../src/failureRules.ts';
import {normalizeLocation} from '../src/navigationHistory.ts';

test('single run review stays hidden on normal history and remains available on exceptions',()=>{
 const run={state:'COMPLETED',job_id:'123',evidence:{ediff_source:'OSZICAR_NUMERIC',ediff_reached:true,ionic_converged:false}};
 assert.equal(needsFailureReview(run,'scf'),false);
 assert.equal(needsFailureReview({state:'COMPLETED'},'relax'),false);
 assert.equal(needsFailureReview({state:'PREPARED'},'scf'),false);
 assert.equal(needsFailureReview({...run,path_schema:'fpilot.external-vasp.v1'},'relax'),false);
 assert.equal(needsFailureReview(run,'relax'),true);
 const electronic={...run,evidence:{...run.evidence,ediff_reached:false}};
 assert.equal(needsFailureReview(electronic,'scf'),true);
 assert.equal(needsFailureReview(electronic,'dos'),false);
 assert.equal(needsFailureReview({state:'FAILED'},'scf'),true);
 assert.equal(needsFailureReview({state:'UNKNOWN'},'scf'),true);
});

test('ordered rules keep distinct identities and original plan when reordered',()=>{
 const a=newRule(),b=newRule(),c=newRule(),plan=[a,b,c];
 assert.notEqual(a.id,b.id);
 assert.deepEqual(moveRule(plan,0,2),[b,c,a]);
 assert.deepEqual(moveRule(plan,2,0),[c,a,b]);
 assert.deepEqual(plan,[a,b,c]);
 assert.equal(moveRule(plan,-1,0),plan);
});
test('review shows exact changes, reminders do not promise a retry',()=>{
 const r=newRule();r.patch='NELM=150';r.walltime='12:00:00';r.cores=48;
 assert.match(describeRule(r),/NELM=150.*48 核.*12:00:00/);
 assert.equal(describeRule({...r,action:'notify'}),'仅提醒');
});
test('monitor groups identical causes without merging individual attempts',()=>{
 const a:MatchRow={reason:'收敛证据不足',stage:'scf',decision:'manual',item_id:'1',label:'SCF',state:'COMPLETED'};
 const groups=groupRows([a,{...a,item_id:'2'},{...a,item_id:'3',reason:'未知'}]);
 assert.deepEqual(groups.map(([,rows])=>rows.map(r=>r.item_id)),[['1','2'],['3']]);
});
test('problem notebook navigation preserves source attempt',()=>{
 const location=normalizeLocation({page:'settings',section:'failure-rules',focus:'failure-seed-123'});
 assert.equal(location.section,'failure-rules');
 assert.equal(location.focus,'failure-seed-123');
});


test('consent is limited to one plan and requires explicit bounded choices',()=>{
 const plan=newPlan(),rule=newRule();plan.rules=[rule];
 const selection:Selection={id:'scan',plan};
 assert.equal(grantError(selection,'scan'),'');
 const a=selection.automatic={confirm:true,priority:'original',rule_ids:[] as string[],threshold:2,budget:1,allow_restart:false};
 assert.match(grantError(selection,'scan'),/至少/);
 assert.equal(grantError(selection,'other'),'');
 a.rule_ids=[rule.id];assert.equal(grantError(selection,'scan'),'');
 a.budget=0;assert.match(grantError(selection,'scan'),/追加/);
 a.budget=1;a.threshold=1;assert.match(grantError(selection,'scan'),/阈值/);
 a.threshold=3;rule.action='notify';assert.match(grantError(selection,'scan'),/重新选择/);
});

test('checkpoint reuse requires separate consent and preserves plan precedence',()=>{
 const plan=newPlan(),first=newRule(),last=newRule();
 first.stage=last.stage='wannier90';first.restart='checkpoint';plan.rules=[first,last];
 const value:Selection={id:'x',plan,automatic:{confirm:true,priority:'recovery',rule_ids:[last.id,first.id],budget:30,threshold:4,allow_restart:false}};
 assert.match(grantError(value,'x'),/复用/);
 assert.deepEqual(selectedRules(plan,value.automatic!),[first,last]);
 value.automatic!.allow_restart=true;assert.equal(grantError(value,'x'),'');
});
