import {scriptFits,type ScriptRecord} from './scriptChoices';
import {runtimeFor,type WorkbenchSettings} from './submissionDefaults';
import type {RegisteredProfile,ServerConfig} from './executionUi';

export type SetupStep='connection'|'directory'|'scripts'|'potcar';
export type Verification={alias:string;root?:string;checkedAt:string};
export function setupItems(profile:RegisteredProfile|undefined,base:ServerConfig,settings:WorkbenchSettings,proof:Verification|undefined,scripts:ScriptRecord[],count:number){
 const alias=profile?.alias||'';
 const connected=!!profile?.selectable&&proof?.alias===alias;
 const root=settings.workspace_root;
 const verified=connected&&!!root&&proof?.root===root;
 const runtime=profile&&runtimeFor(base,[profile],settings,alias);
 const matching=profile?scripts.filter(s=>scriptFits(s,alias,profile.scheduler,'vasp_std')):[];
 const selected=profile?.selectable&&matching.find(s=>s.id===runtime?.template_id);
 const registered=!!profile?.selectable&&runtime?.runtime_source==='registered'&&profile.runtime_complete;
 return [
  {id:'connection',name:'连接计算服务器',done:connected,action:profile?'验证连接':'添加服务器',
   detail:connected?alias+' · 上次验证通过 '+new Date(proof.checkedAt).toLocaleDateString():profile?alias+' · 已登记，请验证连接':'首次使用请配置免密登录，已有 SSH 连接可直接验证'},
  {id:'directory',name:'设置计算文件保存位置',done:verified,action:'设置目录',
   detail:verified?root:root?root+' · 待在所选服务器上检查':'确认新项目的远端默认目录，例如 $HOME/fpilot'},
  {id:'scripts',name:'配置 VASP 常规运行方式',done:!!selected||registered,action:'配置脚本',
   detail:selected?'默认脚本 · '+selected.name:registered?'使用已登记的运行路径':matching.length?'已有可用脚本，请选择并保存默认值':'导入在这台服务器上使用的作业脚本'},
  {id:'potcar',name:'添加 POTCAR 赝势库',done:count>0,action:'填写库目录',
   detail:count>0?'已识别 '+count+' 个 PAW 数据集':'填写本机存放 POTCAR 的文件夹路径'}
 ] satisfies {id:SetupStep;name:string;done:boolean;action:string;detail:string}[];
}
