"""Generic mode contracts, deliberately without optional extension imports."""
import copy,json,tempfile,unittest,shutil
from pathlib import Path
from unittest.mock import patch
from backend import extension_protocol as p,extension_runs as runs
BASE=Path(__file__).resolve().parents[1]

class ModeContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        shutil.copytree(BASE/'tests/fixtures/extension-package',self.root/'package')
        path=self.root/'package/extension.manifest.json';self.manifest=json.loads(path.read_text())
        self.manifest.update(contexts=['attempt'],stages=['stage-a','stage-b'],evidence=['COMPLETED'])
        self.manifest['inputs']=[{'role':'alpha','title':'Alpha','names':['ALPHA'],'max_bytes':100},{'role':'beta','title':'Beta','names':['BETA'],'max_bytes':100}]
        self.manifest['analysis_modes']=[{'id':'first','title':'First','stages':['stage-a'],'input_roles':['alpha'],'evidence':['alpha_done']},{'id':'second','title':'Second','stages':['stage-b'],'input_roles':['beta'],'evidence':['beta_done']}]
        self.path=path;path.write_text(json.dumps(self.manifest))
    def source(self,stage='stage-a'):
        return {'kind':'attempt','stage':stage,'name':'fixture','id':'source','state':'COMPLETED','evidence':{'alpha_done':True},'files':[{'name':'ALPHA','size_bytes':3,'modified_at':'2026-10-20T00:00:00+00:00'}],'chosen_files':{},'remote_root':'/fixture'}
    def test_legacy_identity_and_mode_evidence(self):
        old=copy.deepcopy(self.manifest);old.pop('analysis_modes');self.assertIs(p.mode_manifest(old,[self.source()]),old)
        m=p.inspect_package(self.root/'package')['manifest'];active=p.mode_manifest(m,[self.source()]);self.assertEqual([r['role'] for r in active['inputs']],['alpha']);self.assertEqual(active['evidence'],['COMPLETED','alpha_done']);self.assertEqual(len(m['inputs']),2)
        self.assertEqual(runs.blockers(m,[self.source()]),[])
        s=self.source();s['evidence']={};self.assertTrue(any('alpha_done' in r for r in runs.blockers(m,[s])))
    def test_mixed_modes_and_missing_file_do_not_pass(self):
        self.assertIn('同一种模式',runs.blockers(self.manifest,[self.source(),self.source('stage-b')])[0])
        s=self.source();s['files']=[];self.assertTrue(any('Alpha' in r for r in runs.blockers(self.manifest,[s])))
    def test_freeze_omits_inactive_files(self):
        s=self.source();s['files'].append({'name':'BETA','size_bytes':10,'modified_at':'2026-10-20T00:00:00+00:00'})
        record={'manifest':self.manifest,'sources':[s],'id':'fixture','options':{},'location':'ssh'}
        request=runs._input_request(record,self.root/'request');self.assertEqual(set(request['inputs']),{'alpha'});self.assertEqual(request['inputs']['alpha'][0]['remote_path'],'/fixture/ALPHA')
    def test_option_scoped_files_are_shared_by_preview_and_execution(self):
        m=self.manifest
        for name in ('beta','aux'):
            if name=='aux':m['inputs'].append(dict(m['inputs'][1],role=name,names=['AUX']))
            m['analysis_modes'][0]['input_roles'].append(name)
        for role in m['inputs'][1:]:role['required']=False
        m['ui_schema']['ui:analysisChoices']={'field':'kind','items':[
            {'value':'simple','stages':['stage-a']},
            {'value':'extended','stages':['stage-a'],'require':['beta']},
            {'value':'optional','stages':['stage-a'],'extras':[{'field':'more','include':['beta','aux'],'needs':['beta','aux']}]}]}
        source=self.source()
        source['files'].append(dict(source['files'][0],name='BETA',size_bytes=200))
        base={'id':'test','sources':[source],'options':{'kind':'simple'},'location':'ssh','manifest':m}
        self.assertFalse(runs.blockers(m,[source],'ssh',base['options']))
        self.assertTrue(runs.blockers(m,[source],'ssh',{'kind':'extended'}))
        self.assertTrue(runs.blockers(m,[source],'ssh',{'kind':'bad'}))
        for options in (base['options'],{'kind':'optional','more':True}):
            record={**base,'options':options}
            preview=runs.preview_binding(record,m)['sources'][0]['inputs']
            self.assertEqual([k for k,v in preview.items() if v],['alpha'])
            self.assertEqual(list(runs._input_request(record,self.root/'request')['inputs']),['alpha'])

    def test_invalid_modes_rejected(self):
        for mutate in [lambda m:m['analysis_modes'][1].update(stages=['stage-a']),lambda m:m['analysis_modes'][0].update(input_roles=['missing']),lambda m:m.update(analysis_modes=[]),lambda m:m['analysis_modes'].pop()]:
            m=copy.deepcopy(self.manifest);mutate(m);self.path.write_text(json.dumps(m));p._cache.clear()
            with self.assertRaises(ValueError):p.inspect_package(self.root/'package')
    def test_declarative_controls_and_reversed_interval(self):
        example=json.loads((BASE/'docs/extensions-b/parameter-form.example.json').read_text())
        manifest={**self.manifest,**example}
        p.require_independent_package(manifest)
        options={k:v['default'] for k,v in manifest['options_schema']['properties'].items() if 'default' in v}
        self.assertEqual(p.options_for(manifest,options),options)
        with self.assertRaisesRegex(ValueError,'下限') as issue:
            p.options_for(manifest,{**options,'energy_window':[2,1]})
        self.assertEqual(issue.exception.issues[0]['target']['field'],'extension.options.energy_window.1')
        for field,invalid in [('mesh',{'labels':['x']}),('axis',{'reuse':'maybe'}),('axis',{'control':'mesh'})]:
            broken=copy.deepcopy(manifest)
            broken['ui_schema'][field]['ui:options'].update(invalid)
            with self.assertRaisesRegex(ValueError,field):
                p.require_independent_package(broken)

    def test_schema_accepts_optional_modes(self):
        from jsonschema import Draft7Validator
        schema=json.loads((BASE/'resources/extension-protocol/manifest.schema.json').read_text());Draft7Validator(schema).validate(self.manifest)

if __name__=='__main__':unittest.main()
