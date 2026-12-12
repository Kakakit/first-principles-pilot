import type {RJSFValidationError} from '@rjsf/utils';
import type {ActionIssue} from './actionIssues';

function message(error:RJSFValidationError){
 const limit=error.params?.limit;
 switch(error.name){
  case 'if':return '请按当前选择核对关联参数';
  case 'required':return '请填写此项';
  case 'minimum':return '数值不能小于 '+limit;
  case 'maximum':return '数值不能大于 '+limit;
  case 'exclusiveMinimum':return '数值须大于 '+limit;
  case 'exclusiveMaximum':return '数值须小于 '+limit;
  case 'minItems':return '请至少填写 '+limit+' 项';
  case 'maxItems':return '最多填写 '+limit+' 项';
  case 'uniqueItems':return '请移除重复项';
  case 'minLength':return '至少输入 '+limit+' 个字符';
  case 'maxLength':return '最多输入 '+limit+' 个字符';
  case 'enum':return '请从可用选项中选择';
  case 'type':
   if(error.params?.type==='integer')return '请输入整数';
   if(error.params?.type==='number')return '请输入数字';
 }
 return error.message||error.stack;
}

export function translateOptionErrors(errors:RJSFValidationError[]){
 return errors.map(error=>({...error,message:message(error)}));
}

// Both the panel summary and the form's submit handler must point to the original field ID.
export function optionIssue(error:RJSFValidationError,schema:Record<string,any>):ActionIssue{
 const path=(error.property||'').replace(/^\./,'');
 const names:string[]=[];
 let current=schema;
 for(const part of path.split('.')){
  if(current?.type==='array'&&/^\d+$/.test(part)){
   names.push('第 '+(Number(part)+1)+' 项');
   current=current.items;
  }else{
   current=current?.properties?.[part];
   if(current?.title)names.push(current.title);
  }
 }
 const label=names.join(' · ')||error.title||path;
 return {code:'extension.option',message:(label?label+'，':'')+message(error),
  target:{page:'results',subpage:'post',field:'extension.options.'+path}};
}
