"""Bounded grants, entirely local with synthetic scheduler evidence."""
import hashlib
import json
import unittest
from unittest.mock import patch
import test_task_recovery as fx
import test_failure_rules as fr
from backend import auto_recovery as auto, execution as ex, scans, task_recovery as recovery
from backend import failure_rules as rules, servers, workbench_settings


def options(**changes):
    return dict(dict(confirm=True,rule_ids=['one'],budget=3,threshold=3,priority='original'),**changes)


def update(record,**changes):
    record.update(changes)
    with ex.db() as db:
        db.execute('UPDATE attempts SET state=?,body=? WHERE id=?',(record['state'],json.dumps(record),record['id']))


class Automatic(unittest.TestCase):
    setUp=fx.TaskRecoveryTests.setUp
    tearDown=fx.TaskRecoveryTests.tearDown
    batch=fx.TaskRecoveryTests.batch
    record=fx.TaskRecoveryTests.record
    mocks=fx.TaskRecoveryTests.mocks

    def setup_batch(self,plan=None,**opts):
        b=self.batch('ACTIVE')
        b['failure_policy']=rules.freeze(fr.save(plan or fr.plan()))
        b['authorization'].update(settings_snapshot={'date':'fixed'},candidates=[dict(node='node01',cores=48,
            profile={'ppn':48},script_sha256=hashlib.sha256(b'true').hexdigest())])
        auto.issue(b,'scans',options(**opts))
        scans.save(b)
        self.b=b
        self.grant=b['failure_policy']['auto_grant']
        check=patch.object(workbench_settings,'assert_current')
        check.start();self.addCleanup(check.stop)
        return b

    def failure(self,index=0,state='FAILED',**fields):
        r=self.record(self.b,index,state)
        update(r,**dict(dict(job_id='1.mock',scan_case_table_hash=self.b['case_table_hash'],evidence={'scheduler_state':'F'}),**fields))
        return r

    def change(self,action):
        return auto.change('p','scans',self.b['id'],self.grant['id'],action)

    def tick(self,priority='original'):
        self.assertEqual(auto.tick(priority,{}),[])
        return auto.status(scans.get(self.b['id']))

    def test_exactly_once_and_priority(self):
        b=self.setup_batch(priority='recovery')
        r=self.failure()
        stack,prep,send=self.mocks()
        with stack:
            self.assertEqual(self.tick()['used'],0)
            status=self.tick('recovery')
            self.assertEqual(send.call_count,1,status)
            self.tick('recovery');recovery.tick()
            self.assertEqual((prep.call_count,send.call_count),(1,1))
        new=ex.get(scans.get(b['id'])['cases'][0]['attempt_id'])
        self.assertEqual(new['recovery_of'],r['id'])
        self.assertEqual(new['auto_grant_id'],self.grant['id'])
        self.assertEqual(new['rule_history'][0]['rule_id'],'one')

    def test_trip_resume_budget_revoke(self):
        self.setup_batch(threshold=2,budget=1)
        self.failure(0);self.failure(1)
        stack,prep,send=self.mocks()
        with stack:
            self.assertEqual(self.tick()['state'],'TRIPPED')
            self.assertEqual(prep.call_count,0)
            self.change('resume')
            self.assertEqual(self.tick()['used'],1)
            self.tick()
            self.assertEqual(send.call_count,1)
            self.change('revoke')
            with self.assertRaisesRegex(ValueError,'撤销'):self.change('resume')

    def test_never_unknown_cancel_no_job_no_terminal(self):
        self.setup_batch()
        self.failure(0,'UNKNOWN');self.failure(1,'CANCELLED')
        stack,prep,send=self.mocks()
        with stack:
            self.assertEqual(self.tick()['used'],0)
            for i,fields in enumerate([dict(job_id=None),dict(evidence={})]):
                update(ex.get(self.b['cases'][i]['attempt_id']),state='FAILED',**fields)
            self.assertEqual(len(self.tick()['blocked']),2)
            self.assertFalse(prep.called or send.called)

    def test_no_implicit_permission_or_unsupported_actions(self):
        b=self.batch('ACTIVE')
        with self.assertRaisesRegex(ValueError,'方案'):auto.issue(b,'scans',options())
        for opts in [dict(confirm=False),dict(confirm=1),dict(rule_ids=[]),dict(budget=0),dict(threshold=1),
                     dict(priority='unsafe'),dict(budget=True),dict(unknown=True),dict(rule_ids=['missing'])]:
            with self.subTest(opts=opts),self.assertRaises(ValueError):self.setup_batch(**opts)
        for rule in [dict(patch='ENCUT=700'),dict(patch='NELM=80; ISMEAR=1'),dict(patch='NSW=5'),
                     dict(patch='ALGO=custom'),dict(action='notify'),dict(restart='both'),dict(enabled=False)]:
            with self.subTest(rule=rule),self.assertRaises(ValueError):self.setup_batch(fr.plan(**rule))
        with self.assertRaises(ValueError):fr.plan(stage='wannier90',patch='dis_win_min=-4')
        with self.assertRaises(ValueError):fr.plan(stage='wannier90',patch='num_iter=100',restart='both')

    def test_queued_pause_resume_and_revoke(self):
        b=self.setup_batch()
        r=self.failure()
        stack,prep,send=self.mocks()
        with stack:
            busy=dict(resource_ready=False,node_status='BUSY',capacity_wait=True,script='true',profile={'ppn':48},blockers=['selected node CPUS_FREE must be greater than zero'])
            with patch.object(servers,'preview_for_prepare',return_value=busy):
                result=self.tick()
                self.assertEqual(result['used'],1,result)
            self.assertFalse(send.called)
            key=result['reservations'][0]['operation']
            self.change('pause')
            recovery.process(key);recovery.tick();self.tick()
            self.assertFalse(prep.called)
            self.change('resume')
            scans.pause(b['id'],'p');self.tick();self.assertFalse(send.called)
            scans.resume(b['id'],'p');self.tick()
            self.assertEqual(send.call_count,1)
            with self.assertRaisesRegex(ValueError,'自动恢复'):recovery.confirm(key,'p')
            self.b=scans.get(b['id'])
            self.failure(1)
            with patch.object(servers,'preview_for_prepare',return_value=busy):
                result=self.tick()
            later=result['reservations'][-1]['operation']
            self.change('revoke')
            recovery.tick();self.tick()
            self.assertEqual(send.call_count,1)
            self.assertEqual(recovery.read(later)['items'][0]['dispatch_state'],'SUPERSEDED')
            self.assertEqual(ex.get(r['id'])['state'],'FAILED')

    def test_no_replay_when_receipt_lost(self):
        self.setup_batch()
        self.failure()
        def unknown(key):
            ex.save({**ex.get(key),'state':'UNKNOWN'})
            raise OSError('receipt lost')
        stack,prep,send=self.mocks(unknown)
        with stack:
            for _ in range(3):status=self.tick()
            self.assertEqual((prep.call_count,send.call_count),(1,1))
            self.assertEqual(status['reservations'][0]['state'],'回执待核查')

    def test_manual_after_drift_or_missing_ledger(self):
        b=self.setup_batch()
        self.failure()
        stack,prep,send=self.mocks()
        with stack:
            with patch.object(servers,'preview_for_prepare',return_value=dict(resource_ready=True,script='other')):
                result=self.tick()
            self.assertIn('脚本',next(iter(result['blocked'].values())))
            self.tick();self.assertFalse(prep.called)
            b['failure_policy']['plan']['rules'][0]['patch']='NELM=777'
            scans.save(b)
            self.assertEqual(auto.status(b)['state'],'UNAVAILABLE')
            self.assertTrue(auto.tick('original',{}))
            with ex.db() as db:db.execute('DELETE FROM auto_recovery')
            self.assertEqual(auto.status(b)['state'],'UNAVAILABLE')
            self.tick();self.assertFalse(send.called)

    def test_exhausted_rule_falls_through_only_to_authorized_rule(self):
        p=fr.plan(exhausted='next')
        p.rules.append(p.rules[0].model_copy(update=dict(id='two',name='第二级',patch='NELM=140')))
        self.setup_batch(p,rule_ids=['one','two'])
        self.failure()
        def fail_again(key):
            return ex.save({**ex.get(key),'state':'FAILED','job_id':'new.mock','evidence':{'scheduler_state':'F'}})
        stack,prep,send=self.mocks(fail_again)
        with stack:
            for _ in range(4):result=self.tick()
            self.assertEqual(send.call_count,2,result)
            self.assertEqual([r['rule'] for r in result['reservations']],['首级','第二级'])

    def test_final_dispatch_gate_revoked_after_prepare(self):
        self.setup_batch()
        self.failure()
        def submit(key):
            record=ex.get(key)
            record['script']=ex.with_exit_trap('true')
            with ex.db() as db:auto.dispatch_gate(db,record)
            self.change('revoke')
            with ex.db() as db:auto.dispatch_gate(db,record)
            raise AssertionError('revoked grant crossed dispatch gate')
        stack,prep,send=self.mocks(submit)
        with stack:
            status=self.tick()
            self.assertEqual(status['state'],'REVOKED',status)
            self.assertEqual(status['reservations'][0]['state'],'已停止')
            self.assertEqual(send.call_count,1)
            self.tick();recovery.tick();self.assertEqual(send.call_count,1)

    def test_worker_priority_and_tracking_only(self):
        from backend import worker,chain_runs
        order=[]
        with patch('backend.remote_health.due',return_value=[]),patch('backend.extension_runs.tick'),patch('backend.file_lifecycle.tick'), \
                patch.object(scans,'tick',side_effect=lambda **kw:order.append('scan')), \
                patch.object(chain_runs,'tick',side_effect=lambda **kw:order.append('chain')), \
                patch.object(auto,'tick',side_effect=lambda priority,capacity:order.append(priority) or []):
            worker.tick(tracking_only=True)
            self.assertEqual(order,[])
            worker.tick()
            self.assertEqual(order,['recovery','scan','chain','original'])

    def test_grant_replay_never_replenishes_budget(self):
        f=fr.scan_fixture.InitialScanDispatchTests()
        f.setUp();self.addCleanup(f.tearDown)
        b=f.frozen()
        payload={**f.payload(b),'failure_plan':fr.save(fr.plan()),'auto_recovery':options()}
        stack,prep,send=f.mocks()
        with stack:
            result=scans.authorize_and_dispatch(b['id'],**payload)
            grant=auto.status(result)['grant']
            auto.change('p','scans',b['id'],grant['id'],'revoke')
            again=scans.authorize_and_dispatch(b['id'],**payload)
            self.assertEqual(auto.status(again)['state'],'REVOKED')
            with self.assertRaises(ValueError):
                scans.authorize_and_dispatch(b['id'],**{**payload,'auto_recovery':options(budget=50)})
            self.assertEqual(send.call_count,1)
        f.doCleanups()

    def test_pipeline_with_final_gate(self):
        from backend import remote_transport
        b=self.batch('ACTIVE')
        config={**servers.DEFAULT,'alias':'d-test','queue':'batch','mpi_executable':'/opt/mpi/mpirun','vasp_executable':'/opt/vasp/vasp_std','environment_script':'/opt/env.sh'}
        profile=servers.profile(config,'node01',4)
        script=servers.pbs.render_script(profile);calls=[]
        b['authorization'].update(config=config,cores=4,settings_snapshot=workbench_settings.snapshot('d-test','vasp_std',config,None),
            candidates=[dict(node='node01',cores=4,profile=profile,script_sha256=hashlib.sha256(script.encode()).hexdigest())])
        b['failure_policy']=rules.freeze(fr.save(fr.plan()))
        auto.issue(b,'scans',options())
        scans.save(b);self.b=b;self.grant=b['failure_policy']['auto_grant']
        old=self.failure()
        def remote(alias,command,input_bytes=None,**kw):
            calls.append(command)
            if '.submit-once' in command:return {'exit_code':0,'stdout':'FPILOT_JOB_ID=777.mock\n','stderr':''}
            return {'exit_code':0,'stdout':'FPILOT_ROOT_ABS=/home/test/work\nFPILOT_ROOT_SNAPSHOT=1:2:3:4\n','stderr':''}
        rendered=dict(resource_ready=True,profile=profile,script=script,blockers=[])
        with patch.object(servers,'validate',side_effect=lambda c:c),patch.object(servers,'capacity_probe',return_value={'id':'mock'}),patch.object(servers,'preview',return_value=rendered),patch.object(remote_transport,'_interpreter',return_value='/usr/bin/python3'),patch.object(ex,'ssh',side_effect=remote):
            status=self.tick()
            self.assertEqual(status['used'],1,status)
            op=recovery.read(status['reservations'][0]['operation'])
            self.assertEqual(op['items'][0].get('job_id'),'777.mock',op['items'][0])
            self.tick()
            self.assertEqual(sum('.submit-once' in c for c in calls),1)
            self.assertEqual(ex.get(old['id'])['state'],'FAILED')


