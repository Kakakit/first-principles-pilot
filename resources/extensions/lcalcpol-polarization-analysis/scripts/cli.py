#!/usr/bin/env python3
from pathlib import Path
from protocol_cli import main,file,dump,artifact
from runtime_v1 import InputNotApplicable

def paired_inputs(request):
    sources=[s['id'] for s in request['sources']]
    if len(sources) not in (1,2) or len(set(sources))!=len(sources):
        raise InputNotApplicable('需要一组或两组不同来源的结构与 OUTCAR')
    paired={}
    for role in ('structure','outcar'):
        items=request['inputs'].get(role,[])
        if len(sources)==1 and len(items)==1 and 'source_id' not in items[0]:
            paired[role]=items  # Legacy single-endpoint requests are unambiguous.
            continue
        by_id={item.get('source_id'):item for item in items}
        if len(items)!=len(sources) or set(by_id)!=set(sources):
            raise InputNotApplicable(role+' 缺少明确的端点来源或含重复文件，请为每个端点选一份文件')
        paired[role]=[by_id[source] for source in sources]
    return paired

def check(request):
    from preflight import inspect
    paired_inputs(request)
    samples = []
    for item in request['inputs']['outcar']:
        path = Path(item['path'])
        size = path.stat().st_size
        with path.open('rb') as handle:
            handle.seek(max(0, size - 512 * 1024))
            samples.append({'complete': size <= 512 * 1024, 'text': handle.read(512 * 1024).decode('utf-8', errors='replace')})
    result = inspect({'samples': samples, 'source_count': len(samples)})
    if result['status'] == 'NOT_APPLICABLE':
        raise InputNotApplicable(result['reason'])
    return result['reason']

def values(request):
    from calc_lcalcpol import _single_result,compare_polarizations
    tolerance=request['options']['lattice_tolerance_angstrom']
    count=len(request['sources'])
    if count==2:return compare_polarizations(str(file(request,'outcar',0)),str(file(request,'structure',0)),str(file(request,'outcar',1)),str(file(request,'structure',1)),tolerance)
    return _single_result(str(file(request,'outcar')),str(file(request,'structure')),tolerance)

def analyze(request):
    request={**request,'inputs':paired_inputs(request)}
    data=values(request);data['source_labels']=[{'name':s.get('name',s.get('id','端点')),'id':s.get('id'),'files':{role:items[i]['name'] for role,items in request['inputs'].items()}} for i,s in enumerate(request['sources'])];output=Path(request['output_dir'])/'polarization.json';dump(output,data)
    warnings=['形式极化按极化量子定义；最近整数约化不是物理最小化。','端点不证明绝缘同分支路径，不能据此声明可切换或自发极化。']
    if len(request['sources'])==2:
        vector=data['comparison']['delta_p_raw_c_m2'];candidate=data['comparison']['delta_p_branch_reduced_candidate_c_m2']
        rows=[{'axis':a,'raw':x,'candidate':y} for a,x,y in zip('xyz',vector,candidate)]
        columns=[{'key':'axis','label':'方向','unit':''},{'key':'raw','label':'端点 2 − 端点 1','unit':'C/m²'},{'key':'candidate','label':'共同量子基中的约化候选','unit':'C/m²'}]
        summary='双端点形式极化差已计算；同分支物理证据不足'
    else:
        rows=[{'axis':a,'raw':x} for a,x in zip('xyz',data['raw']['polarization_c_m2'])]
        columns=[{'key':'axis','label':'方向','unit':''},{'key':'raw','label':'形式极化','unit':'C/m²'}];summary='形式极化已读取；物理分支未建立'
    return {'summary':summary,'warnings':warnings,'scientific_validation':'INSUFFICIENT','tables':[{'title':'形式极化（原始值与整数量子参考）','columns':columns,'rows':rows}],'artifacts':[artifact(output,'完整数据、量子与假设')]}

if __name__=='__main__':raise SystemExit(main(check,analyze))
