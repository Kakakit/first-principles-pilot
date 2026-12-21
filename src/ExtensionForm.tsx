import type {ActionIssue} from './actionIssues';
import Form, {getDefaultRegistry} from '@rjsf/core';
import validator from '@rjsf/validator-ajv8';
import {optionIssue,translateOptionErrors} from './extensionFormErrors';
import DisclosureLabel from './DisclosureLabel';
import {getUiOptions} from '@rjsf/utils';
import type {ArrayFieldItemTemplateProps,FieldTemplateProps,ObjectFieldTemplateProps,IconButtonProps,UiSchema} from '@rjsf/utils';
import type {ExtensionManifest} from './extensionModel';
import {formAvailability,parameterLayout} from './extensionModel';
const DefaultObject=getDefaultRegistry().templates.ObjectFieldTemplate;
type ParameterGroup={title:string;fields:string[];collapsed?:boolean};
function ObjectLayout(props:ObjectFieldTemplateProps){
 const {properties,fieldPathId,uiSchema,schema}=props;
 // Keep the library's title, dynamic property controls and nested object semantics.
 if(fieldPathId.path.length||schema.additionalProperties||!properties.length)return <DefaultObject {...props}/>;
 const declared=uiSchema?.['ui:groups'];
 const groups:ParameterGroup[]=Array.isArray(declared)?declared.filter(group=>Array.isArray(group?.fields)):[];
 const remaining=new Map(properties.map(p=>[p.name,p]));
 function section(group:ParameterGroup,index:number){
  const fields=group.fields.flatMap(name=>{
   const property=remaining.get(name);
   remaining.delete(name);
   return property?[property]:[];
  });
  if(!fields.some(field=>!field.hidden))return null;
  const content=<div className="extension-fields">{fields.map(p=>p.content)}</div>;
  const title=group.title||'其他参数';
  return group.collapsed
   ?<details className="extension-group extension-advanced" key={index}><DisclosureLabel>{title}</DisclosureLabel>{content}</details>
   :<section className="extension-group" aria-label={title} key={index}><h5>{title}</h5>{content}</section>;
 }
 const sections=groups.map(section);
 return <div className="extension-groups" id={fieldPathId.$id}>
  {props.title&&<h5>{props.title}</h5>}{props.description&&<p>{props.description}</p>}
  {sections}{section({title:sections.some(Boolean)?'其他参数':'常用参数',fields:[...remaining.keys()]},groups.length)}
 </div>;
}
function ArrayRow({className,children,hasToolbar,buttonsProps,registry}:ArrayFieldItemTemplateProps){
 const Buttons=registry.templates.ArrayFieldItemButtonsTemplate;
 return <div className={className+' extension-array-row'}>
  {children}{hasToolbar&&<div className="extension-array-tools"><Buttons {...buttonsProps}/></div>}
 </div>;
}
function FieldLayout({id,classNames,hidden,label,required,displayLabel,children,description,rawDescription,errors,help,schema,uiSchema}:FieldTemplateProps){
 if(hidden)return <div hidden>{children}</div>;
 const options=getUiOptions(uiSchema);
 const widget=options.widget;
 const checkbox=schema.type==='boolean'&&(!widget||widget==='checkbox');
 const wide=options.fullWidth===true||schema.type==='array'||schema.type==='object'||schema.format==='data-url'||widget==='textarea'||widget==='file';
 const items=schema.items;
 const vector=schema.type==='array'&&schema.minItems===schema.maxItems&&(schema.minItems??0)>1
  &&items&&typeof items==='object'&&!Array.isArray(items)&&(items.type==='number'||items.type==='integer');
 const showLabel=!checkbox&&(displayLabel||(schema.type==='boolean'&&options.label!==false));
 const grouped=showLabel&&(widget==='radio'||widget==='checkboxes');
 return <div className={classNames+' extension-form-field'} data-wide={wide||undefined} data-vector={vector||undefined}
  role={grouped?'group':undefined} aria-label={grouped?label:undefined}>
  {showLabel&&(grouped
   ?<span className="control-label">{label}{required?' *':''}</span>
   :<label className="control-label" htmlFor={id}>{label}{required?' *':''}</label>)}
  {children}
  {errors}
  {rawDescription&&!checkbox&&schema.type!=='object'&&<div className="extension-hint">{description}</div>}
  {help}
 </div>;
}
function TextButton({icon,iconType,className,uiSchema,registry,children,...props}:IconButtonProps){
 const label=({'plus':'添加','remove':'删除','arrow-up':'上移','arrow-down':'下移','copy':'复制'} as Record<string,string>)[String(icon)]||String(props.title||'操作');
 return <button {...props} className={'button extension-array-action '+(className||'')} type="button" title={label} aria-label={label}>{label}</button>;
}
const action=(icon:string)=>(props:IconButtonProps)=><TextButton {...props} icon={icon}/>;
const templates={
 ObjectFieldTemplate:ObjectLayout,FieldTemplate:FieldLayout,ArrayFieldItemTemplate:ArrayRow,ArrayFieldDescriptionTemplate:()=>null,
 ButtonTemplates:{AddButton:action('plus'),RemoveButton:action('remove'),MoveUpButton:action('arrow-up'),MoveDownButton:action('arrow-down'),CopyButton:action('copy')}
};
export default function ExtensionForm({parametersOnly=false,actionKey,manifest,value,onChange,onSubmit,onCheck,checkResult,busy,blocked=false,running,label,schema=manifest.options_schema,sourceSpinors=false,onBlocked,locked=false}:{parametersOnly?:boolean;actionKey?:string;locked?:boolean;onBlocked?:(issues:ActionIssue[])=>void;manifest:ExtensionManifest;value:Record<string,unknown>;onChange:(v:Record<string,unknown>)=>void;onSubmit:()=>void;onCheck:()=>void;checkResult:{status:string;reason:string}|null;busy:boolean;blocked?:boolean;running:boolean;label:string;schema?:Record<string,any>;sourceSpinors?:boolean}){
 const state=formAvailability(busy,false,running||locked);
 const uiSchema:UiSchema=parameterLayout(manifest.ui_schema,schema);
 const choiceField=manifest.ui_schema['ui:analysisChoices']?.field;
 if(choiceField)uiSchema[choiceField]={'ui:widget':'hidden'};
 const retiredFlag=manifest.ui_schema['ui:projectArtifact']?.auto_when;
 if(retiredFlag)uiSchema[retiredFlag]={'ui:widget':'hidden'};
 if(Array.isArray(uiSchema['ui:order']))uiSchema['ui:order']=uiSchema['ui:order'].filter((key:string)=>key==='*'||key in (schema.properties||{}));
 for(const [key,ui] of Object.entries(uiSchema)){if(ui?.['ui:options']?.source_enum&&!schema.properties?.[key]?.items?.enum)delete ui['ui:widget'];}
 for(const [name,field] of Object.entries<any>(schema.properties||{})){
  if(field.type==='boolean'&&typeof field.default==='boolean'&&!field.enum&&!field.oneOf&&!getUiOptions(uiSchema[name]).widget){
   uiSchema[name]={...uiSchema[name],'ui:widget':'radio','ui:enumNames':getUiOptions(uiSchema[name]).enumNames??['是','否']};
  }
 }
 const visibility=uiSchema['ui:visibility'] as Record<string,{field:string;equals:unknown;source_spinors?:boolean}>|undefined;
 for(const [name,rule] of Object.entries(visibility||{})){
  const visible=(Array.isArray(rule.equals)?rule.equals.includes(value[rule.field]):value[rule.field]===rule.equals)||(rule.source_spinors&&value[rule.field]==='auto'&&sourceSpinors);
  if(!visible)uiSchema[name]={...(uiSchema[name]||{}),'ui:widget':'hidden','ui:options':{...(uiSchema[name]?.['ui:options']||{}),label:false}};
 }
 return <Form key={manifest.id} schema={schema} uiSchema={uiSchema} validator={validator} formData={value} disabled={state.editingDisabled} experimental_defaultFormStateBehavior={{arrayMinItems:{populate:'never'}}} templates={templates} onChange={event=>onChange(event.formData||{})} onError={errors=>onBlocked?.(errors.map(error=>optionIssue(error,schema)))} onSubmit={()=>{if(!parametersOnly&&!state.submitDisabled&&!blocked)onSubmit();}} transformErrors={translateOptionErrors} noHtml5Validate liveValidate showErrorList={false} focusOnFirstError>{parametersOnly?<span/>:<><h4>3. 适用性与运行</h4><div className="extension-check-actions">{checkResult&&<p role="status">{{APPLICABLE:'适用',BASIC:'基础检查通过',NOT_APPLICABLE:'不适用',CHECK_ERROR:'检查未完成',BLOCKED:'需补全',CHECKING:'检查中'}[checkResult.status]} · {checkResult.reason}</p>}{checkResult&&checkResult.status!=='CHECKING'&&<button className="text-button" type="button" disabled={state.actionsDisabled} onClick={onCheck}>重新检查</button>}</div><button data-action-check={actionKey} className="button primary" type="submit" disabled={state.submitDisabled||blocked}>{running?'当前分析执行中…':label}</button></>}</Form>;
}
