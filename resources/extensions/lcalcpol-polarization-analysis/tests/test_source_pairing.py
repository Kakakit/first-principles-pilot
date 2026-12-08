import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from cli import paired_inputs
from runtime_v1 import InputNotApplicable


class SourcePairing(unittest.TestCase):
    def test_endpoint_order_and_ambiguous_pairs(self):
        a,b={'source_id':'a','name':'A'},{'source_id':'b','name':'B'}
        request={'sources':[{'id':'a'},{'id':'b'}],'inputs':{'outcar':[b,a],'structure':[a,b]}}
        self.assertEqual(paired_inputs(request)['outcar'],[a,b])
        for invalid in [[a,a],[a,{}],[a]]:
            request['inputs']['outcar']=invalid
            with self.assertRaisesRegex(InputNotApplicable,'outcar'):
                paired_inputs(request)
