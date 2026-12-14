import {test} from 'node:test';
import assert from 'node:assert/strict';
import {incarMatches,indexIncar,indexWin,searchParameters} from '../src/parameterSearch.ts';

test('Wannier90 search preserves tag spelling, skips projections and selects scalar positions in the editor',()=>{
 const raw='! ignored = 1\r\nbegin projections\r\nSi:sp3\r\nend projections\r\n  DIS_WIN_MIN : -1\r\nwrite_hr .true.\r\nnum_iter=200';
 const entries=indexWin(raw);
 assert.deepEqual([...entries.keys()],['dis_win_min','write_hr','num_iter']);
 assert.deepEqual(entries.get('dis_win_min'),{line:5,offset:raw.replaceAll('\r','').indexOf('DIS_WIN_MIN')});
 const options=[{tag:'dis_num_iter',label:'解纠缠迭代'},{tag:'num_iter',label:'局域化迭代'}];
 assert.deepEqual(searchParameters(options,'NUM_ITER').map(p=>p.tag),['num_iter','dis_num_iter']);
 assert.equal(searchParameters(options,'局域化')[0].tag,'num_iter');
});

test('search ranks exact tags ahead of prefixes, substrings and label matches',()=>{
 const items=['EDIFFG','EDIFF','XEDIFF','ANY'].map(tag=>({tag,label:tag==='ANY'?'EDIFF 说明':''}));
 assert.deepEqual(searchParameters(items,' ediff ').map(m=>m.tag),['EDIFF','EDIFFG','XEDIFF','ANY']);
 assert.equal(searchParameters(items,'说明')[0].tag,'ANY');
});

test('INCAR locations refer to real assignments, including empty and same-line entries',()=>{
 const text='# ENCUT = 888 ; ISMEAR = 2\n  encut = 520 ;  ISMEAR = 0 ! ISPIN = 1\nADDGRID = \nENCUT = 600';
 const entries=indexIncar(text);
 assert.deepEqual([...entries.keys()],['ENCUT','ISMEAR','ADDGRID']);
 assert.deepEqual(entries.get('ENCUT'),{line:2,offset:text.indexOf('encut')});
 assert.deepEqual(entries.get('ISMEAR'),{line:2,offset:text.lastIndexOf('ISMEAR')});
 assert.equal(incarMatches(entries,{},'find','addgrid')[0].context,'第 3 行');
});

test('quoted multiline values and comments cannot introduce phantom tags',()=>{
 const entries=indexIncar('LOCPROJ = "1 : d : Pr\n2 : d : Pr"\nSYSTEM = "example; ISPIN = 1 # test" ; SIGMA = 0.05\n! "ignored\nEDIFF = 1e-5');
 assert.deepEqual([...entries.keys()],['LOCPROJ','SYSTEM','SIGMA','EDIFF']);
 assert.equal(entries.get('EDIFF')?.line,5);
});

test('new parameters exclude existing tags and include custom labels without synthetic form keys',()=>{
 const entries=indexIncar('EDIFF = 1E-6\nCUSTOM = 0');
 const fields={CUSTOM:{label:'已有自定义'},CUSTOM2:{label:'其他自定义'}};
 assert.deepEqual(incarMatches(entries,fields,'add','自定义').map(m=>m.tag),['CUSTOM2']);
 assert.deepEqual(incarMatches(entries,fields,'find','自定义').map(m=>m.tag),['CUSTOM']);
 assert.deepEqual(incarMatches(entries,fields,'add','ediff').map(m=>m.tag),['EDIFFG']);
 assert.deepEqual(incarMatches(entries,fields,'add','XC_FUNCTIONAL'),[]);
});
