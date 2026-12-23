import {useEffect,useState} from 'react';
import {requestJson,errorMessage} from './apiClient';
import type {Project} from './model';
import type {ResultAttempt} from './resultWorkspace';
import type {TaskDestination} from './taskNavigation';

export function openJobSearch(query:string){
 window.dispatchEvent(new CustomEvent('fpilot:job-search',{detail:query}));
}

export function jobQuery(text:string){
 const query=text.trim().replace(/^#/,'');
 return /^[0-9][a-z0-9_.\[\]-]{0,126}\*?$/i.test(query)?query:'';
}

export function jobLocation(projects:Project[],row:ResultAttempt){
 const project=projects.find(p=>p.id===row.project_id);
 const owner=row.owner_node_id||row.execution_scope||row.node_id;
 const node=project?.nodes.find(n=>n.id===owner);
 if(!project||!node||node.data.kind==='structure'||node.data.kind==='analysis')return null;
 // Scan and Wannier run panels select batches or inputs, not an individual attempt.
 const run=!['IMPORTED','COMPLETED','COMMAND_EXITED'].includes(row.state)&&node.data.kind!=='scan'&&node.data.kind!=='wannier90'&&!node.data.continuationBatchId;
 const route:TaskDestination={page:run?'run':'results',projectId:project.id,nodeId:node.id,attemptId:row.id,runScope:'node'};
 return {route,path:project.name+' / '+node.data.label};
}

type JobPage={items:ResultAttempt[];next_cursor:string|null;total:number};
type ResponseState=JobPage & {query:string;error?:string};
const empty:ResponseState={query:'',items:[],next_cursor:null,total:0};

export function useJobSearch(query:string){
 const [response,setResponse]=useState(empty);
 const [request,setRequest]=useState({query:'',cursor:''});
 const [pending,setPending]=useState(false);
 const page=response.query===query?response:empty;
 useEffect(()=>{
  if(request.query&&query!==request.query){setRequest({query:'',cursor:''});return;}
  if(!query){setResponse(empty);setPending(false);return;}
  const controller=new AbortController();
  const cursor=request.query===query?request.cursor:'';
  setPending(true);
  const timer=setTimeout(async()=>{
   const params=new URLSearchParams({view:'jobs',job_id:query,limit:'50'});
   if(cursor)params.set('cursor',cursor);
   try{
    const data:JobPage=await requestJson('/api/execution?'+params,undefined,'GET',{signal:controller.signal});
    if(!controller.signal.aborted)setResponse(old=>({...data,query,
     items:cursor&&old.query===query?[...old.items,...data.items]:data.items}));
   }catch(e){
    if(!controller.signal.aborted)setResponse({...empty,query,error:errorMessage(e)});
   }finally{if(!controller.signal.aborted)setPending(false);}
  },cursor?0:200);
  return ()=>{clearTimeout(timer);controller.abort();};
 },[query,request]);
 return {...page,pending:!!query&&(pending||page.query!==query),
  more:()=>setRequest({query,cursor:page.next_cursor||''})};
}
