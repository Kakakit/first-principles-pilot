import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import ExtensionForm from '../src/ExtensionForm';
import {defaults,intervalIssues,type ExtensionManifest} from '../src/extensionModel';
import {analysisOptions,analysisPreset} from '../src/analysisPreset';

const example=JSON.parse(readFileSync(new URL('../docs/extensions-b/parameter-form.example.json',import.meta.url),'utf8'));
const manifest:ExtensionManifest={...example,id:'test',version:'1'};

test('real form renders units and fixed ordered numeric components',()=>{
 const value=defaults(manifest.options_schema);
 const before=structuredClone(manifest);
 const html=renderToStaticMarkup(createElement(ExtensionForm,{manifest,value,parametersOnly:true,busy:false,
  running:false,label:'',checkResult:null,onSubmit(){},onChange(){},onCheck(){}}));
 for(const text of ['能量范围 / eV','下限','上限','沿 a*','沿 b*','沿 c*','root_axis_2','root_mesh_0'])assert.ok(html.includes(text),text);
 assert.deepEqual(manifest,before);
});
test('reversed intervals identify the upper bound and reset only affects copies',()=>{
 const draft={energy_window:[1,0],axis:[1,0,0],mesh:[4,5,6],export_table:false};
 assert.equal(intervalIssues(manifest,draft)[0].target?.field,'extension.options.energy_window.1');
 assert.deepEqual(intervalIssues(manifest,{energy_window:[0,0]}),[]);
 const preset=analysisPreset(manifest,draft);
 assert.deepEqual(preset.options,{energy_window:[1,0],mesh:[4,5,6],export_table:false});
 assert.deepEqual(analysisOptions(manifest,preset).axis,[0,0,1]);
 assert.deepEqual(analysisOptions(manifest,preset,draft).axis,[1,0,0]);
});
