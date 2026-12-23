"""Local fixtures and simulated dispatch only."""
import copy
import json
import unittest
from unittest.mock import patch

import test_scan_initial_dispatch as scan_fixture
import test_structure_batch_runs as batch_fixture
import test_task_recovery as fixture
import test_chain_runs as chain_fixture
from backend import failure_rules as rules, task_recovery as recovery, chain_runs as chains
from backend import execution as ex, scans, servers
from backend.failure_rule_api import Preview


def plan(**kwargs):
    rule = dict(id='one',name='首级',cause='failed',patch='NELM = 123')
    rule.update(kwargs)
    return rules.Plan.model_validate(dict(id='plan',name='测试方案',rules=[rule]))


def save(p):
    return rules.save_library([p],rules.library()['revision'])['plans'][0]


class RuleTests(unittest.TestCase):
    setUp=fixture.TaskRecoveryTests.setUp
    tearDown=fixture.TaskRecoveryTests.tearDown
    batch=fixture.TaskRecoveryTests.batch
    record=fixture.TaskRecoveryTests.record
    mocks=fixture.TaskRecoveryTests.mocks

    def test_schema_freeze_and_stale_writes(self):
        for opt in [dict(action='auto'),dict(cause='keyword'),dict(patch='NELM=1\nNELM=2'),
                    dict(patch='ISTART=1'),dict(limit=0),dict(shell='foo')]:
            with self.assertRaises(ValueError):plan(**opt)
        p=save(plan())
        snapshot=rules.freeze(p)
        save(plan(name='更新'))
        self.assertEqual(snapshot['execution'],'review')
        self.assertIsNone(snapshot['auto_grant'])
        with self.assertRaises(ValueError):rules.freeze(p)
        with self.assertRaises(ValueError):rules.save_library([], 'old')
        with self.assertRaises(ValueError):Preview.model_validate(dict(project_id='p',kind='attempts',
            target_id='a',item_id='a',attempt_id='a',rule_id='one',selection=p,dispatch=True))

    def test_evidence(self):
        e=dict(vasp_timing=True,last_electronic_step=60,ediff_reached=False,ediff_source='OSZICAR_NUMERIC')
        r=dict(state='COMPLETED',evidence=e)
        def diagnosis():return rules.diagnose(r,'relax','NSW=3\nNELM=60','')
        self.assertEqual(diagnosis(),'nelm')
        e.update(numeric_error='nan')
        self.assertEqual(diagnosis(),'evidence')
        e.pop('numeric_error')
        e.update(last_ionic_step=3,ionic_converged=False,ediff_reached=True)
        self.assertEqual(diagnosis(),'nsw')
        e.update(ionic_converged=True)
        self.assertIsNone(diagnosis())
        e.update(ediff_source='OUTCAR_MARKER')
        self.assertEqual(diagnosis(),'evidence')
        for terminal,cause in [('TIMEOUT','timeout'),('NODE_FAIL','node'),('OUT_OF_MEMORY','memory'),('CANCELLED','cancelled')]:
            r.update(state='FAILED',evidence={'scheduler_state':terminal})
            self.assertEqual(diagnosis(),cause)
        r.update(state='FAILED',evidence={})
        self.assertEqual(rules.diagnose(r,'scf','','ZBRENT: fatal error'),'zbrent')

    def test_matching_scope_limits_and_history(self):
        b=self.batch('ACTIVE')
        r=self.record(b,0,'FAILED')
        r['note']='special Failure'
        p=plan(server='jutai-1',stage='scf',condition='ENCUT=400',keyword='failure',exhausted='next')
        p.rules.append(plan(id='second',name='第二级').rules[0])
        self.assertEqual(rules.evaluate(r,p.model_dump())['rule']['id'],'one')
        for attr in ('node_id','project_id','server','keyword','condition'):
            alt=copy.deepcopy(p)
            setattr(alt.rules[0],attr,'ENCUT=501' if attr=='condition' else 'missing')
            self.assertEqual(rules.evaluate(r,alt.model_dump())['rule']['id'],'second')
        r['rule_history']=[dict(rule_id='one',plan_id='plan')]
        self.assertEqual(rules.evaluate(r,p.model_dump())['rule']['id'],'second')
        r['rule_history']*=2
        self.assertEqual(rules.evaluate(r,p.model_dump())['decision'],'manual')
        self.assertEqual(rules.find_history(r['id'])['items'][0]['id'],r['id'])

    def test_no_matching_side_effects_and_unknown_cancellation(self):
        b=self.batch('ACTIVE')
        signatures=[self.record(b,i,state) for i,state in enumerate(('UNKNOWN','CANCELLED'))]
        p=save(plan(cause='keyword',keyword='error'))
        with patch.object(servers,'dispatch_probe',side_effect=AssertionError),patch.object(ex,'submit',side_effect=AssertionError):
            rows=rules.report('p','scans',b['id'],p)['rows']
            self.assertEqual([i['cause'] for i in rows],['unknown','cancelled'])
            for row,record in zip(rows,signatures):
                with self.assertRaises(ValueError):
                    rules.proposal('p','scans',b['id'],row['item_id'],record['id'],p,'one')
        self.assertFalse(list((ex.ROOT/'task-recovery').glob('*.json')))

    def test_review_preserves_failure_and_other_case(self):
        b=self.batch('ACTIVE')
        old=self.record(b,0,'FAILED')
        p=save(plan())
        args=('p','scans',b['id'],b['cases'][0]['id'],old['id'],p,'one')
        stack,prep,send=self.mocks()
        with stack:
            op=rules.proposal(*args)
            self.assertIn('NELM',op['items'][0]['input_diff'])
            self.assertEqual(prep.call_count,0)
            duplicate=rules.proposal(*args)
            result=recovery.confirm(op['id'],'p')
            recovery.confirm(op['id'],'p')
            with self.assertRaises(ValueError):recovery.confirm(duplicate['id'],'p')
            recovery.tick()
            self.assertEqual(send.call_count,1,result)
        later=scans.get(b['id'])['cases']
        self.assertIsNone(later[1]['attempt_id'])
        self.assertEqual(ex.get(old['id'])['state'],'FAILED')
        new=ex.get(later[0]['attempt_id'])
        self.assertEqual(new['rule_history'][0]['rule_id'],'one')
        new.update(state='COMPLETED',evidence=dict(vasp_timing=True,ediff_reached=True))
        ex.save(new)
        self.assertIn('NELM',rules.seed(old['id'])['patch'])

    def test_changed_evidence_and_pause_invalidate(self):
        b=self.batch('ACTIVE')
        old=self.record(b,0,'FAILED')
        p=save(plan())
        with self.mocks()[0]:
            op=rules.proposal('p','scans',b['id'],b['cases'][0]['id'],old['id'],p,'one')
            scans.pause(b['id'],'p')
            with self.assertRaises(ValueError):recovery.confirm(op['id'],'p')
            scans.resume(b['id'],'p')
            old['evidence']={'scheduler_state':'TIMEOUT'}
            ex.save(old)
            with self.assertRaises(ValueError):recovery.confirm(op['id'],'p')

    def test_derived_coordinate_and_frozen_plan(self):
        b=self.batch('ACTIVE')
        p=save(plan(patch='ENCUT=500'))
        b['failure_policy']=rules.freeze(p)
        old=self.record(b,0,'FAILED')
        save(plan(name='新版本'))
        self.assertEqual(rules.report('p','scans',b['id'])['rows'][0]['rule'],p['rules'][0])
        with self.mocks()[0]:
            op=rules.proposal('p','scans',b['id'],b['cases'][0]['id'],old['id'],p,'one')
            self.assertTrue(any('派生' in w for w in op['items'][0]['warnings']))
            recovery.confirm(op['id'],'p')
        cases=scans.get(b['id'])['cases']
        self.assertEqual(len(cases),3)
        self.assertEqual(cases[0]['attempt_id'],old['id'])
        self.assertEqual(cases[2]['derived_from_case_id'],cases[0]['id'])


