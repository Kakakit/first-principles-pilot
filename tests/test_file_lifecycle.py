"""Exercise the actual remote cleanup script only inside synthetic local directories."""
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from backend import execution as ex, extension_runs, file_lifecycle, recycle, site_registration
from backend import project_sync_remote as sync_remote


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        stack = self.enter_stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        for module in (ex, extension_runs, recycle, site_registration):
            stack.enter_context(patch.object(module, 'ROOT', self.root))
        self.remote = self.root/'synthetic-remote'
        self.remote.mkdir()

    def attempt(self, key='a'*32, alias='mock-a', state='FAILED', node='a', **extra):
        relative=f'project/flows/main/stages/03-scf/attempts/{key}'
        path=self.remote/relative
        path.mkdir(parents=True,exist_ok=True)
        (path/'_fpilot').mkdir(exist_ok=True)
        (path/'_fpilot'/'attempt.json').write_text(json.dumps({'id':key}))
        record={'id':key,'project_id':'project','node_id':node,'state':state,'path_schema':'fpilot.remote-attempt-path',
                'remote_workspace_root':str(self.remote),'remote_workspace_root_abs':str(self.remote),
                'remote_relative_path':relative,'remote_path_absolute':str(path),
                'attempt_segment':key,'config':{'alias':alias,'scheduler':'custom'},**extra}
        with ex.db() as db:
            db.execute('INSERT INTO attempts VALUES(?,?,?)',(key,state,json.dumps(record)))
        return record,path

    def analysis(self, key='b'*32, state='COMPLETED', **extra):
        path=self.remote/'project'/'analyses'/key
        path.mkdir(parents=True)
        (path/'request.json').write_text(json.dumps({'analysis_id':key}))
        record={'id':key,'project_id':'project','state':state,'location':'ssh','created_at':ex.now(),'sources':[],
                'remote_dir':str(path),'runtime':{'alias':'mock-b','python':sys.executable},**extra}
        directory=extension_runs.directory(key)
        directory.mkdir(parents=True)
        (directory/'analysis.json').write_text(json.dumps(record))
        return record,path

    def test_analysis_remote_only_cleanup_preserves_local_downloads(self):
        from backend import artifact_refs, file_downloads, file_transfers
        attempt,source=self.attempt()
        row,remote=self.analysis(result={},sources=[{'kind':'attempt','attempt_id':attempt['id']}],
            outputs=[{'path':'data/a.csv','size_bytes':2},{'path':'only.bin','size_bytes':9}],
            remote_outputs={'data/a.csv':{'size_bytes':2},'only.bin':{'size_bytes':9}})
        key=row['id']
        dest=extension_runs.directory(key)
        (dest/'outputs/data').mkdir(parents=True)
        (dest/'outputs/data/a.csv').write_bytes(b'ok')
        (dest/'outputs/result.json').write_bytes(b'{}')
        (dest/'stderr.log').write_bytes(b'')
        (remote/'input').symlink_to(source,target_is_directory=True)
        plan=file_lifecycle.analysis_cleanup_preview(key,'project')
        self.assertEqual(plan['remote_only'],['only.bin'])
        for change in [{'id':'0'*64},{'remote_only':[]},{'project_id':'other'}]:
            with self.assertRaises(ValueError):file_lifecycle.clean_analysis_directory(key,{**plan,**change})
        with patch.object(file_transfers,'dependents',return_value=['active']):
            with self.assertRaisesRegex(ValueError,'文件收集'):file_lifecycle.clean_analysis_directory(key,plan)
        file_lifecycle.clean_analysis_directory(key,plan)
        self.assertEqual(extension_runs.get(key)['remote_cleanup_state'],'pending')
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        self.assertTrue(source.exists())
        self.assertFalse(remote.exists())
        self.assertFalse(recycle.is_recycled('analyses',key))
        self.assertEqual(extension_runs.get(key)['remote_cleanup_state'],'deleted')
        files=[{'path':ref['artifact_id'],**ref['version']} for ref in
               (item['reference'] for item in artifact_refs.catalog('project','analysis',key)['items'])]
        self.assertEqual({f['path'] for f in files},{'analysis.json','result.json','data/a.csv'})
        output=self.root/'downloads'
        output.mkdir()
        with patch.object(file_downloads,'directory',return_value=str(output)):
            jobs=file_downloads.enqueue('project','analysis',key,files,str(output))['jobs']
            for job in jobs:self.assertEqual(file_transfers.run(job)['state'],'COMPLETED')
        self.assertEqual((output/'a.csv').read_bytes(),b'ok')
        with self.assertRaises(ValueError):file_lifecycle.clean_analysis_directory(key,plan)

    def test_analysis_directory_cleanup_rechecks_state_and_renderer(self):
        row,folder=self.analysis(state='UNKNOWN')
        key=row['id']
        plan=file_lifecycle.analysis_cleanup_preview(key,'project')
        self.assertIsNone(plan['blocked'])
        self.assertTrue(plan['incomplete'])
        row.update(state='COMPLETED')
        (extension_runs.directory(key)/'analysis.json').write_text(json.dumps(row))
        with patch('backend.extension_presentations.current',return_value={'status':'GENERATING','location':'source','owner_pid':os.getpid()}):
            with self.assertRaisesRegex(ValueError,'展示'):file_lifecycle.clean_analysis_directory(key,plan)
        self.assertTrue(folder.exists())

    def test_cleanup_distinguishes_frozen_inputs_and_current_card_bindings(self):
        source,_=self.analysis()
        self.analysis('c'*32,manifest={'name':'分组'},upstream_artifacts={'wf':{'analysis_id':source['id'],'path':'wf.json'}})
        project={'id':'project','nodes':[{'id':'draft','data':{'label':'分组草稿','analysisBinding':{'reports':{'wf':{'analysisId':source['id'],'path':'wf.json'}}}}}]}
        with patch('backend.analysis_datasets.canvas_projects',return_value={'project':project}):
            plan=file_lifecycle.preview('analyses',source['id'],'project')
        self.assertEqual([r['consumer'] for r in plan['handoffs']],['分组','分组草稿'])
        self.assertIn('快照',plan['handoffs'][0]['detail'])
        self.assertIn('重新选择',plan['handoffs'][1]['detail'])

    def analysis_project(self, binding, sibling=None):
        def card(key, bindings):
            return {'id':key,'data':{'kind':'analysis','label':key,'executionMode':'analysis',
                                     'stageSequence':9,'stageSlug':'analysis','analysisBinding':bindings}}
        return {'id':'project','name':'project','remoteSlug':'project','edges':[],
                'nodes':[card('card',binding),card('other',sibling or {})]}

    def test_analysis_card_owns_only_its_runs_and_restores_together(self):
        attempt,source=self.attempt()
        row,current=self.analysis(owner_node_id='a',sources=[{'kind':'attempt','attempt_id':attempt['id']}])
        older,history=self.analysis('c'*32)
        report,upstream=self.analysis('d'*32)
        shared,common=self.analysis('e'*32)
        project=self.analysis_project({'resultId':row['id'],'attemptId':attempt['id'],
            'runIds':[row['id'],older['id'],shared['id'],'f'*32],
            'reports':{'wf':{'nodeId':'other','analysisId':report['id'],'path':'wf.json'}}},
            {'resultId':shared['id'],'runIds':[report['id']]})
        plan=file_lifecycle.preview('nodes','card','project',project)
        self.assertTrue(plan['analysis_card'])
        self.assertEqual(plan['shared_runs'],1)
        self.assertEqual({a['path'] for a in plan['assets']},{str(current),str(history)})
        self.assertNotIn(row['id'],[r['key'] for r in file_lifecycle.preview('nodes','a','project',project)['records']])
        selected=next(a['id'] for a in plan['assets'] if a['key']==older['id'])
        receipt=file_lifecycle.execute('nodes','card',project,'project',[selected])
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        self.assertFalse(history.exists())
        self.assertTrue(all(p.exists() for p in (source,upstream,common,current)))
        self.assertFalse(recycle.is_recycled('analyses',shared['id']))
        self.assertTrue(recycle.is_recycled('analyses',row['id']))
        restored=recycle.restore('nodes',receipt['key'])
        self.assertTrue(restored['remote_cleaned'])
        self.assertFalse(recycle.is_recycled('analyses',row['id']))
        self.assertFalse(recycle.is_recycled('analyses',older['id']))

    def test_analysis_card_keep_default_and_recheck_ownership(self):
        row,folder=self.analysis()
        project=self.analysis_project({'resultId':row['id']})
        asset=file_lifecycle.preview('nodes','card','project',project)['assets'][0]
        project['nodes'][1]['data']['analysisBinding']={'runIds':[row['id']]}
        with self.assertRaisesRegex(ValueError,'重新打开'):
            file_lifecycle.execute('nodes','card',project,'project',[asset['id']])
        project['nodes'][1]['data']['analysisBinding']={}
        receipt=file_lifecycle.execute('nodes','card',project,'project')
        self.assertFalse(receipt['assets'])
        self.assertTrue(folder.exists())
        self.assertTrue(recycle.is_recycled('analyses',row['id']))

    def test_analysis_card_never_deletes_an_adopted_external_directory_even_if_suffix_matches(self):
        row,folder=self.analysis(adopted_completed_analysis=True,original_analysis_remote_path='/external')
        project=self.analysis_project({'resultId':row['id']})
        with patch('backend.analysis_datasets.canvas_projects',return_value={'project':project}):
            plan=file_lifecycle.preview('nodes','card','project')
        asset=plan['assets'][0]
        self.assertIn('补登记',asset['blocked'])
        with self.assertRaisesRegex(ValueError,'不可清理'):
            file_lifecycle.execute('nodes','card',project,'project',[asset['id']])
        self.assertTrue(folder.exists())

    def test_analysis_card_excludes_foreign_and_recycled_runs_and_offers_active(self):
        foreign,_=self.analysis(project_id='foreign')
        local,_=self.analysis('c'*32,location='local')
        active,_=self.analysis('d'*32,state='RUNNING')
        recycled,_=self.analysis('e'*32)
        recycle.move('analyses',recycled['id'])
        project=self.analysis_project({'runIds':[x['id'] for x in (foreign,local,active,recycled)]})
        plan=file_lifecycle.preview('nodes','card','project',project)
        self.assertEqual({r['key'] for r in plan['records']},{local['id'],active['id']})
        self.assertEqual(len(plan['assets']),1)
        self.assertIsNone(plan['assets'][0]['blocked'])
        self.assertEqual(plan['assets'][0]['owner_state'],'RUNNING')
        self.assertFalse(recycle.is_recycled('analyses',active['id']))

    @staticmethod
    def shell(alias, script, **kwargs):
        result=subprocess.run(['/bin/sh','-c',script],capture_output=True,text=True,timeout=10)
        return {'exit_code':result.returncode,'stdout':result.stdout,'stderr':result.stderr}

    def test_retain_purge_later_clean_and_keep_linked_neighbor(self):
        record,path=self.attempt()
        (path/'WAVECAR').write_bytes(b'scientific input')
        neighbor=self.remote/'external-WAVECAR'
        os.link(path/'WAVECAR',neighbor)
        key=record['id']
        with patch.object(ex,'ssh',side_effect=AssertionError('keep and purge are local')):
            result=file_lifecycle.execute('attempts',key)
            self.assertTrue(result['recycled'])
            recycle.purge('attempts',key,True)
        self.assertTrue(path.is_dir())
        asset,=file_lifecycle.list_assets()
        self.assertEqual((asset['alias'],asset['path']),('mock-a',str(path)))
        file_lifecycle.queue([asset['id']])
        with patch.object(ex,'ssh',side_effect=self.shell):
            file_lifecycle.tick()
        self.assertEqual(file_lifecycle.list_assets()[0]['state'],'deleted')
        self.assertFalse(path.exists())
        self.assertEqual(neighbor.read_bytes(),b'scientific input')

    def test_multi_host_partial_success_and_retry_never_deletes_analysis_sources(self):
        first,source=self.attempt()
        second,analysis=self.analysis(sources=[{'kind':'attempt','attempt_id':first['id']}])
        sibling,other=self.attempt('c'*32,alias='mock-c')
        assets=[]
        for kind,record in [('analyses',second),('attempts',sibling)]:
            preview=file_lifecycle.preview(kind,record['id'])
            result=file_lifecycle.execute(kind,record['id'],asset_ids=[preview['assets'][0]['id']])
            assets.extend(result['assets'])
        def offline(alias,script,**options):
            if alias=='mock-c':
                return {'exit_code':None,'transport_state':'NOT_SENT','stderr':'offline'}
            return self.shell(alias,script,**options)
        with patch.object(ex,'ssh',side_effect=offline):file_lifecycle.tick()
        statuses={row['alias']:row['state'] for row in file_lifecycle.list_assets()}
        self.assertEqual(statuses,{'mock-b':'deleted','mock-c':'waiting'})
        self.assertTrue(source.is_dir())
        self.assertFalse(analysis.exists())
        self.assertTrue(other.is_dir())
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        self.assertFalse(other.exists())

    def test_lost_receipt_only_checks_original_quarantine_and_preserves_recreated_directory(self):
        record,path=self.analysis()
        key=record['id']
        asset=file_lifecycle.preview('analyses',key)['assets'][0]
        file_lifecycle.execute('analyses',key,asset_ids=[asset['id']])
        def lose(alias,script,**options):
            self.assertEqual(self.shell(alias,script)['exit_code'],0)
            return {'exit_code':None,'transport_state':'UNCERTAIN','stderr':'lost acknowledgement'}
        with patch.object(ex,'ssh',side_effect=lose):file_lifecycle.tick()
        self.assertEqual(file_lifecycle.list_assets()[0]['state'],'unknown')
        path.mkdir()
        (path/'request.json').write_text(json.dumps({'analysis_id':key}))
        (path/'new-content').touch()
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        self.assertEqual(file_lifecycle.list_assets()[0]['state'],'blocked')
        self.assertTrue((path/'new-content').exists())

    def _interrupted_cleanup(self):
        record,path=self.analysis()
        asset=file_lifecycle.preview('analyses',record['id'])['assets'][0]
        operation=file_lifecycle.execute('analyses',record['id'],asset_ids=[asset['id']])['operation']
        with patch.object(ex,'ssh',return_value={'exit_code':None,'transport_state':'UNCERTAIN','stderr':'not executed'}):
            file_lifecycle.tick()
        with patch.object(ex,'ssh',side_effect=self.shell):
            file_lifecycle.tick()
        self.assertTrue(path.is_dir())
        self.assertEqual(file_lifecycle.list_assets()[0]['state'],'blocked')
        return asset['id'],path,operation

    def test_explicit_repreview_recovers_interrupted_cleanup_with_new_operation(self):
        asset_id,path,old_operation=self._interrupted_cleanup()
        old_token=file_lifecycle._stored(asset_id)['token']
        with self.assertRaisesRegex(ValueError,'原清理状态已变化'):
            file_lifecycle.queue([asset_id],check_operation='other-operation')
        self.assertEqual(file_lifecycle.queue([asset_id],check_operation=old_operation)['operation'],old_operation)
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        with patch.object(ex,'ssh',side_effect=self.shell) as ssh, \
             patch.object(site_registration,'connection_identity',return_value={'hostname':'fixture'}):
            preview=file_lifecycle.preview_recovery(asset_id)
            self.assertFalse(ssh.call_args.kwargs['mutating'])
            self.assertNotIn('rm -rf',ssh.call_args.args[1])
            self.assertTrue(path.is_dir())
            new=file_lifecycle.confirm_recovery(asset_id,preview['token'])
            with self.assertRaises(ValueError):file_lifecycle.confirm_recovery(asset_id,preview['token'])
            file_lifecycle.tick()
        self.assertFalse(path.exists())
        self.assertNotEqual(new['operation'],old_operation)
        self.assertNotEqual(file_lifecycle._stored(asset_id)['token'],old_token)
        self.assertEqual(file_lifecycle.operation_status(old_operation)[0]['state'],'blocked')
        self.assertEqual(file_lifecycle.operation_status(new['operation'])[0]['state'],'deleted')

    def test_replacement_after_recovery_preview_requires_another_confirmation(self):
        asset_id,path,_=self._interrupted_cleanup()
        with patch.object(ex,'ssh',side_effect=self.shell), \
             patch.object(site_registration,'connection_identity',return_value={'hostname':'fixture'}):
            preview=file_lifecycle.preview_recovery(asset_id)
            path.rename(path.with_name('old-instance'))
            path.mkdir()
            (path/'request.json').write_text(json.dumps({'analysis_id':path.name}))
            file_lifecycle.confirm_recovery(asset_id,preview['token'])
            file_lifecycle.tick()
            file_lifecycle.queue([asset_id])
            file_lifecycle.tick()
        self.assertTrue(path.is_dir())
        self.assertTrue(file_lifecycle.list_assets()[0]['recovery_required'])

    def test_project_preview_allows_cleaning_source_of_analysis_recycled_in_same_batch(self):
        a,path=self.attempt()
        queued,_=self.analysis(state='WAIT_RESOURCE',sources=[{'kind':'attempt','attempt_id':a['id']}])
        plan=file_lifecycle.preview('projects','project')
        source=next(x for x in plan['assets'] if x['kind']=='attempts')
        self.assertIsNone(source['blocked'])
        project={'id':'project','name':'project','remoteSlug':'project','edges':[],'nodes':[]}
        receipt=file_lifecycle.execute('projects','project',project,asset_ids=[source['id']])
        self.assertTrue(recycle.is_recycled('analyses',queued['id']))
        self.assertEqual(receipt['assets'][0]['state'],'pending')
        with patch.object(ex,'ssh',side_effect=self.shell):
            file_lifecycle.tick()
        self.assertFalse(path.exists())

    def test_batch_preview_keeps_outside_queued_and_in_batch_running_readers(self):
        a,_=self.attempt()
        sources=[{'kind':'attempt','attempt_id':a['id']}]
        outside,_=self.analysis(state='QUEUED',project_id='other-project',sources=sources)
        running,_=self.analysis('c'*32,state='RUNNING',sources=sources)
        plan=file_lifecycle.preview('projects','project')
        source=next(x for x in plan['assets'] if x['kind']=='attempts')
        self.assertIsNone(source['blocked'])
        blocker=' '.join(source['references'])
        self.assertIn(outside['id'][:12],blocker)
        self.assertIn(running['id'][:12],blocker)

    def test_source_and_active_blockers_and_node_scope(self):
        a,_=self.attempt()
        b,_=self.attempt('c'*32,node='b')
        queued,_=self.analysis(state='QUEUED',sources=[{'kind':'attempt','attempt_id':a['id']},{'kind':'attempt','attempt_id':b['id']}])
        project={'id':'project','name':'project','remoteSlug':'project','edges':[],
                 'nodes':[{'id':k,'data':{'label':k,'kind':'scf','executionMode':'vasp','stageSequence':3,'stageSlug':'scf'}} for k in ('a','b')]}
        plan=file_lifecycle.preview('nodes','a','project')
        self.assertEqual(plan['records'],[{'kind':'attempts','key':a['id']}])
        self.assertIsNone(plan['assets'][0]['blocked'])
        self.assertIn('分析 '+queued['id'][:12],plan['assets'][0]['references'])
        receipt=file_lifecycle.execute('nodes','a',project,project_id='project')
        self.assertFalse(recycle.is_recycled('analyses',queued['id']))
        self.assertFalse(recycle.is_recycled('attempts',b['id']))
        view=recycle.workspace_after_recycle({'activeId':'project','projects':[project]})
        self.assertEqual([n['id'] for n in view['projects'][0]['nodes']],['b'])
        restored=recycle.restore('nodes',receipt['key'])
        self.assertEqual(restored['node']['id'],'a')
        self.assertFalse(recycle.is_recycled('attempts',a['id']))

    def test_active_recycled_attempt_remains_available_for_worker_refresh(self):
        record,_=self.attempt(state='RUNNING',config={'alias':'mock','scheduler':'pbs'})
        recycle.move('attempts',record['id'])
        self.assertNotIn(record['id'],[row['id'] for row in ex.history()])
        with patch.object(ex,'ssh',side_effect=AssertionError('supplied scheduler receipt is sufficient')):
            refreshed=ex.refresh(record['id'],poll_receipt={'exit_code':None,'stderr':'fixture disconnect'},automatic=True)
        self.assertEqual(refreshed['tracking_error'],'fixture disconnect')
        self.assertEqual(file_lifecycle.list_assets()[0]['owner_state'],'RUNNING')


    def test_empty_mixed_states_retains_owned_directories_for_explicit_cleanup(self):
        a,path=self.attempt(state='UNKNOWN',config={'alias':'mock','scheduler':'pbs'}, job_id='123.mock')
        b,folder=self.analysis(state='UNKNOWN')
        c,cancelled=self.analysis('c'*32,state='CANCELLED')
        d,failed=self.attempt('d'*32,state='FAILED')
        with patch.object(ex,'ssh',side_effect=AssertionError('local purge must not use SSH')):
            for kind,row in [('attempts',a),('analyses',b),('analyses',c),('attempts',d)]:
                recycle.move(kind,row['id'])
            receipt=recycle.empty(recycle.all_items(),True)
            self.assertEqual(len(receipt['deleted']),4)
            self.assertFalse(recycle.all_items())
            self.assertTrue(all(p.exists() for p in (path,folder,cancelled,failed)))
        assets=file_lifecycle.list_assets()
        self.assertEqual(len(assets),4)
        file_lifecycle.queue([item['id'] for item in assets if item['key']!=d['id']])
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        self.assertTrue(failed.exists())
        self.assertFalse(any(p.exists() for p in (path,folder,cancelled)))

    def test_single_confirmed_running_attempt_with_references(self):
        row,path=self.attempt(state='RUNNING',job_id='456.mock',config={'alias':'mock-a','scheduler':'pbs'})
        child,other=self.analysis(state='UNKNOWN',sources=[{'attempt_id':row['id']}])
        asset,=file_lifecycle.preview('attempts',row['id'],'project')['assets']
        self.assertIsNone(asset['blocked'])
        self.assertTrue(asset['references'])
        receipt=file_lifecycle.execute('attempts',row['id'],project_id='project',asset_ids=[asset['id']])
        self.assertTrue(receipt['recycled'])
        self.assertEqual(receipt['assets'][0]['state'],'pending')
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        self.assertFalse(path.exists())
        self.assertTrue(other.exists())
        self.assertEqual(ex.get(row['id'])['state'],'RUNNING')

    def test_manual_cleanup_does_not_bypass_wrong_directory_owner(self):
        row,path=self.attempt(state='UNKNOWN')
        (path/'_fpilot/attempt.json').write_text(json.dumps({'id':'wrong'}))
        plan=file_lifecycle.preview('attempts',row['id'])
        file_lifecycle.execute('attempts',row['id'],asset_ids=[plan['assets'][0]['id']])
        with patch.object(ex,'ssh',side_effect=self.shell):file_lifecycle.tick()
        self.assertTrue(path.exists())
        self.assertEqual(file_lifecycle.list_assets()[0]['state'],'failed')


