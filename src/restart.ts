import type {Project,Step} from './model';
import {calculationKind} from './scanNodes';

export type SourceDraft={
 mode:'new'|'self'|'upstream'|'manual';purpose:'charge'|'continue';
 files:'structure'|'charge'|'wave'|'both';inherit_structure?:boolean;read_charge?:boolean;
 attempt_id?:string;scan_batch_id?:string;scan_case_id?:string;
 acknowledge_unverified?:boolean;acknowledge_differences?:boolean;
};
export function electronicFiles(charge:boolean,wave:boolean):SourceDraft['files']{
 return wave?(charge?'both':'wave'):(charge?'charge':'structure');
}

// Match backend.source_contracts.plan, including drafts saved before independent file selection.
export function restartSettings(project:Project,node:Step,isif?:string|null){
 const parentId=project.edges.find(e=>e.target===node.id)?.source;
 const parent=project.nodes.find(n=>n.id===parentId);
 const kind=calculationKind(node,project),parentKind=calculationKind(parent,project);
 const remote=!!parent&&parentKind!=='structure';
 const fixed=['bands','dos','vasp-wannier'].includes(kind);
 const value:SourceDraft={mode:remote?'upstream':'new',purpose:'charge',files:'charge',
  read_charge:parentKind==='scf',...node.data.sourceDraft as Partial<SourceDraft>};
 const upstream=remote&&['new','upstream'].includes(value.mode);
 const structure=value.inherit_structure??(upstream||value.mode==='self'||value.purpose==='continue');
 const structureName=(upstream?parentKind==='relax':value.purpose==='continue')?'CONTCAR':'POSCAR';
 const wave=value.mode!=='new'&&['wave','both'].includes(value.files);
 const wantsCharge=value.mode!=='new'&&['charge','both'].includes(value.files);
 const charge=value.inherit_structure===undefined?
  fixed||wantsCharge&&(!upstream||!!value.read_charge||value.files==='both'):wantsCharge;
 const variable=kind==='relax'&&value.purpose==='continue'&&/^[3-8]$/.test(isif??'');
 const recommended={ISTART:wave?(variable?'2':'1'):'0',ICHARG:charge?(fixed?'11':'1'):wave?'0':'2'};
 return {value,kind,parent,remote,fixed,structure,structureName,wave,charge,recommended};
}
