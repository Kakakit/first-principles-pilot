from contextlib import closing
import copy
import unittest
from unittest.mock import patch
from backend import chain_runs as chains, execution as ex
import test_chain_initial_dispatch as dispatch


class StructureBatchTests(unittest.TestCase):
    setUp = dispatch.InitialDispatchTests.setUp
    tearDown = dispatch.InitialDispatchTests.tearDown
    payload = dispatch.InitialDispatchTests.payload
    render = dispatch.InitialDispatchTests.render
    prepare = dispatch.InitialDispatchTests.prepare
    insert_attempt = dispatch.InitialDispatchTests.insert_attempt
    submit = dispatch.InitialDispatchTests.submit
    dispatch_mocks = dispatch.InitialDispatchTests.dispatch_mocks

    def members(self, count):
        nodes, edges = [], []
        for i in range(count):
            for node in self.project['nodes'][:3]:
                n = copy.deepcopy(node)
                n['id'] += str(i)
                n['data']['batchMember'] = dict(member=str(i),batch='B',name='Si '+str(i))
                nodes.append(n)
            for edge in self.project['edges'][:2]:
                edges.append({k:v+str(i) for k,v in edge.items()})
        self.project.update(nodes=nodes,edges=edges)
        return [n['id'] for n in nodes if n['data']['kind']!='structure']

    def freeze(self, ids, limit):
        report=chains.preview(self.project,ids,batch_id='B',max_parallel=limit)
        self.assertTrue(report['ready'],report['steps'])
        return chains.freeze(self.project,ids,'trial',report['definition_hash'],batch_id='B',max_parallel=limit)

    def test_large_review_and_scope_integrity(self):
        ids=self.members(50)
        report=chains.preview(self.project,ids,batch_id='B',max_parallel=2)
        self.assertTrue(report['ready'])
        self.assertEqual(report['max_jobs'],100)
        self.assertEqual(len(report['structure_batch']['members']),50)
        with self.assertRaisesRegex(ValueError,'变化'):
            chains.freeze(self.project,ids,'trial',report['definition_hash'],batch_id='B',max_parallel=3)
        with self.assertRaisesRegex(ValueError,'上游步骤'):
            chains.preview(self.project,['c0'],batch_id='B',max_parallel=1)
        self.project['edges'][0]['source']='s1'
        with self.assertRaisesRegex(ValueError,'跨越'):
            chains.preview(self.project,ids,batch_id='B',max_parallel=1)

    def test_two_windows_pause_restart_and_inflight_limit(self):
        ids=self.members(3)[::2]
        run=self.freeze(ids,1)
        duplicate=self.freeze(ids,1)
        payload=self.payload(run)
        stack,prepare,submit=self.dispatch_mocks()
        with stack, patch.object(chains,'convergence',return_value={'status':'CONVERGED'}):
            first=chains.authorize_and_dispatch(run['id'],**payload)
            self.assertEqual(first['steps'][1]['waiting_kind'],'QUOTA')
            chains.authorize_and_dispatch(run['id'],**payload)
            with self.assertRaisesRegex(ValueError,'活动授权'):
                chains.authorize_and_dispatch(duplicate['id'],**self.payload(duplicate))
            original=first['steps'][0]['attempt_id']
            chains.pause(run['id'],'p')
            ex.save({**ex.get(original),'state':'COMPLETED'})
            chains.tick()
            self.assertEqual(submit.call_count,1)
            chains.resume(run['id'],'p')
            chains.tick()
            self.assertEqual(submit.call_count,2)
            self.assertEqual(ex.get(original)['state'],'COMPLETED')
            self.assertIsNone(chains.get(run['id'])['steps'][2]['attempt_id'])

    def test_mixed_failure_and_unknown_keep_other_member_live(self):
        ids=self.members(3)
        run=self.freeze(ids,2)
        def send(key):
            record=ex.get(key)
            if record['chain_step_id']=='r0':return ex.save({**record,'state':'UNKNOWN'})
            if record['chain_step_id']=='r1':return ex.save({**record,'state':'FAILED'})
            return self.submit(key)
        stack,prepare,submit=self.dispatch_mocks(submit=send)
        with stack, patch.object(chains,'convergence',return_value={'status':'CONVERGED'}):
            first=chains.authorize_and_dispatch(run['id'],**self.payload(run))
            steps={s['node_id']:s for s in first['steps']}
            key=steps['r0']['attempt_id']
            for node in ('r2','c2'):
                current=next(s for s in chains.get(run['id'])['steps'] if s['node_id']==node)
                ex.save({**ex.get(current['attempt_id']),'state':'COMPLETED'})
                chains.tick()
            self.assertEqual(chains.get(run['id'])['state'],'BLOCKED')
            self.assertEqual(submit.call_count,4)
            ex.save({**ex.get(key),'state':'COMPLETED','job_id':'original'})
            chains.tick()
            self.assertEqual(submit.call_count,5)
            self.assertEqual(prepare.call_args.kwargs['chain_source_id'],key)
            self.assertEqual(next(s for s in chains.get(run['id'])['steps'] if s['node_id']=='r0')['attempts'],[key])

    def test_transactional_submission_check_counts_unknown_and_honors_pause(self):
        from backend.structure_batch_runs import check_dispatch
        run=self.freeze(self.members(2)[::2],1)
        stack,_,_=self.dispatch_mocks()
        with stack:
            first=chains.authorize_and_dispatch(run['id'],**self.payload(run))
        original=ex.get(first['steps'][0]['attempt_id'])
        ex.save({**original,'state':'UNKNOWN'})
        with closing(ex.db()) as db, db, self.assertRaisesRegex(ValueError,'在途任务数'):
            check_dispatch(db,original,chains.control.ACTIVE)
        chains.pause(run['id'],'p')
        with closing(ex.db()) as db, db, self.assertRaisesRegex(ValueError,'暂停'):
            check_dispatch(db,original,chains.control.ACTIVE)