class PlotTemporaryTests(unittest.TestCase):
    def test_sweep_preserves_recent_selection_and_final_reports(self):
        from backend.compact_plots import SELECTION_SWEEP
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            stale=root/('selection-'+'a'*64+'.json.gz')
            current=root/('selection-'+'b'*32+'.json.gz')
            other=root/'selection-user-report.json.gz'
            final=root/'data-full.npz'
            for path in (stale,current,other,final):path.touch()
            for path in (stale,other,final):os.utime(path,(time.time()-7200,)*2)
            exec(SELECTION_SWEEP,{'output':current,'time':time,'re':re})
            self.assertFalse(stale.exists())
            self.assertTrue(all(path.exists() for path in (current,other,final)))


class SnapshotCleanupTests(unittest.TestCase):
    def test_collect_only_unpublished_unreferenced_blobs_under_sync_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary).resolve()
            req={'snapshot_directory':True,'project_id':'project'}
            pid=root/'project'
            objects=pid/'objects';objects.mkdir(parents=True)
            versions=pid/'versions';versions.mkdir()
            def put(raw,old=True):
                sha=hashlib.sha256(raw).hexdigest()
                path=objects/sha
                path.write_bytes(raw)
                if old:os.utime(path,(time.time()-172800,)*2)
                return sha
            historical=put(b'historical-only bytes')
            current=put(b'current-only bytes')
            orphan=put(b'orphan')
            recent=put(b'recent upload',False)
            def publish(sha,generation):
                manifest=put(json.dumps({'project':{'id':'project'},'files':{'f':{'sha256':sha}}}).encode())
                state={'project_id':'project','version':manifest,'generation':generation,'owner':None}
                (versions/(manifest+'.json')).write_text(json.dumps(state))
                (pid/'state.json').write_text(json.dumps(state))
                return manifest
            old_manifest=publish(historical,1)
            new_manifest=publish(current,2)
            preview=sync_remote.run(root,{**req,'action':'gc-preview'})
            self.assertEqual([v['sha256'] for v in preview['candidates']],[orphan])
            remove={**req,'action':'gc-remove','state':preview['state'],'server':preview['server'],
                    'selected':[orphan],'device':'test','token':'test'}
            held=pid/'operation.json';held.write_text('{}')
            with self.assertRaisesRegex(ValueError,'已有上传'):sync_remote.run(root,remove)
            held.unlink()
            with self.assertRaisesRegex(ValueError,'已发布'):sync_remote.run(root,{**remove,'selected':[historical]})
            self.assertEqual(sync_remote.run(root,remove)['deleted'],[orphan])
            self.assertEqual({f.name for f in objects.iterdir()},{historical,current,recent,old_manifest,new_manifest})
            self.assertFalse(held.exists())
