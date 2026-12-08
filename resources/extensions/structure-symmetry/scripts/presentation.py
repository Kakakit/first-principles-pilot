#!/usr/bin/env python3
"""Only render saved symmetry.json; legacy samples never acquire invented data."""
import argparse,hashlib,json
from pathlib import Path

def render(request):
    source=Path(request['source_dir'])/'symmetry.json';raw=source.read_bytes();data=json.loads(raw)
    out=Path(request['output_dir']);out.mkdir(parents=True,exist_ok=True);viewer=Path(__file__).resolve().parents[1]/'viewer';assets=[]
    def write(name,value):
        payload=json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
        if len(payload)>9*1024*1024:raise ValueError('展示分片超过 9 MiB')
        (out/name).write_bytes(payload);assets.append({'path':name,'media_type':'application/json'})
    summaries=[]
    for i,row in enumerate(data['results']):
        name=f'sample-{i}.json';write(name,row)
        summaries.append({k:v for k,v in row.items() if k in ['symprec_angstrom','status','error','space_group_number','space_group_symbol','hall_number','choice','coarse_sample']}|{'detail_path':name})
    references={}
    for key,reference in data.get('hall_references',{}).items():
        name=f'hall-{key}.json';write(name,reference);references[key]=name
    index={k:v for k,v in data.items() if k not in ['results','hall_references']}
    index.update(identity=hashlib.sha256(raw).hexdigest(),results=summaries,hall_references=references,legacy='scan' not in data)
    write('data.json',index)
    html=(viewer/'shell.html').read_text().replace('/* MODEL */',(viewer/'model.mjs').read_text()).replace('/* MAIN */',(viewer/'main.js').read_text())
    (out/'index.html').write_text(html);assets.insert(0,{'path':'index.html','media_type':'text/html'})
    return {'schema':'fpilot.extension-presentation.v1','entry_html':'index.html','data_schema':'fpilot.symmetry-scan-view.v1','assets':assets}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['render']);p.add_argument('--request',type=Path,required=True);a=p.parse_args();print(json.dumps(render(json.loads(a.request.read_text()))))
