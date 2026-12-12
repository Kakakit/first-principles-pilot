import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readProjections,writeProjections} from '../src/locproj';
import {simpleIncar,changeAssignment} from '../src/incarDocument';
test('distinct element channels use a single quoted LOCPROJ and remain editable in a complete INCAR',()=>{
 const sites=readProjections('1 3 : d : Pr')!;
 sites.set(2,{orbital:'p',method:'Ps'});
 const v=writeProjections(sites);
 assert.equal(v,'"1 3 : d : Pr\n2 : p : Ps"');
 assert.deepEqual(readProjections(v),sites);
 const text=changeAssignment('ENCUT = 520\nLOCPROJ = 1 3 : d : Pr # sites\n','LOCPROJ',v);
 assert.equal(simpleIncar(text)?.LOCPROJ,v);
 assert.equal(changeAssignment(text,'LOCPROJ','2 : s : Hy'),'ENCUT = 520\nLOCPROJ = 2 : s : Hy # sites\n');
 assert.equal(simpleIncar(changeAssignment(text,'ENCUT','600'))?.LOCPROJ,v);
 assert.equal(readProjections('1 : s : Hy 2'),null);
});