class WindowRecovery(unittest.TestCase):
    def test_window_evidence_requires_positive_counters(self):
        from backend.wannier_execution import window_exhaustion
        win='num_iter = 10\ndis_num_iter = 25\n'
        output='FPILOT_DIS_FAILED=1\nFPILOT_DIS=0\nFPILOT_DIS_STEP=25\nFPILOT_LOC_STEP=10\nFPILOT_LOC_MET=0\n'
        flags=window_exhaustion(output,win,False)
        self.assertTrue(flags['disentanglement_exhausted'])
        self.assertFalse(flags['localization_exhausted'])
        self.assertFalse(window_exhaustion(output,win,True)['disentanglement_exhausted'])
        self.assertFalse(any(window_exhaustion('',win,False).values()))

    def test_auto_checkpoint(self):
        import test_wannier_windows as fixture
        from backend import wannier_execution as w, source_files
        f=fixture.WindowDispatchTests();f.setUp();self.addCleanup(f.tearDown)
        # Clean checkouts do not contain developer host-specific job scripts.
        scripts=f.root/'scripts'
        scripts.mkdir()
        (scripts/'jutai-1.pbs').write_text(
            '#!/bin/bash\n#PBS -N w90\n#PBS -q batch\n#PBS -l nodes=node01:ppn=2\n'
            '#PBS -l walltime=01:00:00\ncd "$PBS_O_WORKDIR"\nwannier90.x wannier90\n',
            encoding='utf-8',
        )
        f.stack.enter_context(patch.object(w,'SCRIPT_DIR',scripts))
        plan=fr.save(fr.plan(stage='wannier90',cause='localize',patch='num_iter=300',restart='checkpoint'))
        batch=f.freeze()
        config={'alias':'jutai-1','scheduler':'pbs','remote_workspace_root':'$HOME/230269265lht'}
        choices=[{'node':'node01','cores':2,'reason':''},{'node':'node02','cores':2,'reason':''}]
        with patch.object(servers,'probe',return_value={'id':'probe'}),patch.object(servers,'preview',side_effect=f.rendered):
            reviewed=scans.resource_preview(batch['id'],'project',config,choices)['previews']
            b=scans.authorize(batch['id'],'project',batch['case_table_hash'],config,candidates=choices,approved_previews=reviewed,
                   max_parallel=2,failure_plan=plan,auto_recovery=options(allow_restart=True))
        self.assertEqual(f.tick(),2)
        first=ex.get(scans.get(b['id'])['cases'][0]['attempt_id'])
        def observe(record,sha):
            output='FPILOT_EXIT=0\nFPILOT_DONE=1\nFPILOT_FINAL=1\nFPILOT_LOC_MET=0\nFPILOT_LOC_STEP=30\n'
            output+='FPILOT_WIN_SHA256='+sha+'\njob_state = C\nExit_status = 0\n'
            with patch.object(ex,'ssh',return_value=dict(exit_code=0,stdout=output,stderr='')):
                return w.refresh(record['id'])
        second=ex.get(scans.get(b['id'])['cases'][1]['attempt_id'])
        self.assertNotIn('localization_exhausted',observe(second,'0'*64)['evidence'])
        actual=observe(first,w.configuration(first['bundle_id'])['win_sha256'])
        self.assertTrue(actual['evidence']['localization_exhausted'])
        self.assertEqual(rules.evaluate(actual,plan)['cause'],'localize')
        calls=[]
        def remote(alias,command,input_bytes=None,**kw):
            calls.append(command);return {'exit_code':0,'stdout':'FPILOT_JOB_ID=12345.mock\n','stderr':''}
        def snapshot(alias,path,names,*args,**kw):
            return {names[0]:{'size_bytes':100,'mtime':'chk-time','verification_mode':'metadata'}} if names==['wannier90.chk'] else f.source
        with patch.object(servers,'validate',side_effect=lambda c:c),patch.object(servers,'capacity_probe',return_value={'id':'mock'}),patch.object(servers,'preview',side_effect=f.rendered),patch.object(ex,'ssh',side_effect=remote),patch.object(w.remote_paths,'parse_workspace_probe',return_value={'absolute_path':'/home/u/230269265lht'}),patch.object(source_files,'snapshot',side_effect=snapshot):
            self.assertEqual(auto.tick('original',{}),[])
            status=auto.status(scans.get(b['id']))
            self.assertEqual(status['used'],1,status)
            op=recovery.read(status['reservations'][0]['operation'])
            self.assertEqual(op['items'][0].get('job_id'),'12345.mock',op['items'][0].get('error') or op['items'][0].get('waiting_reason'))
            new=ex.get(op['items'][0]['attempt_key'])
            self.assertIn('num_iter = 300',w.configuration(new['bundle_id'])['win'])
            self.assertEqual(new['source_file_plan']['wannier90.chk']['mode'],'reflink-or-copy')


