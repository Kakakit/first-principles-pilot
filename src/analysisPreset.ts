import type {Step} from './model';
import {defaults,sourceOptionsSchema,type ExtensionManifest,type ExtensionSource,type ResolvedSource} from './extensionModel';
import {SubmissionDraftCache} from './submissionDrafts';

export const extensionDrafts=new SubmissionDraftCache(32,8*1024*1024);
export function extensionDraftKey(project:string|undefined,source:ExtensionSource,card?:string,extension=''){
  return JSON.stringify(card?[project,source,card,extension]:[project,source]);
}

// Old optional report fields can survive in a frozen form or a saved preset.
// Never restore a producer's output or its automatic import switch into a new request.
function retiredFields(manifest:ExtensionManifest):string[]{
  const ui=manifest.ui_schema;
  return [...(ui['ui:projectArtifacts']||[]),ui['ui:projectArtifact']].flatMap(r=>[r?.field,r?.auto_when].filter(Boolean));
}
export function analysisFormSchema(manifest:ExtensionManifest,sources:ResolvedSource[]){
  const schema=sourceOptionsSchema(manifest,sources);
  const flag=manifest.ui_schema['ui:projectArtifact']?.auto_when;
  for(const field of retiredFields(manifest)){
    if(field===flag&&schema.properties?.[field]?.type==='boolean'){
      // Keep a declared false value valid under additionalProperties: false.
      schema.properties[field]={type:'boolean',const:false,default:false};
      if(schema.default)schema.default[field]=false;
    }else{
      delete schema.properties?.[field];
      delete schema.default?.[field];
      if(schema.required)schema.required=schema.required.filter((key:string)=>key!==field);
    }
  }
  return schema;
}
export function reportRequirement(manifest:ExtensionManifest){
  const ui=manifest.ui_schema;
  return ui['ui:projectArtifacts']||manifest.options_schema.required?.includes(ui['ui:projectArtifact']?.field)
    ?'此旧版扩展需要分析报告，请安装直接读取原始计算文件的版本。':'';
}
type RoleSet={include?:string[];require?:string[]};
type AnalysisChoice=RoleSet&{value:string;title:string;hint:string;stages:string[];defaultStages?:string[];extras?:(RoleSet&{field:string})[]};
export type AnalysisChoices={field:string;items:AnalysisChoice[]};
export function analysisChoices(manifest?:ExtensionManifest):AnalysisChoices|undefined{
  return manifest?.ui_schema['ui:analysisChoices'];
}
export function choiceInputs(manifest:ExtensionManifest,options:Record<string,unknown>){
  const rule=analysisChoices(manifest);
  if(!rule)return manifest.inputs;
  const item=rule.items.find(c=>c.value===options[rule.field]);
  const groups=item?[item,...(item.extras||[]).filter(g=>options[g.field]===true)]:[];
  const required=new Set(groups.flatMap(g=>g.require||[]));
  const visible=new Set(groups.flatMap(g=>g.include||[]));
  return manifest.inputs.filter(r=>r.required!==false||required.has(r.role)||visible.has(r.role))
    .map(r=>required.has(r.role)?{...r,required:true}:r);
}

export function analysisOptions(manifest:ExtensionManifest,prior?:AnalysisPreset,draft?:Record<string,unknown>,stage?:string){
  const copied=prior?.extensionId===manifest.id&&prior.version===manifest.version?analysisPreset(manifest,prior.options).options:{};
  const options:Record<string,unknown>=structuredClone(draft??{...defaults(manifest.options_schema),...copied});
  const rule=analysisChoices(manifest);
  if(rule&&stage){
    const requested=draft?.[rule.field]??copied[rule.field];
    const choice=rule.items.find(c=>c.value===requested&&c.stages.includes(stage))
      ||rule.items.find(c=>c.defaultStages?.includes(stage))||rule.items.find(c=>c.stages.includes(stage));
    if(choice)options[rule.field]=choice.value;
  }
  for(const field of retiredFields(manifest))delete options[field];
  const flag=manifest.ui_schema['ui:projectArtifact']?.auto_when;
  if(flag&&manifest.options_schema.properties?.[flag]?.type==='boolean')options[flag]=false;
  return options;
}

export function analysisSources<T extends ExtensionSource>(primary:T,extra:string[],files:Record<string,Record<string,string>>){
  return [{...primary,files:files['0']||{}},...extra.filter(Boolean).map((attempt_id,i)=>({
    kind:'attempt' as const,attempt_id,files:files[String(i+1)]||{}
  }))];
}

export function analysisRequest<T extends ExtensionSource,P extends string|undefined>(
  project_id:P,extension_id:string,sources:T[],options:Record<string,unknown>,
  location:string,alias:string,python:string|undefined
){
  return {project_id,extension_id,sources,options,location,alias:location==='ssh'?alias:'',runtime_python:python||''};
}

export type AnalysisPreset={extensionId:string;version:string;options:Record<string,unknown>};
export function cardOptions(project:string,template:Step){
  const {extensionId,analysisBinding:binding}=template.data;
  if(!extensionId||!binding?.attemptId)return;
  const key=extensionDraftKey(project,{kind:'attempt',attempt_id:binding.attemptId},template.id,extensionId);
  return extensionDrafts.get<Record<string,Record<string,unknown>>>(key,{})[extensionId];
}

// Only ordinary form values are reusable. Files and report pins belong to one source.
function portable(value:unknown,schema:any):boolean {
  if(!schema||schema.format==='data-url')return false;
  if(Array.isArray(value))return schema.type==='array'&&value.every(v=>portable(v,schema.items));
  if(typeof value==='string')return schema.type==='string'&&!/^\s*(?:data:|file:|\/|~\/|[A-Za-z]:[\\/])/i.test(value);
  return typeof value==='boolean'?schema.type==='boolean':typeof value==='number'&&['integer','number'].includes(schema.type);
}
export function analysisPreset(manifest:ExtensionManifest,options:Record<string,unknown>):AnalysisPreset{
  const ui=manifest.ui_schema;
  const retired=retiredFields(manifest);
  const values=Object.entries(options).filter(([key,value])=>{
    if(retired.includes(key)||ui[key]?.['ui:options']?.reuse==='reset'||ui[key]?.['ui:options']?.source_enum||ui[key]?.['ui:widget']==='file')return false;
    return Object.hasOwn(manifest.options_schema.properties||{},key)&&portable(value,manifest.options_schema.properties[key]);
  });
  return {extensionId:manifest.id,version:manifest.version,options:structuredClone(Object.fromEntries(values))};
}
