import type {Step} from './model';
import type {Analysis,ExtensionManifest} from './extensionModel';
import {analysisPreset,cardOptions,type AnalysisPreset} from './analysisPreset';
import {requestJson} from './apiClient';

export type AnalysisTemplate={manifest?:ExtensionManifest;preset?:AnalysisPreset;warning?:string;origin?:string};
export type AnalysisTemplates=ReadonlyMap<string,AnalysisTemplate>;

// A route can contain many cards. Resolve each distinct frozen record only once.
export async function readAnalysisTemplates(projectId:string,cards:Step[],signal:AbortSignal):Promise<AnalysisTemplates>{
  const get=(path:string)=>requestJson('/api/extension-host/'+path,undefined,undefined,{signal});
  const drafts=cards.map(card=>cardOptions(projectId,card));
  const ids=[...new Set(cards.flatMap(({data},i)=>data.extensionId&&!drafts[i]&&data.analysisBinding?.resultId?[data.analysisBinding.resultId]:[]))];
  const query='analyses?project_id='+encodeURIComponent(projectId)+'&ids=';
  const history=async()=>{
    const records=new Map<string,Analysis>();
    for(let i=0;i<ids.length;i+=50){
      const part=await get(query+ids.slice(i,i+50).map(encodeURIComponent).join(',')).catch(()=>null);
      if(signal.aborted)break;
      for(const row of part?.analyses||[])records.set(row.id,row);
    }
    return records;
  };
  const [packages,records]=await Promise.all([cards.some(c=>c.data.extensionId)?get('packages'):null,history()]);
  return new Map(cards.map((card,i)=>{
    const {extensionId:id,analysisBinding,analysisPreset:previous}=card.data;
    const manifest:ExtensionManifest|undefined=packages?.packages.find((m:ExtensionManifest)=>m.id===id);
    if(!id)return [card.id,{warning:'创建后请先选择扩展。'}];
    if(!manifest?.enabled)return [card.id,{warning:'扩展未安装或未启用，仅保留扩展标识和连线。'}];
    const draft=drafts[i],result=analysisBinding?.resultId;
    const record=result?records.get(result):undefined;
    const frozen=record?.extension_id===id&&record.manifest.version===manifest.version?record.options:undefined;
    const saved=previous?.extensionId===id&&previous.version===manifest.version?previous.options:undefined;
    const options=draft||frozen||saved;
    const preset=options?analysisPreset(manifest,options):undefined;
    const origin=draft?'当前表单':frozen?'当前分析的冻结参数':saved?'模板副本':'扩展默认值';
    const warning=!draft&&result&&!frozen?'原分析参数不可用或扩展版本已变，未复用该记录。':'';
    return [card.id,{manifest,preset,origin,warning}];
  }));
}

export function copyAnalysisSettings(source:Step,child:Step,{manifest,preset}:AnalysisTemplate={}){
  child.data.note=source.data.note;
  child.data.extensionId=source.data.extensionId;
  if(manifest?.enabled&&manifest.id===child.data.extensionId&&preset?.extensionId===manifest.id&&preset.version===manifest.version)
    child.data.analysisPreset=analysisPreset(manifest,preset.options);
}
