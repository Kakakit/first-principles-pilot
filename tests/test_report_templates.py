"""Run both independently installable packages using the public CLI contract."""
import base64
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / 'tests/fixtures/report-templates'


def invoke(package, action, request):
    path = Path(request['output_dir']).parent / 'request.json'
    path.write_text(json.dumps(request))
    command = [sys.executable, str(package/'scripts/cli.py'), action, '--request', str(path)]
    return json.loads(subprocess.check_output(command, text=True))


def encode(report):
    return 'data:application/octet-stream;base64,' + base64.b64encode(json.dumps(report).encode()).decode()


class ReportTemplates(unittest.TestCase):
    def test_two_producer_runs_and_explicit_reference(self):
        producer, consumer = [TEMPLATES/name for name in ('structure-statistics', 'compare-volumes')]
        spec = json.loads((consumer/'extension.manifest.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            reports = []
            for i, attempt in enumerate(('a','b')):
                run = Path(tmp)/attempt
                run.mkdir()
                lines = (producer/'fixtures/POSCAR').read_text().splitlines()
                lines[1] = str(i+1)
                structure = run/'POSCAR'
                structure.write_text('\n'.join(lines)+'\n')
                request = dict(schema='fpilot.extension-request.v2', analysis_id=attempt,
                               sources=[dict(id=attempt,attempt_id=attempt,kind='attempt')],
                               inputs={'structure':[{'source_id':attempt,'name':'POSCAR','path':str(structure)}]},
                               options={'include_elements':True},output_dir=str(run/'out'),
                               result_file=str(run/'out/result.json'))
                self.assertEqual(invoke(producer,'check',request)['status'],'APPLICABLE')
                invoke(producer,'run',request)
                reports.append(json.loads((run/'out/statistics.json').read_text()))
            self.assertEqual([r['producer'] for r in spec['ui_schema']['ui:projectArtifacts']],
                             [json.loads((producer/'extension.manifest.json').read_text())['id']]*2)
            request.update(sources=[dict(id='a',attempt_id='a',kind='attempt')],
                           inputs={'structure':[dict(source_id='a',path=str(Path(tmp)/'a/POSCAR'))]},
                           options=dict(reference=encode(reports[0]),comparison=encode(reports[1])),
                           output_dir=tmp+'/out',result_file=tmp+'/out/result.json')
            self.assertEqual(invoke(consumer,'check',request)['status'],'APPLICABLE')
            invoke(consumer,'run',request)
            table = json.loads(Path(request['result_file']).read_text())['tables'][0]
            expected = 7*reports[0]['volume_angstrom3']/reports[0]['atom_count']
            self.assertAlmostEqual(table['rows'][0]['delta'],expected)
            for bad in [reports[0],dict(reports[1],volume_unit='bohr³'),
                        dict(reports[1],elements={'Fe':reports[1]['atom_count']}),dict(reports[1],schema='unknown')]:
                request['options']['comparison']=encode(bad)
                self.assertEqual(invoke(consumer,'check',request)['status'],'NOT_APPLICABLE')
