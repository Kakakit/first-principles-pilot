import type {Project} from './model';

// Only follow a direct structure → SCF edge. Never choose a node already fed by another branch.
export function firstRoute(project:Project,structureId?:string,calculationId?:string){
 const structures=project.nodes.filter(n=>n.data.kind==='structure');
 const structure=structures.find(n=>n.id===structureId)??structures[0];
 const candidates=project.nodes.filter(n=>n.data.kind==='scf'&&!n.data.continuationBatchId);
 const fed=new Set(project.edges.map(e=>e.target));
 const downstream=new Set(project.edges.filter(e=>e.source===structure?.id).map(e=>e.target));
 const linked=candidates.filter(n=>downstream.has(n.id));
 const free=candidates.filter(n=>!fed.has(n.id));
 const available=linked.length?linked:free;
 const calculation=available.find(n=>n.id===calculationId)??available[0];
 return {structure,calculation,connected:linked.length>0};
}
