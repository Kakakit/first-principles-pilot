import {test} from 'node:test';
import assert from 'node:assert/strict';
import {comparisonEvidence,difference,evidenceDetails} from '../src/contentEvidence';
test('input evidence separates a recorded identity, equality, difference and missing data',()=>{
 const a='a'.repeat(64),b='b'.repeat(64);
 assert.equal(comparisonEvidence([a]),'已记录');
 assert.equal(comparisonEvidence([a,a]),'一致');
 assert.equal(comparisonEvidence([a,b]),'有差异');
 assert.equal(comparisonEvidence([a,undefined]),'记录不足，无法比较');
 assert.equal(difference(a,b),'文件内容已变化');
 assert.equal(difference('520','600'),'520 → 600');
 const source={file:'POSCAR',sha256:a};assert.ok(!evidenceDetails(source).includes(a));assert.equal(source.sha256,a);
});

test('batch table renders captured evidence, exact links and a filtered UTF-8 CSV',async()=>{
 const {createElement}=await import('react');
 const {renderToStaticMarkup}=await import('react-dom/server');
 const {BatchResultTable,filteredMembers}=await import('../src/StructureBatchResults');
 const {batchResultCsv}=await import('../src/batchResultCsv');
 const step={stage:'scf' as const,label:'SCF',node_id:'original-node',plan_state:'DONE',attempt_state:'COMPLETED',attempt_id:'original-run',program_done:true,electronic:null,ionic:null,energy:{value:0,unit:'eV/cell',source:{file:'OUTCAR',sha256:'a'.repeat(64)}},energy_per_atom:null};
 const members=[{member_id:'A',name:'氧化物',formula:'FeO',steps:[step]},{member_id:'B',name:'=other',formula:'FeS',steps:[{...step,node_id:'n2',plan_state:'BLOCKED',attempt_state:'UNKNOWN',attempt_id:'uncertain'}]}];
 const data={members,run_id:'plan',batch_id:'batch',project_id:'project'};
 const html=renderToStaticMarkup(createElement(BatchResultTable,{data,open:()=>{},compare:()=>{}}));
 assert.ok(html.includes('打开结果')&&html.includes('0 eV/cell')&&html.includes('电子 待核验'));
 assert.ok(!html.includes('a'.repeat(64)));
 assert.equal(filteredMembers(members,'feo','all').length,1);
 const results=filteredMembers(members,'','issues');
 assert.deepEqual(results.map(r=>r.member_id),['B']);
 const csv=batchResultCsv({...data,members:results});
 assert.ok(csv.startsWith('\uFEFF')&&csv.includes("'=other")&&csv.includes('uncertain')&&!csv.includes('original-run'));
});
