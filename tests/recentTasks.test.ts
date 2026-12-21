import test from 'node:test';
import assert from 'node:assert/strict';
import {taskTimeline} from '../src/recentTasks';

test('timeline follows dispatch, falls back to creation and never reorders by refresh time',()=>{
 const rows=[
  {id:'new',state:'RUNNING',created_at:'2025-01-01',dispatch_started_at:'2026-01-01T09:00:00+08:00'},
  {id:'old',state:'COMPLETED',created_at:'2026-01-01T00:59:59Z',updated_at:'2026-12-01'},
  {id:'draft',state:'PREPARED',created_at:'2026-02-01'}
 ];
 const groups=taskTimeline(rows);
 assert.deepEqual(groups.recent,[rows[0],rows[1]]);
 assert.deepEqual(groups.draft,[rows[2]]);
 assert.deepEqual(groups.active,[rows[0]]);
});
test('status groups retain each attempt, including failures without a job number',()=>{
 const states=['FAILED','UNKNOWN','CANCELLED','COMMAND_RUNNING','COMMAND_EXITED','HELD','BLOCKED'];
 const rows=states.map((state,i)=>({id:String(i),node_id:'scf',state}));
 const groups=taskTimeline(rows);
 assert.deepEqual(groups.failed,[rows[0]]);
 assert.deepEqual(groups.active,[rows[3],rows[5]]);
 assert.deepEqual(groups.review,[rows[1],rows[6]]);
 assert.deepEqual(groups.cancelled,[rows[2]]);
 assert.deepEqual(groups.done,[rows[4]]);
 assert.equal(groups.recent.length,rows.length);
});
