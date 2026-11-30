// Only for presentation. Keep original values in comparisons, requests and exports.
export function contentIdentity(value:unknown){
  return typeof value==='string'&&/^[a-f\d]{64}$/i.test(value);
}
export function evidenceDetails(value:unknown){
  return JSON.stringify(value,(_key,item)=>contentIdentity(item)?'已记录内容标识':item,2);
}
export function difference(before:unknown,after:unknown){
  if(contentIdentity(before)||contentIdentity(after)){
    if(!before)return '新增文件内容记录';
    if(!after)return '原有文件记录已移除';
    return before===after?'内容一致':'文件内容已变化';
  }
  const label=(v:unknown)=>v!==null&&typeof v==='object'?'来源设置':String(v??'未设置');
  return label(before)+' → '+label(after);
}
export function comparisonEvidence(values:(string|undefined)[]){
  if(values.length<2)return values[0]?'已记录':'未记录';
  if(values.some(v=>!v))return '记录不足，无法比较';
  return new Set(values).size===1?'一致':'有差异';
}
