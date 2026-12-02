import {createContext} from 'react';
import type {Analysis,ExtensionManifest} from './extensionModel';
import type {ArtifactRule} from './extensionProjectArtifact';

export const NewAnalysisContext=createContext<((nodeId:string,attemptId:string,extension:ExtensionManifest)=>void)|undefined>(undefined);
export const PinAnalysisContext=createContext<((record:Analysis)=>void)|undefined>(undefined);

export function analysisConsumers(record:Analysis,packages:ExtensionManifest[]){
  if(record.state!=='COMPLETED')return [];
  return packages.flatMap(extension=>{
    const rule=extension.ui_schema?.['ui:projectArtifact'] as ArtifactRule|undefined;
    if(!extension.enabled||!rule||rule.producer!==record.extension_id||
      (rule.match==='same_sources'&&rule.source_count!==undefined&&record.sources.length!==rule.source_count)||
      !record.outputs.some(file=>file.path===rule.path&&file.available))return [];
    return [{extension,rule}];
  });
}

export function matchingSourceIds(record:{attempt_id?:string}[],selection:({kind:'attempt';attempt_id:string}|{kind:'structure'})[]){
  const actual=record.map(s=>s.attempt_id).sort();
  const expected=selection.flatMap(s=>s.kind==='attempt'?[s.attempt_id]:[]).sort();
  return actual.length===expected.length&&actual.every((id,i)=>id===expected[i]);
}

export function cardRunIds(current?:{resultId?:string;runIds?:string[]},next?:string){
  return [...new Set([...(current?.runIds||[]),current?.resultId,next].filter((id):id is string=>Boolean(id)))];
}
