"""Preview selected arguments from frozen metadata without reading remote files."""
import json
import shlex
import sys
from command_args import argv


def preview(request):
    options=request['options']
    summaries=request.get('input_summaries',[])
    count=request['source_count']
    seeds={s.get('seed') for s in summaries}
    mode='collinear' if count==2 else 'spinor'
    if count==1 and (seeds & {'wannier90.1','wannier90.2'} or options.get('mode')=='collinear'):
        missing='上自旋 .1' if 'wannier90.2' in seeds else '下自旋 .2' if 'wannier90.1' in seeds else '另一自旋通道'
        raise ValueError('共线计算还需选择同一 DFT 来源的'+missing+'。')
    if options.get('mode','auto') not in ('auto',mode):
        raise ValueError('SOC 只选一个 spinor 来源，共线请选择 .1 和 .2。')
    if count==2 and summaries and seeds!={'wannier90.1','wannier90.2'}:
        raise ValueError('请选择 .1 上自旋和 .2 下自旋各一个。')
    if len({s.get('parent_attempt_id') for s in summaries})>1:
        raise ValueError('两条自旋通道需要来自同一次 DFT 计算。')
    if bool(options.get('magnetic_elements'))==bool(options.get('magnetic_atoms')):
        raise ValueError('请选择磁性元素或填写原子序号，二选一。')
    if mode=='spinor' and (not options.get('basis_confirmed') or not options.get('groupby')):
        raise ValueError('请确认 SOC 基底顺序并选择 groupby。')
    if options.get('energy_source')=='manual':
        energy=options['efermi_ev']
    elif summaries:
        values=[(s.get('energy_reference') or {}).get('fermi_eV') for s in summaries]
        if None in values or max(map(float,values))-min(map(float,values))>1e-8:
            raise ValueError('冻结费米能缺失或不一致，请核对来源或手动填写。')
        energy=values[0]
    else:
        energy='<冻结费米能>'
    prefixes=['up','down'] if count==2 else ['spinor']
    args=argv(dict(mode=mode,efermi_ev=float(energy) if summaries else energy),options,'./model',prefixes,'./TB2J_results')
    args[0]=request.get('python','python')
    return shlex.join(args)


if __name__=='__main__':
    try:
        result={'status':'BASIC','reason':'命令预览（相对输出目录，运行时核对文件） '+preview(json.load(sys.stdin))}
    except ValueError as exc:
        result={'status':'NOT_APPLICABLE','reason':str(exc)}
    print(json.dumps(result,ensure_ascii=False))
