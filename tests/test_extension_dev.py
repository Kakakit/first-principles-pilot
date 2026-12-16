import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1]/'scripts/extension_dev.py'


class IndependentPackage(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)/'demo-extension'
        self.invoke('new')

    def invoke(self, action, error=None):
        proc = subprocess.run([sys.executable,'-B',str(TOOL),action,str(self.root)],
                              cwd=self.root.parent, text=True,capture_output=True,timeout=30)
        if error:
            self.assertNotEqual(proc.returncode,0)
            self.assertIn(error,proc.stderr)
        else:
            self.assertEqual(proc.returncode,0,proc.stderr)
        return proc.stdout

    def test_create_check_and_preserve_original(self):
        original=(self.root/'fixtures/POSCAR').read_bytes()
        self.invoke('new','不覆盖')
        self.assertIn('demo-extension',self.invoke('check'))
        self.assertEqual((self.root/'fixtures/POSCAR').read_bytes(),original)
        self.assertFalse((self.root/'outputs').exists())

    def test_invalid_case_and_report_dependency(self):
        path=self.root/'tests/case.json'
        case=json.loads(path.read_text())
        case['options']={'volume_window':[5,2]}
        path.write_text(json.dumps(case))
        self.invoke('check','下限大于上限')
        case['options']={}
        case['sources'][0]['files']={}
        path.write_text(json.dumps(case))
        self.invoke('check','缺少 structure')
        path=self.root/'extension.manifest.json'
        manifest=json.loads(path.read_text())
        manifest['ui_schema']['ui:projectArtifact']={'field':'legacy'}
        path.write_text(json.dumps(manifest))
        self.invoke('check','False schema')

    def test_changed_input_detected(self):
        script=self.root/'scripts/cli.py'
        script.write_text(script.read_text().replace('    dump(out/',"    file(request,'structure').write_text('changed')\n    dump(out/"))
        self.invoke('check','输入已被修改')
