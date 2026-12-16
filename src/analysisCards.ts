import type {Step,Workspace} from './model';
import {createContext} from 'react';
import type {Analysis,ExtensionManifest} from './extensionModel';

export const AnalysisTitles=createContext<Record<string,string>>({});
export const NewAnalysisContext=createContext<((nodeId:string,attemptId:string,extension:ExtensionManifest)=>void)|undefined>(undefined);
export const PinAnalysisContext=createContext<((record:Analysis)=>void)|undefined>(undefined);

export function cardRunIds(current?:{resultId?:string;runIds?:string[]},next?:string){
  return [...new Set([...(current?.runIds||[]),current?.resultId,next].filter((id):id is string=>Boolean(id)))];
}

export function removeAnalysisRun(workspace:Workspace,id:string){
 let changed=false;
 const projects=workspace.projects.map(project=>{
  let removed=false;
  const nodes=project.nodes.map(node=>{
   const binding=node.data.analysisBinding;
   if(node.data.kind!=='analysis'||!binding||!cardRunIds(binding).includes(id))return node;
   removed=true;
   const runIds=cardRunIds(binding).filter(key=>key!==id);
   const resultId=binding.resultId===id?runIds.at(-1):binding.resultId;
   return {...node,data:{...node.data,analysisBinding:{...binding,runIds,resultId}}};
  });
  if(!removed)return project;
  changed=true;
  return {...project,nodes,updatedAt:new Date().toISOString()};
 });
 return changed?{...workspace,projects}:workspace;
}

export type CompletedAnalysis={id:string;run_note?:string;created:string;sources:(string|null)[];summary:string;name:string};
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
