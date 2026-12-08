import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
const model=readFileSync(new URL('../viewer/model.mjs',import.meta.url),'utf8');
const m=vm.runInNewContext(model+';({defaultIndex,changes,csv,validSelection})');
test('默认点选择最接近 0.001 Å，兼容旧三点',()=>{
 assert.equal(m.defaultIndex([1e-5,.001,.1].map(symprec_angstrom=>({symprec_angstrom}))),1);
 assert.equal(m.defaultIndex([.001,.01,.1].map(symprec_angstrom=>({symprec_angstrom}))),0);
});
test('同编号设定变化与空间群类型分别表述',()=>{
 assert.equal(m.changes({flags:['setting'],lower_number:2,upper_number:2}),'同编号 Hall 设定');
 assert.match(m.changes({flags:['space_group_type','equivalent_atoms'],lower_number:1,upper_number:2}),/空间群类型编号、等价原子分组/);
});
test('CSV 保留原始精度、失败空值与转义，不补零',()=>{
 const c=m.csv([{symprec_angstrom:.00123456789,status:'FAILED',error:'bad,"record"'}],5);
 assert.match(c,/0.00123456789/);assert.match(c,/"5","FAILED","","","","","bad,""record"""/);
});
test('独立展示状态须绑定冻结结果及有效索引',()=>{
 const d={identity:'abc',results:[{},{}]};
 assert.equal(m.validSelection({identity:'abc',selected:1},d),true);
 for(const s of [{identity:'old',selected:1},{identity:'abc',selected:2},{identity:'abc',selected:-1}])assert.equal(m.validSelection(s,d),false);
});
