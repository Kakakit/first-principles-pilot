#!/usr/bin/env python3
from pathlib import Path
import csv
from protocol_cli import main,file,dump,artifact

def check(request):
    from symmetry import parse_structure
    from scan import settings
    settings(request['options'])
    parse_structure(file(request,'structure'));return '结构可解析；将扫描容差稳定区间并核验 Hall 参考生成元，最多 120 次识别'

def analyze(request):
    from scan import analyze_scan
    data=analyze_scan(file(request,'structure'),request['inputs']['structure'][0]['name'],request['options'])
    output=Path(request['output_dir'])/'symmetry.json';dump(output,data)
    rows=[{'symprec':r['symprec_angstrom'],'symbol':r.get('space_group_symbol'),'number':r.get('space_group_number'),'hall':r.get('hall_number'),'status':r['status']} for r in data['results']]
    target=output.with_suffix('.csv')
    with target.open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=['symprec_angstrom','angle_tolerance_degree','status','space_group_number','space_group_symbol','hall_number','choice','error']);writer.writeheader()
        for row in data['results']:writer.writerow({key:row.get(key,data['parameters']['angle_tolerance_degree'] if key=='angle_tolerance_degree' else '') for key in writer.fieldnames})
    warnings=[data['scope'],data['scan']['qualification']]
    if data['scan']['budget_exhausted']:warnings.append('已用完 120 次识别预算；请查看未定位变化区间')
    if data['scan']['failed_sample_count']:warnings.append('存在识别失败点，稳定区间未跨过这些点合并')
    return {'summary':f"容差扫描完成：{len(rows)} 个采样，{len(data['transitions'])} 个变化区间；普通几何对称性未作物理验证",'scientific_validation':'INSUFFICIENT','tables':[{'title':'容差采样','columns':[{'key':'symprec','label':'symprec','unit':'Å'},{'key':'symbol','label':'空间群','unit':''},{'key':'number','label':'编号','unit':''},{'key':'hall','label':'Hall 编号','unit':''},{'key':'status','label':'识别状态','unit':''}],'rows':rows}], 'warnings':warnings,'artifacts':[artifact(output,'完整冻结对称性 JSON'),artifact(target,'扫描 CSV','text/csv')]}

if __name__=='__main__':raise SystemExit(main(check,analyze))
