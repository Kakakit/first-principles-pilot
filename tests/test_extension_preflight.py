import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from backend import extension_preflight as pre, extension_runs as runs, remote_cache

FIXTURES = Path(__file__).parent / 'fixtures'


class ExtensionPreflightTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for module in (runs.p, runs, remote_cache):
            stack.enter_context(patch.object(module, 'ROOT', self.root))
        self.schedule = stack.enter_context(patch.object(runs, 'schedule'))
        runs.p.install_directory(FIXTURES/'extension-package')
        self.payload = {'extension_id':'structure-volume-statistics','options':{'include_elements':True},
                        'sources':[{'kind':'structure','poscar':(FIXTURES/'Si.POSCAR').read_text()}]}

    def test_server_copy_budget_counts_paths_once_and_preserves_external_origin(self):
        manifest={'inputs':[dict(role=r,title=r,names=[name]) for r,name in
                            [('projections','LOCPROJ'),('duplicate','LOCPROJ'),('structure','POSCAR')]]}
        source={'id':'a','kind':'attempt','files':[{'name':'LOCPROJ','size_bytes':544888534},
                                                    {'name':'POSCAR','size_bytes':1952}]}
        binding=runs.preview_binding({'location':'ssh','sources':[source,dict(source,id='b',external=True)]},manifest)
        lines,total=pre.delivery_summary(binding,manifest)
        self.assertEqual(total,2*(544888534+1952))
        self.assertIn('只读硬链接',lines[0])
        self.assertIn('保留外部原件',lines[3])
        self.assertNotIn('硬链接',lines[3])

    def test_two_windows_share_check_and_changed_options_invalidate(self):
        with patch.object(pre, 'probe', wraps=pre.probe) as probe:
            with ThreadPoolExecutor(2) as pool:
                first, second = list(pool.map(pre.preflight, [self.payload]*2))
            self.assertEqual(first['preview_id'], second['preview_id'])
            self.assertEqual(probe.call_count, 1)
            changed = {**self.payload,'options':{'include_elements':False}}
            self.assertNotEqual(pre.preflight(changed)['preview_id'], first['preview_id'])
            self.assertEqual(probe.call_count, 2)
            with self.assertRaisesRegex(ValueError,'已改变'):
                runs.start({**changed, 'preview_id':first['preview_id']})
        self.schedule.assert_not_called()

    def test_environment_error_does_not_poison_retry(self):
        with patch.object(runs.p, 'doctor', side_effect=[{'ready':False,'reason':'连接中断'}, {'ready':True}]):
            failed = pre.preflight(self.payload)
            self.assertEqual(failed['status'], 'CHECK_ERROR')
            self.assertNotIn('preview_id', failed)
            self.assertIn('preview_id', pre.preflight(self.payload))
        self.schedule.assert_not_called()

    def test_catalog_only_does_not_launch_doctor(self):
        with patch.object(runs.p, 'doctor') as doctor:
            self.assertTrue(runs.context({**self.payload,'selection_only':True})['extensions'])
            doctor.assert_not_called()

    def test_offline_source_bypasses_cached_positive(self):
        pre.preflight(self.payload)
        sources = runs.describe_sources(self.payload['sources'])
        sources[0]['host_state'] = 'COOLDOWN'
        with patch.object(runs, 'describe_sources', return_value=sources), patch.object(runs.p, 'doctor') as doctor:
            self.assertEqual(pre.preflight(self.payload)['status'], 'CHECK_ERROR')
            doctor.assert_not_called()
        self.schedule.assert_not_called()

    def test_remote_sample_checks_wire_length_and_limits(self):
        source = {'kind':'attempt','alias':'fixture','remote_root':'$HOME/calc dir'}
        fact = {'name':'OUTCAR','size_bytes':12,'modified_at':'2026-11-28T00:00:00+00:00'}
        with patch.object(runs.ex, 'ssh', return_value={'exit_code':0,'stdout':'YWJj'}) as ssh:
            self.assertEqual(pre.sample(source,fact,3), b'abc')
            self.assertIn('tail -c 3', ssh.call_args.args[1])
            self.assertIs(ssh.call_args.kwargs['mutating'],False)
            with self.assertRaisesRegex(ValueError,'长度'):
                pre.sample(source,fact,4)

    def test_successful_preflight_runs_only_on_explicit_start(self):
        checked = pre.preflight(self.payload)
        token = checked['preview_id']
        receipt = (self.root/'analysis-previews'/(token+'.json')).read_text()
        self.assertNotIn('include_elements', receipt)
        self.schedule.assert_not_called()
        started = runs.start({**self.payload, 'preview_id':token})
        self.schedule.assert_called_once_with(started['analysis_id'])