class ChainRules(unittest.TestCase):
    setUp=chain_fixture.ChainRunTests.setUp
    tearDown=chain_fixture.ChainRunTests.tearDown
    frozen=chain_fixture.ChainRunTests.frozen
    mocks=fixture.TaskRecoveryTests.mocks

    def test_failure_is_reclassified_without_resubmitting(self):
        run,key=self.blocked_chain()
        p=save(plan(limit=2))
        def fail(k):
            return ex.save({**ex.get(k),'state':'FAILED'})
        stack,prep,send=self.mocks(submit=fail)
        with stack:
            op=rules.proposal('p','chains',run['id'],'r',key,p,'one')
            recovery.confirm(op['id'],'p')
            chains._advance(run['id'])
            self.assertEqual(chains.get(run['id'])['state'],'BLOCKED')
            row=rules.report('p','chains',run['id'],p)['rows'][0]
            self.assertEqual((row['decision'],row['used']),('review',1))
            send.assert_called_once()

    def blocked_chain(self):
        run=self.frozen()
        step=run['steps'][0]
        config={'alias':'jutai-1','scheduler':'pbs','vasp_executable':'/bin/vasp_std'}
        run.update(authorization={'config':config,'resources':{}},state='BLOCKED')
        key='a'*32
        r=dict(id=key,project_id='p',node_id='r',bundle_id=step['bundle_id'],state='FAILED',
               chain_run_id=run['id'],chain_step_id='r',chain_plan_hash=run['plan_hash'],
               node='node01',cores=48,config=config,created_at=ex.now())
        with ex.db() as db:db.execute('INSERT INTO attempts VALUES(?,?,?)',(key,'FAILED',json.dumps(r)))
        for s in run['steps']:
            s.update(state='BLOCKED',blocker='上游分支已停止')
        step.update(attempt_id=key,attempts=[key],blocker='failed')
        return chains.save(run),key

    def test_chain_returns_to_normal_gates(self):
        run,key=self.blocked_chain()
        p=save(plan())
        stack,prep,send=self.mocks()
        with stack:
            op=rules.proposal('p','chains',run['id'],'r',key,p,'one')
            outcome=recovery.confirm(op['id'],'p')
            self.assertEqual(send.call_count,1,outcome)
        run=chains.get(run['id'])
        self.assertEqual(run['state'],'ACTIVE')
        self.assertNotEqual(run['steps'][0]['attempt_id'],key)
        chains._advance(run['id'])
        self.assertIsNone(chains.get(run['id'])['steps'][1]['attempt_id'])
        new=ex.get(run['steps'][0]['attempt_id'])
        new.update(state='COMPLETED',evidence=dict(vasp_timing=True,ediff_reached=True,ionic_converged=True))
        ex.save(new)
        with patch.object(chains,'_quota_available',return_value=False):
            chains._advance(run['id'])
        run=chains.get(run['id'])
        self.assertEqual(run['steps'][0]['final_attempt_id'],new['id'])
        self.assertEqual(run['steps'][1]['state'],'PENDING')


