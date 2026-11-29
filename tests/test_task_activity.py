import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend import execution, task_activity as activity, chain_runs


class TaskActivityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = patch.object(execution, 'ROOT', Path(temp.name))
        root.start()
        self.addCleanup(root.stop)

    @patch.dict("os.environ", {"FPILOT_NOTIFICATIONS": "1"})
    def test_refresh_and_reconnect_commit_one_event_and_two_workers_deliver_once(self):
        record = dict(id='attempt', project_id='project', node_id='node', state='RUNNING', config={})
        with closing(execution.db()) as db:
            db.execute('INSERT INTO attempts VALUES(?,?,?)', ('attempt','RUNNING',json.dumps(record)))
            db.commit()
        completed = {**record,'state':'COMPLETED','evidence':{'ediff_reached':True}}
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(execution.save,[completed,completed]))
        events=activity.recent()
        self.assertEqual(len(events),1)
        self.assertIn('电子收敛',events[0]['detail'])
        with patch.object(activity.sys,'platform','darwin'),patch.object(activity.subprocess,'run') as send:
            send.return_value.returncode=0
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda _:activity.deliver(),range(2)))
            send.assert_called_once()

    def test_chain_intermediate_silent_and_final_results_grouped(self):
        run=dict(id='chain',project_id='p',revision=0,state='ACTIVE',steps=[
            dict(node_id='s',label='SCF',state='DONE',final_attempt_id='a'),
            dict(node_id='d',label='DOS',state='RUNNING',parent_id='s',attempt_id='b')])
        run=chain_runs.save(run)
        self.assertEqual(activity.recent(),[])
        run['steps'][1]['state']='DONE'
        run['state']='COMPLETE'
        chain_runs.save(chain_runs.save(run))
        events=activity.recent()
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['results'],[dict(node='d',attempt='b',label='DOS')])

    def test_unknown_chain_receipt_opens_original_without_dispatch(self):
        run=dict(id='chain',project_id='p',revision=0,state='ACTIVE',steps=[
            dict(node_id='s',label='SCF',state='BLOCKED',blocker_kind='SUBMISSION_UNKNOWN',attempt_id='a'),
            dict(node_id='d',label='DOS',state='BLOCKED',parent_id='s')])
        saved=chain_runs.save(run)
        chain_runs.save({**saved,'state':'BLOCKED'})
        event,=activity.recent()
        self.assertEqual((event['action'],event['attempt_id']),('核查原任务','a'))