class BatchRecovery(unittest.TestCase):
    def test_fifty_materials_resume_only_failed_branch(self):
        from backend import chain_runs as chains
        fixture=fr.batch_fixture.StructureBatchTests()
        fixture.setUp();self.addCleanup(fixture.tearDown)
        run=fixture.freeze(fixture.members(50),2)
        payload=fixture.payload(run)
        payload['config']['scheduler']='pbs'
        p=fr.save(fr.plan(cause='nsw',stage='relax',patch='NSW=8'))
        def finish(key):
            r=ex.get(key)
            name=r['chain_step_id']
            state={'r0':'FAILED','r1':'UNKNOWN','r3':'CANCELLED'}.get(name,'COMPLETED')
            ok=name!='r2' or bool(r.get('auto_grant_id'))
            evidence=dict(scheduler_state='C',vasp_timing=True,ediff_reached=True,ionic_converged=ok,last_ionic_step=3)
            return ex.save({**r,'state':state,'evidence':evidence,'job_id':'sim-'+name})
        stack,prep,send=fixture.dispatch_mocks(submit=finish)
        with stack,patch.object(servers,'validate',side_effect=lambda c:c),patch.object(servers,'capacity_probe',return_value={'id':'mock'}):
            chains.authorize_and_dispatch(run['id'],**payload,failure_plan=p,auto_recovery=options())
            for _ in range(3):chains._advance(run['id'])
            run=chains.get(run['id'])
            self.assertEqual(sum(s['state']=='DONE' for s in run['steps']),92)
            self.assertEqual(send.call_count,96)
            self.assertEqual(auto.tick('original',{}),[])
            result=rules.report('p','chains',run['id'])
            self.assertEqual(send.call_count,97,result['automatic'])
            for _ in range(3):chains._advance(run['id'])
            self.assertEqual(auto.tick('original',{}),[])
            self.assertEqual(send.call_count,98)
            latest=chains.get(run['id'])
            self.assertEqual(sum(s['state']=='DONE' for s in latest['steps']),94)
            self.assertEqual(auto.status(latest)['used'],1)
