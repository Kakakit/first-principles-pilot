"""Exercise every distributed v2 package against the same host-facing contract."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft7Validator

ROOT = Path(__file__).resolve().parents[1]


class WorkbenchContract(unittest.TestCase):
    def test_public_entrypoints(self):
        schema = json.loads((ROOT/'resources/extension-protocol/manifest.schema.json').read_text())
        catalog = json.loads((ROOT/'extensions/catalog.json').read_text())
        for package in catalog['packages']:
            if package['install_mode'] != 'workbench-v2':
                continue
            with self.subTest(extension=package['id']), tempfile.TemporaryDirectory() as tmp:
                root = ROOT/package['source']
                manifest = json.loads((root/'extension.manifest.json').read_text())
                Draft7Validator(schema).validate(manifest)
                command = [sys.executable, str(root/manifest['entrypoint'])]
                doctor = json.loads(subprocess.check_output(command+['doctor'],cwd=tmp,text=True,timeout=60))
                self.assertEqual(doctor['schema'], 'fpilot.extension-doctor.v2')
                self.assertIsInstance(doctor['ready'], bool)
                self.assertIsInstance(doctor['missing'], list)
                self.assertTrue(doctor['ready'] or doctor.get('reason') or doctor['missing'])
                output = Path(tmp)/'outputs'
                request = Path(tmp)/'request.json'
                request.write_text(json.dumps(dict(schema='fpilot.extension-request.v2', analysis_id='contract',
                    inputs={}, sources=[], options={}, output_dir=str(output), result_file=str(output/'result.json'))))
                checked = subprocess.run(command+['check','--request',str(request)],cwd=tmp,text=True,
                                         capture_output=True,timeout=60)
                self.assertEqual(checked.returncode,0,checked.stderr)
                receipt = json.loads(checked.stdout)
                self.assertEqual(receipt['schema'], 'fpilot.extension-check.v2')
                self.assertEqual(receipt['status'], 'NOT_APPLICABLE')
                self.assertTrue(receipt['reason'].strip())
                self.assertFalse((output/'result.json').exists())

    def test_completed_results(self):
        import os
        import runpy

        # Package-owned scientific fixtures, one successful run per installed package type.
        fixtures = {
            'structure-symmetry': {'structure':'fixtures/POSCAR'},
            'crystal-structure-distortion-analysis': {'structure':'fixtures/ideal_fecr_polyhedra/POSCAR'},
            'pressure-structure-eos': {'structure':'fixtures/POSCAR','outcar':'fixtures/OUTCAR'},
            'lcalcpol-polarization-analysis': {'structure':'tests/fixtures/POSCAR','outcar':'tests/fixtures/OUTCAR'},
            'local-crystal-field-analysis': {'structure':'fixtures/pdos/POSCAR','doscar':'fixtures/pdos/DOSCAR',
                                            'outcar':'fixtures/pdos/OUTCAR'},
        }
        catalog=json.loads((ROOT/'extensions/catalog.json').read_text())
        ids={p['id'] for p in catalog['packages'] if p['install_mode']=='workbench-v2'}
        self.assertEqual(ids,set(fixtures)|{'tb2j'},'新增工作台扩展须补充一次可执行的最小验收样例')
        validator=Draft7Validator(json.loads((ROOT/'resources/extension-protocol/result.schema.json').read_text()))
        for key in sorted(ids):
            with self.subTest(extension=key), tempfile.TemporaryDirectory() as tmp:
                folder=ROOT/'resources/extensions'/key
                manifest=json.loads((folder/'extension.manifest.json').read_text())
                work=Path(tmp)
                environment=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
                if key=='tb2j':
                    request=runpy.run_path(str(folder/'tests/test_v2.py'))['request'](work)
                    environment['PYTHONPATH']=str(folder/'tests/fixtures/fake_tb2j')
                else:
                    options={k:v['default'] for k,v in manifest['options_schema']['properties'].items() if 'default' in v}
                    if key=='crystal-structure-distortion-analysis':
                        options['polyhedron_types']=['CrO6','FeO4']
                    if key=='structure-symmetry':
                        options['sample_count']=3
                    inputs={}
                    for role,relative in fixtures[key].items():
                        path=folder/relative
                        inputs[role]=[dict(source_id='sample',name=path.name,path=str(path),size_bytes=path.stat().st_size)]
                    source=dict(id='sample',attempt_id='sample',name='fixture',kind='attempt',state='COMPLETED',
                                stage=(manifest['stages'] or ['scf'])[0],evidence={'ediff_reached':True,'vasp_timing':True})
                    request=dict(schema='fpilot.extension-request.v2',analysis_id='a'*32,
                                 inputs=inputs,sources=[source],options=options,
                                 output_dir=str(work/'outputs'),result_file=str(work/'outputs/result.json'))
                path=work/'request.json'
                path.write_text(json.dumps(request))
                command=[sys.executable,str(folder/manifest['entrypoint'])]
                for action in ('check','run'):
                    proc=subprocess.run(command+[action,'--request',str(path)],cwd=work,env=environment,
                                        capture_output=True,text=True,timeout=90)
                    self.assertEqual(proc.returncode,0,proc.stderr)
                    receipt=json.loads(proc.stdout)
                    if action=='check':
                        self.assertEqual(receipt['status'],'APPLICABLE',receipt)
                output=Path(request['output_dir']).resolve()
                result=json.loads(Path(request['result_file']).read_text())
                validator.validate(result)
                self.assertEqual(result['status'],'COMPLETED')
                self.assertEqual(result['sources'],request['sources'])
                for artifact in result['artifacts']:
                    file=(output/artifact['path']).resolve()
                    self.assertIn(output,file.parents)
                    self.assertTrue(file.is_file(),artifact)
