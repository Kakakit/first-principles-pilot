import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from cli import check
from runtime_v1 import InputNotApplicable


class SourceRoles(unittest.TestCase):
    def test_optional_file_cannot_overwrite_or_disappear(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'input'
            path.write_text('test')
            a,b=[{'source_id':key,'path':str(path)} for key in ('a','b')]
            request={'sources':[{'id':'a'},{'id':'b'}],'inputs':{'outcar':[b,a],'incar':[b]}}
            check(request)
            for invalid in [[b,b],[dict(a,source_id='other')]]:
                request['inputs']['incar']=invalid
                with self.assertRaisesRegex(InputNotApplicable,'incar'):
                    check(request)