class LargeBatch(unittest.TestCase):
    setUp=batch_fixture.StructureBatchTests.setUp
    tearDown=batch_fixture.StructureBatchTests.tearDown
    freeze=batch_fixture.StructureBatchTests.freeze
    payload=batch_fixture.StructureBatchTests.payload
    render=batch_fixture.StructureBatchTests.render
    prepare=batch_fixture.StructureBatchTests.prepare
    insert_attempt=batch_fixture.StructureBatchTests.insert_attempt
    submit=batch_fixture.StructureBatchTests.submit
    dispatch_mocks=batch_fixture.StructureBatchTests.dispatch_mocks

    def test_50_materials_three_stages_mixed_failures(self):
        nodes,edges,ids=[],[],[]
        for i in range(50):
            for node in self.project['nodes'][:4]:
                n=copy.deepcopy(node)
                n['id']+=str(i)
                n['data'].update(label=n['id'],batchMember=dict(member=str(i),batch='B',name='Si '+str(i)))
                nodes.append(n)
                if n['data']['kind']!='structure':ids.append(n['id'])
            for edge in self.project['edges'][:3]:
                edges.append({k:v+str(i) for k,v in edge.items()})
        self.project.update(nodes=nodes,edges=edges)
        run=self.freeze(ids,2)
        p=save(plan(cause='nsw',stage='relax',patch='NSW=4'))
        def finish(key):
            r=ex.get(key)
            name=r['chain_step_id']
            state={'r0':'FAILED','r1':'UNKNOWN','r3':'CANCELLED'}.get(name,'COMPLETED')
            e=dict(vasp_timing=True,ediff_reached=True,ionic_converged=name!='r2',last_ionic_step=3)
            return ex.save({**r,'state':state,'evidence':e,'job_id':'sim-'+name})
        stack,prepare,send=self.dispatch_mocks(submit=finish)
        with stack:
            chains.authorize_and_dispatch(run['id'],**self.payload(run),failure_plan=p)
            for _ in range(3):chains._advance(run['id'])
            run=chains.get(run['id'])
            self.assertEqual(len(run['steps']),150)
            self.assertEqual(sum(s['state']=='DONE' for s in run['steps']),138)
            self.assertEqual(send.call_count,142)
            result=rules.report('p','chains',run['id'])
            self.assertEqual(len(result['rows']),4)
            self.assertEqual([r['item_id'] for r in result['rows'] if r['decision']=='review'],['r2'])
            self.assertEqual(send.call_count,142)


