import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from backend import extension_batch as batch, extension_runs as runs, remote_cache
from backend.storage import WorkspaceStore
from test_node_editability import project


class BatchAnalysisTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for module in (runs.p, runs, runs.ex, remote_cache):
            stack.enter_context(patch.object(module, 'ROOT', self.root))
        self.schedule = stack.enter_context(patch.object(runs, 'schedule'))
        runs.p.install_directory(Path(__file__).parent/'fixtures/extension-package')
        self.record = dict(id='attempt', node_id='scf', stage='scf', state='COMPLETED', project_id='p',
                           path_schema='fpilot.remote-attempt-path', config={'alias':'demo'})
        stack.enter_context(patch.object(runs.ex, 'get', return_value=self.record))
        stack.enter_context(patch.object(runs.ex, 'attempt_path', return_value={'shell':'/fake'}))
        self.listing = {'files':[dict(name='POSCAR', path='POSCAR', size_bytes=125, modified_at='2026-11-01T00:00:00+00:00')]}
        stack.enter_context(patch.object(runs.artifacts, 'listing', return_value=self.listing))
        self.card = dict(kind='analysis', executionMode='analysis', stageSequence=10, stageSlug='analysis',
                         extensionId='structure-volume-statistics', params={})
        p = project()
        p['nodes'].append(dict(id='card', data=self.card))
        p['edges'].append(dict(id='e',source='scf',target='card'))
        self.project = p
        self.store = WorkspaceStore(self.root)
        self.workspace = dict(activeId='p',projects=[p])
        self.request = dict(project_id='p',card_id='card',extension_id=self.card['extensionId'],
                            revision=self.store.save(self.workspace,0)['revision'],location='local',alias='',
                            options={'include_elements':True},sources=[dict(kind='attempt',attempt_id='attempt')])

    def review(self):
        result = batch.inspect(self.request)
        self.assertEqual(result['status'], 'BASIC')
        self.assertIn('POSCAR',result['files'][0])
        self.schedule.assert_not_called()
        return dict(request=self.request, review_id=result['review_id'], preview_id=result['preview_id'])

    def test_single_and_batch_share_the_same_reviewed_inputs(self):
        single={k:v for k,v in self.request.items() if k not in ('card_id','revision')}
        checked=batch.extension_preflight.preflight(single)
        reviewed=batch.inspect(self.request)
        self.assertEqual(checked['preview_id'],reviewed['preview_id'])
        self.assertEqual(checked['files'],reviewed['files'])
        self.assertIn('inputs/source_01/POSCAR',checked['files'][0])
        self.assertIn('回传本机',checked['files'][0])
        self.schedule.assert_not_called()

    def test_two_windows_and_lost_receipt_never_queue_twice(self):
        body = self.review()
        def run(_):
            try:return batch.confirm(body)
            except ValueError:return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [r for r in pool.map(run,range(2)) if r]
        self.assertEqual(len(results),1)
        self.schedule.assert_called_once_with(results[0]['analysis_id'])
        self.assertIsNone(run(0))
        receipts = batch.receipts(dict(project_id='p',card_ids=['card']))['receipts']
        self.assertEqual(receipts['card']['analysis_id'],results[0]['analysis_id'])
        self.assertEqual(receipts['card']['attempt_id'],'attempt')
        self.assertEqual(runs.get(results[0]['analysis_id'])['batch_card_id'],'card')
        with self.assertRaisesRegex(ValueError,'已有'):batch.inspect(self.request)

    def test_stale_review_or_changed_file_rejected(self):
        body = self.review()
        with self.assertRaisesRegex(ValueError,'不符'):
            batch.confirm({**body,'request':{**self.request,'options':{'include_elements':False}}})
        self.listing['files'][0]['size_bytes'] += 1
        with self.assertRaisesRegex(ValueError,'改变'):batch.confirm(body)
        self.project['name']='changed'
        self.store.save(self.workspace,self.request['revision'])
        with self.assertRaisesRegex(ValueError,'工作区已变化'):batch.confirm(body)
        self.schedule.assert_not_called()

    def test_only_completed_upstream_and_unrun_cards(self):
        for field,value in [('state','RUNNING'),('node_id','unused'),('project_id','other')]:
            with patch.dict(self.record,{field:value}):
                with self.assertRaises(ValueError):batch.inspect(self.request)
        with patch.object(runs,'history',return_value=[dict(extension_id=self.card['extensionId'],state='UNKNOWN')]):
            with self.assertRaisesRegex(ValueError,'未知'):batch.inspect(self.request)
        self.card['analysisBinding']={'runIds':['prior']}
        self.request['revision']=self.store.save(self.workspace,self.request['revision'])['revision']
        with self.assertRaisesRegex(ValueError,'已有'):batch.inspect(self.request)
        self.schedule.assert_not_called()

    def test_crash_reservation_and_not_applicable(self):
        with patch.object(batch.extension_preflight,'preflight',return_value={'status':'NOT_APPLICABLE','reason':'no evidence'}):
            self.assertNotIn('review_id',batch.inspect(self.request))
        body=self.review()
        with patch.object(runs,'save',side_effect=OSError('interrupted')):
            self.assertEqual(batch.confirm(body), {'state':'UNKNOWN'})
        with self.assertRaisesRegex(ValueError,'回执'):batch.confirm(body)
        self.assertEqual(batch.receipts(dict(project_id='p',card_ids=['card']))['receipts']['card']['state'],'UNKNOWN')
        self.schedule.assert_not_called()

    def test_local_fixture_checks_runs_and_collects_without_remote_access(self):
        import json
        import shutil
        self.request['run_note']='批量分析样本'
        fixture = Path(__file__).parent/'fixtures/Si.POSCAR'
        self.listing['files'][0]['size_bytes'] = fixture.stat().st_size
        body = self.review()
        key = batch.confirm(body)['analysis_id']
        with patch.object(runs.remote, 'source_pull', side_effect=lambda source, name, path: shutil.copyfile(fixture, path)):
            runs._execute(key)
        record = runs.get(key)
        self.assertEqual(record['state'], 'COMPLETED', record.get('error'))
        self.assertEqual(record['run_note'],'批量分析样本')
        self.assertEqual(record['result']['sources'][0]['attempt_id'], 'attempt')
        data = json.loads((runs.directory(key)/'outputs/statistics.json').read_text())
        self.assertEqual(data['atom_count'], 2)
        self.assertEqual(data['elements'], {'Si': 2})

    def test_preflight_does_not_replace_missing_report_or_cross_member(self):
        self.project['nodes'][2]['data']['batchMember']={'batch':'b','member':'first'}
        self.card['batchMember']={'batch':'b','member':'second'}
        self.request['revision']=self.store.save(self.workspace,self.request['revision'])['revision']
        with self.assertRaisesRegex(ValueError,'成员'):batch.inspect(self.request)
        self.card['batchMember']['member']='first'
        self.project['nodes'].append(dict(id='parent',data=self.card.copy()))
        self.project['edges'].append(dict(id='link',source='parent',target='card'))
        self.request['revision']=self.store.save(self.workspace,self.request['revision'])['revision']
        with self.assertRaisesRegex(ValueError,'报告'):batch.inspect(self.request)
        self.schedule.assert_not_called()
