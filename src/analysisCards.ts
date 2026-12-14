import type {Step} from './model';
import {createContext} from 'react';
import type {Analysis,ExtensionManifest} from './extensionModel';
import type {ArtifactRule} from './extensionProjectArtifact';

export const AnalysisTitles=createContext<Record<string,string>>({});
export const NewAnalysisContext=createContext<((nodeId:string,attemptId:string,extension:ExtensionManifest)=>void)|undefined>(undefined);
export const PinAnalysisContext=createContext<((record:Analysis)=>void)|undefined>(undefined);

export function analysisConsumers(record:Analysis,packages:ExtensionManifest[]){
  if(record.state!=='COMPLETED')return [];
  return packages.flatMap(extension=>{
    const ui=extension.ui_schema;
    const rules:ArtifactRule[]=ui?.['ui:projectArtifacts']||(ui?.['ui:projectArtifact']?[ui['ui:projectArtifact']]:[]);
    return rules.filter(rule=>extension.enabled&&rule.producer===record.extension_id&&
      (rule.match!=='same_sources'||rule.source_count===undefined||record.sources.length===rule.source_count)&&
      record.outputs.some(file=>file.path===rule.path&&file.available)).map(rule=>({extension,rule}));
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

export type CompletedAnalysis={id:string;created:string;sources:(string|null)[];summary:string;name:string};
export function comparisonRuns(node:Step,completed:Map<string,CompletedAnalysis>){
  const binding=node.data.analysisBinding;
  const runs=cardRunIds(binding).flatMap(id=>completed.get(id)??[])
    .sort((a,b)=>Date.parse(b.created)-Date.parse(a.created));
  const current=binding?.resultId;
  return {runs,current,preferred:current&&completed.has(current)?current:runs[0]?.id};
}

export function analysisPosition(nodes:Step[],parent?:Step){
 const x=parent?.position.x??80;
 let y=(parent?.position.y??0)+(parent?.measured?.height||160)+24;
 for(const node of [...nodes].sort((a,b)=>a.position.y-b.position.y)){
   const right=node.position.x+(node.measured?.width||256),bottom=node.position.y+(node.measured?.height||(node.data.kind==='analysis'?56:160));
   if(x<right+16&&x+220>node.position.x-16&&y<bottom+16&&y+56>node.position.y-16)y=bottom+24;
 }
 return {x,y};
}
