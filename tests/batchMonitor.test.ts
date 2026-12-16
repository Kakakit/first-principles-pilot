import {test} from 'node:test';
import assert from 'node:assert/strict';
import {batchOverview,matchesMonitor,type MonitoredStep} from '../src/batchMonitorState.ts';

const make=(id:string,extra:Partial<MonitoredStep>={}):MonitoredStep=>({
  node_id:id,member_id:id,stage:'scf',label:id+' · SCF',state:'PENDING',...extra,
});

test('batch counts each frozen step once, honoring job receipts and dependency blocks',()=>{
  const steps=[
    make('a',{state:'BLOCKED',attempt_id:'original',attempt_state:'UNKNOWN',waiting_kind:'QUOTA'}),
    make('b',{state:'BLOCKED',parent_id:'a',member_id:'a',stage:'dos'}),
    make('c',{state:'PREPARED',attempt_state:'RUNNING',waiting_kind:'CAPACITY',waiting_reason:'旧备注'}),
    make('d',{attempt_state:'QUEUED',job_id:'123.node01',waiting_kind:'QUOTA'}),
    make('e',{state:'PREPARED',attempt_state:'PREPARED',waiting_kind:'QUOTA'}),
    make('f',{waiting_kind:'CAPACITY',waiting_reason:'等待节点'}),
    make('g',{state:'DONE',attempt_state:'COMPLETED'}),
    make('h',{state:'RUNNING',attempt_state:'COMPLETED'}),
    make('i',{state:'BLOCKED',attempt_state:'COMPLETED',blocker:'未收敛'}),
  ];
  const {counts,rows}=batchOverview(steps,{a:'FeCr₂O₄'},'ACTIVE');
  assert.deepEqual(counts,{attention:2,running:1,queue:1,quota:1,resource:1,upstream:1,pending:1,done:1});
  assert.equal(rows[0].phase,'回执待核查');
  assert.equal(rows[1].phase,'上游阻塞');
  assert.equal(rows[2].reason,undefined);
  assert.equal(rows[7].phase,'待审核');
  assert.equal(rows[8].reason,'未收敛');
  assert.deepEqual(rows.filter(r=>matchesMonitor(r,'attention','scf','fecr')).map(r=>r.step.attempt_id),['original']);
  assert.equal(rows.filter(r=>matchesMonitor(r,'all','','123.NODE')).length,1);
  assert.equal(rows.filter(r=>matchesMonitor(r,'resource','dos','等待节点')).length,0);
  assert.equal(batchOverview([make('pool',{waiting_reason:'等待候选节点'})],{},'ACTIVE').counts.resource,1);
});

test('pause keeps submitted work visible and separates stopped dispatch from waiting',()=>{
  const batch=[make('root',{attempt_state:'RUNNING'}),make('child',{parent_id:'root'}),make('waiting',{waiting_kind:'QUOTA'})];
  assert.deepEqual(batchOverview(batch,{},'PAUSED').rows.map(r=>r.phase),['运行中','已暂停','已暂停']);
  assert.deepEqual(batchOverview(batch,{},'ACTIVE').rows.map(r=>r.phase),['运行中','等待上游','等待额度']);
});

test('50 members with identical names keep 150 separate node identities',()=>{
  const members=Object.fromEntries(Array.from({length:50},(_,i)=>[String(i),'POSCAR']));
  const steps=Object.keys(members).flatMap(member_id=>['relax','scf','dos'].map(stage=>
    make(member_id+stage,{stage,member_id,state:stage==='relax'?'DONE':'PENDING'})));
  const {rows,counts}=batchOverview(steps,members,'ACTIVE');
  const hits=rows.filter(r=>matchesMonitor(r,'pending','dos','poscar'));
  assert.equal(new Set(hits.map(r=>r.step.member_id)).size,50);
  assert.equal(rows.length,150);
  assert.equal(counts.done,50);
});
