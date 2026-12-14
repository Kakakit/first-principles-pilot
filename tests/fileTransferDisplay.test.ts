import {test} from 'node:test';
import assert from 'node:assert/strict';
import {inlineTransfers,matchesFile,transferPercent,transferSize,transferStatus,fileKey} from '../src/fileTransferDisplay.ts';
import type {TransferJob} from '../src/projectTransfers.ts';

test('selection identity changes when refreshed and formats multi-gigabyte files',()=>{
 const file={path:'CHGCAR',modified_at:'time',size_bytes:10};
 assert.notEqual(fileKey(file),fileKey({...file,size_bytes:11}));
 assert.notEqual(fileKey(file),fileKey({...file,modified_at:'later'}));
 assert.equal(transferSize(2.5*1024**3),'2.50 GiB');
});

test('progress is based on bytes, preserves paused progress and reserves 100 for verified completion',()=>{
 const job:TransferJob={id:'job',name:'CHGCAR',producer_kind:'attempt',producer_id:'a',bytes_transferred:3*1024**3,size_bytes:4*1024**3,state:'RUNNING'};
 assert.equal(transferPercent(job),75);
 assert.equal(transferPercent({...job,state:'CANCELLED'}),75);
 assert.equal(transferPercent({...job,bytes_transferred:0,size_bytes:0}),0);
 assert.equal(transferStatus({...job,bytes_transferred:job.size_bytes}),'正在核对');
 assert.equal(transferPercent({...job,bytes_transferred:job.size_bytes}),99);
 assert.equal(transferPercent({...job,state:'COMPLETED'}),100);
});

test('an old transfer cannot supply a same-named file of another listed version',()=>{
 const file={path:'CHGCAR',size_bytes:100,modified_at:'time'};
 const ref={project_id:'project',producer_kind:'attempt',producer_id:'a',artifact_id:'CHGCAR',version:{size_bytes:100,modified_at:'time'}};
 assert.ok(matchesFile(file,ref));
 const job:TransferJob={id:'j',download_dir:'/downloads',name:file.path,producer_kind:'attempt',producer_id:'a',reference:ref,state:'PENDING',size_bytes:file.size_bytes,bytes_transferred:0};
 assert.equal(inlineTransfers([file],[job],'a','attempt').get(file.path),job);
 assert.equal(inlineTransfers([file],[{...job,download_dir:undefined}],'a','attempt').size,0);
 assert.equal(inlineTransfers([file],[job],'a','analysis').size,0);
 assert.equal(inlineTransfers([],[job],'a','attempt').size,0);
 assert.equal(inlineTransfers([file],[job],'different','attempt').size,0);
 for(const change of [{path:'other/CHGCAR'},{modified_at:'new'},{size_bytes:99}])assert.ok(!matchesFile({...file,...change},ref));
});
