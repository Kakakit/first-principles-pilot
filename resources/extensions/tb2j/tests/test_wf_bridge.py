import json,sys,tempfile,unittest
from pathlib import Path
import test_v2
from test_v2 import request,BASE
sys.path.insert(0,str(BASE/'scripts'))
from orbital_labels import assigned_indices

class WFBridgeTests(unittest.TestCase):
 cli=test_v2.TB2JV2Tests.cli
 def setUp(self):self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
 def test_native_orbitals_without_identity_report(self):
  req=request(self.root,'collinear')
  self.cli('run',req,{'TB2J_TEST_BASIS':'Fe1|orb_1 2\nFe1|orb_2 1\nFe2|orb_1 4\nFe2|orb_2 3\n'})
  out=Path(req['output_dir'])
  data=json.loads((out/'exchange.json').read_text())
  row=data['orbital'][0]
  self.assertEqual((row['wf_i'],row['wf_j'],row['J_meV']),(2,4,.5))
  self.assertEqual(data['exchange'][0]['J_meV'],1.2345678901234567)
  self.assertNotIn('ui:projectArtifact',json.loads((BASE/'extension.manifest.json').read_text())['ui_schema'])
  import presentation
  view=self.root/'view';presentation.render(out,view)
  self.assertEqual(json.loads((view/'index.json').read_text())['basis_rows'][0]['wannier_index'],2)
 def test_preview_requires_pair_and_matches_executed_arguments(self):
  from preflight import preview
  import shlex
  req=request(self.root,'collinear')
  summaries=[s['input_summary'] for s in reversed(req['sources'])]
  with self.assertRaisesRegex(ValueError,'上自旋'):
   preview(dict(options=req['options'],source_count=1,input_summaries=summaries[:1]))
  cmd=preview(dict(options=req['options'],source_count=2,input_summaries=summaries,python=sys.executable))
  self.cli('run',req)
  args=json.loads((Path(req['output_dir'])/'command.json').read_text())['argv']
  self.assertEqual(shlex.split(cmd),[v.replace(str(Path(req['output_dir']).resolve()),'.') for v in args])
 def test_native_basis_does_not_need_initial_projection_names(self):
  root=self.root;(root/'model').mkdir();(root/'TB2J_results').mkdir();(root/'model/up.win').write_text('num_wann=4\nbegin atoms_cart\nFe 0 0 0\nO 1 1 1\nFe 2 2 2\nend atoms_cart\n');(root/'TB2J_results/assigned_basis.txt').write_text('Fe1|orb_1 1\nFe1|orb_2 2\nFe2|orb_1 3\nFe2|orb_2 4\n')
  rows=assigned_indices(root,{'mode':'collinear','exchange':[dict(atom_i=1,atom_j=3,symbol_i='Fe',symbol_j='Fe')]},{1:2,3:2});self.assertEqual(rows[-1]['atom_index'],3)
if __name__=='__main__':unittest.main()