class FailureEvidence(unittest.TestCase):
    def test_fixed_marker_is_collected_only_on_failure(self):
        import subprocess
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            for code in (0,1):
                (Path(tmp)/'OUTCAR').write_text('ZBRENT: fatal error in bracketing')
                (Path(tmp)/'.exit-status').write_text(str(code))
                output=subprocess.check_output(['sh','-c',ex.vasp_file_evidence_command()],cwd=tmp,text=True)
                self.assertEqual('FPILOT_FATAL=ZBRENT: fatal error' in output,bool(code))

    def test_only_attempt_bound_cached_logs(self):
        from pathlib import Path
        import tempfile
        from backend import artifacts
        with tempfile.TemporaryDirectory() as tmp,patch.object(artifacts,'ROOT',Path(tmp)):
            record={'id':'a'*32,'state':'FAILED'}
            listing={'refreshed_at':'one','observed_state':'FAILED'}
            with patch.object(artifacts,'observed_listing',return_value=listing),patch.object(ex,'ssh',side_effect=AssertionError):
                path=artifacts._preview_path(record['id'],'OUTCAR','tail',artifacts.MAX_PREVIEW_BYTES,listing)
                path.parent.mkdir(parents=True)
                for key in ('b'*32,record['id']):
                    path.write_text(json.dumps(dict(attempt_id=key,path='OUTCAR',text='ZBRENT: fatal error')))
                    self.assertEqual('ZBRENT' in rules.logs(record),key==record['id'])


class AuthorizationRules(unittest.TestCase):
    setUp=scan_fixture.InitialScanDispatchTests.setUp
    tearDown=scan_fixture.InitialScanDispatchTests.tearDown
    frozen=scan_fixture.InitialScanDispatchTests.frozen
    payload=scan_fixture.InitialScanDispatchTests.payload
    rendered=scan_fixture.InitialScanDispatchTests.rendered
    mocks=scan_fixture.InitialScanDispatchTests.mocks
    prepare=scan_fixture.InitialScanDispatchTests.prepare
    submit=scan_fixture.InitialScanDispatchTests.submit

    def test_scan_authorization_replay_and_rule_change(self):
        batch=self.frozen()
        p=save(plan())
        payload=dict(self.payload(batch),failure_plan=p)
        stack,prepare,submit=self.mocks()
        with stack:
            first=scans.authorize_and_dispatch(batch['id'],**payload)
            changed=save(plan(name='修改'))
            again=scans.authorize_and_dispatch(batch['id'],**payload)
            self.assertEqual(first['failure_policy'],again['failure_policy'])
            self.assertEqual(again['failure_policy']['plan'],p)
            with self.assertRaises(ValueError):
                scans.authorize_and_dispatch(batch['id'],**{**payload,'failure_plan':changed})
            prepare.assert_called_once()
            submit.assert_called_once()

    def test_legacy_dispatch_replay_without_rule_field(self):
        b=self.frozen()
        payload=self.payload(b)
        stack,prep,send=self.mocks()
        with stack:
            original=scans.authorize_and_dispatch(b['id'],**payload)
            retry=scans.authorize_and_dispatch(b['id'],failure_plan=None,**payload)
            self.assertEqual(original['initial_dispatch'],retry['initial_dispatch'])
            self.assertNotIn('failure_policy',retry)
            send.assert_called_once()

    def test_plain_attempt_confirmation_is_durable_and_single(self):
        b=self.frozen()
        key='c'*32
        r=dict(id=key,state='FAILED',bundle_id=b['cases'][0]['bundle_id'],project_id='p',
               config={'alias':'jutai-1','scheduler':'pbs'},node='node01',cores=48,created_at=ex.now())
        with ex.db() as db:db.execute('INSERT INTO attempts VALUES(?,?,?)',(key,'FAILED',json.dumps(r)))
        p=save(plan())
        with patch.object(ex,'submit',side_effect=AssertionError):
            self.assertEqual(rules.report('p','attempts',key,p)['rows'][0]['decision'],'review')
        stack,prep,send=fixture.TaskRecoveryTests.mocks(self)
        with stack:
            op=rules.proposal('p','attempts',key,key,key,p,'one')
            duplicate=rules.proposal('p','attempts',key,key,key,p,'one')
            recovery.confirm(op['id'],'p',dispatch=False)
            self.assertEqual(send.call_count,0)
            recovery.tick()
            recovery.tick()
            with self.assertRaises(ValueError):recovery.confirm(duplicate['id'],'p')
            self.assertEqual(send.call_count,1)
            self.assertEqual(ex.get(key)['state'],'FAILED')
