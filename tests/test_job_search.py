import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend import execution, task_summary


class JobSearchTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root=patch.object(execution,'ROOT',Path(folder.name))
        root.start()
        self.addCleanup(root.stop)
        rows=[('old','25301.pbs','first'),('exact','253','second'),('repeat','25301.pbs','second'),
              ('middle','125301','first'),('removed','25302','second'),('nojob',None,'second')]
        rows.extend(('other'+str(i),str(90000+i),'second') for i in range(75))
        with closing(execution.db()) as db:
            for key,job,project in rows:
                body=dict(id=key,job_id=job,project_id=project,node_id='node-'+key,state='COMPLETED',
                          config={'alias':'cluster-'+project},reason='253',evidence={'ediff_value':float('nan')})
                db.execute('INSERT INTO attempts VALUES (?,?,?)',(key,body['state'],json.dumps(body)))
            db.commit()
        inactive=patch('backend.recycle.inactive',side_effect=lambda kind,key,row:key=='removed')
        inactive.start()
        self.addCleanup(inactive.stop)

    def test_global_search_before_pagination_and_against_job_field_only(self):
        with patch.object(task_summary,'frozen_note',return_value='note') as notes:
            first=task_summary.jobs('253',limit=2)
            self.assertEqual(notes.call_count,2)
            self.assertEqual(first['total'],4)
            self.assertEqual([r['id'] for r in first['items']],['exact','repeat'])
            second=task_summary.jobs('253',limit=2,cursor=first['next_cursor'])
            self.assertEqual([r['id'] for r in second['items']],['old','middle'])
            self.assertEqual(second['items'][0]['project_id'],'first')
            self.assertEqual(second['items'][0]['node_id'],'node-old')
            self.assertIsNone(second['next_cursor'])

    def test_mask_prefix_and_server_suffix_keep_duplicate_job_numbers(self):
        for query in ('253xx','#253XX','25301','25301.PBS'):
            self.assertEqual([r['id'] for r in task_summary.jobs(query)['items'][:2]],['repeat','old'])
        self.assertEqual(task_summary.jobs('253xx')['total'],2)
        self.assertEqual(task_summary.jobs('253*')['total'],3)
        self.assertEqual(task_summary.jobs('123456')['total'],0)
        for bad in ('','xx','*','x253','2%'):
            with self.assertRaises(ValueError):task_summary.jobs(bad)
