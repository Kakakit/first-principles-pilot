from contextlib import closing
import unittest
from unittest.mock import patch
from backend import structure_batch_results as table, result_overview, execution as ex
import test_structure_batch_runs as fixtures


class BatchResultsTests(unittest.TestCase):
    setUp=fixtures.StructureBatchTests.setUp
    tearDown=fixtures.StructureBatchTests.tearDown
    members=fixtures.StructureBatchTests.members
    freeze=fixtures.StructureBatchTests.freeze

    def test_exact_plan_evidence_and_cached_scalar(self):
        ids=self.members(2)
        run=self.freeze(ids,1)
        step=run['steps'][0]
        record=dict(id='1'*32,project_id='p',node_id=step['node_id'],chain_run_id=run['id'],
                    chain_step_id=step['node_id'],chain_plan_hash=run['plan_hash'],state='COMPLETED',
                    evidence=dict(vasp_timing=True,ediff_reached=True,ediff_source='OUTCAR_MARKER',ionic_accuracy=False))
        with closing(ex.db()) as db, db:
            import json
            db.execute('INSERT INTO attempts VALUES(?,?,?)',(record['id'],record['state'],json.dumps(record)))
        step.update(attempt_id=record['id'],state='BLOCKED')
        table.chain_runs.save(run)
        result_overview.cache(record,{'metrics':{'energy':{'value':0,'unit':'eV/cell','source':{'file':'OUTCAR'}},
                                                 'energy_per_atom':{'value':12,'unit':'eV/cell'}}})
        self.assertEqual(table.plans('p','B')[0]['id'],run['id'])
        with patch.object(ex,'ssh',side_effect=AssertionError):
            members=table.read('p','B',run['id'])['members']
        cell=next(m for m in members if m['member_id']==step['member_id'])['steps'][0]
        self.assertTrue(cell['program_done'])
        self.assertIsNone(cell['electronic'])
        self.assertFalse(cell['ionic'])
        self.assertEqual(cell['energy']['value'],0)
        self.assertIsNone(cell['energy_per_atom'])
        with closing(ex.db()) as db, db:
            db.execute('UPDATE attempts SET body=? WHERE id=?',(json.dumps({**record,'chain_plan_hash':'wrong'}),record['id']))
        invalid=table.read('p','B',run['id'])['members'][0]['steps'][0]
        self.assertIsNone(invalid['attempt_id'])
        self.assertIsNone(invalid['energy'])
        with self.assertRaises(ValueError):
            table.read('p','other',run['id'])
