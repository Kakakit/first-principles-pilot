"""Remote PyW90 advice stays in an isolated scratch directory."""
import unittest
import json
from unittest.mock import patch

from backend import pyw90_remote


class Pyw90RemoteTest(unittest.TestCase):
    def test_source_list_skips_completed_records_without_a_vasp_bundle(self):
        project={'id':'p','nodes':[{'id':'w','data':{'kind':'vasp-wannier'}}],
                 'edges':[{'source':'scf','target':'w'}]}
        rows=[{'id':'other','state':'COMPLETED','bundle_id':None},
              {'id':'s','state':'COMPLETED','node_id':'scf','bundle_id':'input','config':{'alias':'host'}}]
        with patch('backend.storage.validate_workspace'), patch('backend.execution.history',return_value=rows), \
             patch('backend.execution.bundle',return_value=({'stage':'scf'},{'INCAR':b'ISPIN = 2'})) as bundle, \
             patch.object(pyw90_remote,'available',return_value=True), patch('backend.execution.ssh') as ssh:
            sources=pyw90_remote.pre_dos_sources(project,'w')
        self.assertEqual([(r['id'],r['analysis_channels']) for r in sources],[('s',['up','down'])])
        self.assertTrue(all(call.args[0]=='input' for call in bundle.call_args_list))
        ssh.assert_not_called()

    def test_projection_only_links_xml_and_never_requests_eigenvalues(self):
        out='FPILOT_DOS_REPORT='+json.dumps({'dos_selection':{'channel':'charge','spinors':True},'projections':['Fe:d']})
        with patch.object(pyw90_remote,'_run',return_value={'stdout':out}) as run:
            result, _, args, _ = pyw90_remote._dos_projection('jutai-1','/actual/source',-2,3,'charge')
        self.assertEqual(run.call_args.args[3],('vasprun.xml',))
        self.assertNotIn('--extra',args)
        self.assertEqual(result['projections'],['Fe:d'])

    def test_projection_route_uses_actual_reference_and_checks_only_dos_inputs(self):
        from contextlib import ExitStack
        source={'id':'s','scf_attempt_id':'s','config':{'alias':'jutai-1'},'analysis_channels':['charge'],'pyw90_available':True}
        hashes={'OUTCAR':'out','vasprun.xml':'xml'}
        with ExitStack() as stack:
            stack.enter_context(patch.object(pyw90_remote,'pre_dos_sources',return_value=[source]))
            stack.enter_context(patch('backend.remote_energy.reference',return_value={'fermi_eV':5.5,'outcar_sha256':'out'}))
            stack.enter_context(patch.object(pyw90_remote.execution,'attempt_path',return_value={'shell':'/source'}))
            verify=stack.enter_context(patch.object(pyw90_remote,'_file_hashes',return_value=hashes))
            analyze=stack.enter_context(patch.object(pyw90_remote,'_dos_projection',return_value=({'dos_selection':{'channel':'charge','spinors':True}}, {'stdout':'receipt'}, [], None)))
            result=pyw90_remote.pre_dos({'id':'p'},'interface','s',emin=-4,emax=4)
            self.assertEqual(analyze.call_args.args[2:5],(1.5,9.5,'charge'))
            self.assertEqual(verify.call_args_list[0].args[2],('OUTCAR','vasprun.xml'))
            self.assertEqual(result['source_hashes'],hashes)
            with self.assertRaisesRegex(ValueError,'SOC'):
                pyw90_remote.pre_dos({'id':'p'},'interface','s',channel='down')

    def test_projection_error_reports_the_cause_without_the_remote_stack(self):
        receipt={'exit_code':1,'stdout':'','stderr':'Traceback (most recent call last):\nValueError: 所选通道没有可用的轨道投影。\n'}
        with patch.object(pyw90_remote,'runtime',return_value={'python':'/configured/python'}), patch.object(pyw90_remote.execution,'ssh',return_value=receipt):
            with self.assertRaisesRegex(ValueError,'^所选通道没有可用的轨道投影。$'):
                pyw90_remote._dos_projection('jutai-1','/example',-9,5,'charge','gauss300')

    def test_analysis_uses_temporary_directory_and_only_links_selected_inputs(self):
        receipt = {'exit_code': 0, 'stdout': 'analysis complete', 'stderr': ''}
        with patch.object(pyw90_remote,'runtime',return_value={'python':'/configured/python','package':'/configured/pyw90'}),patch.object(pyw90_remote.execution, 'ssh', return_value=receipt) as ssh:
            self.assertEqual(pyw90_remote._run(
                'jutai-1', '$HOME/230269265lht/example',
                ['pre', 'dos', '--path', '.'], ('vasprun.xml', 'EIGENVAL')),
                {'arguments':['pre', 'dos', '--path', '.'], 'stdout':'analysis complete','stderr':'','exit_code':0})
        command = ssh.call_args.args[1]
        self.assertIn('scratch=$(mktemp -d', command)
        self.assertIn('trap \'rm -rf -- "$scratch"\' EXIT', command)
        self.assertIn('ln -s "$source_dir"/vasprun.xml "$scratch"/vasprun.xml', command)
        self.assertIn('ln -s "$source_dir"/EIGENVAL "$scratch"/EIGENVAL', command)
        self.assertLess(command.index('cd "$scratch"'), command.index('MPLBACKEND=Agg timeout'))
        self.assertNotIn('PROCAR', command)

class PreAdviceContractTest(unittest.TestCase):
    def recommend(self, changed=False, insufficient=False):
        from contextlib import ExitStack
        parent = {'id': 'parent'}
        hashes = {'vasprun.xml': 'xml', 'EIGENVAL': 'eig'}
        report={'dos_selection':{'suggested_num_wann':3},'eigenval':{'channel':'down','nkpts':2,'nbands':3},
                'frozen':[{'dis_froz_min':1.0,'dis_froz_max':2.0,'N':2,'pdos':1.5,'tdos':3.0,'percent':.5}],
                'outer':[],'projection_basis':{'status':'READY','lines':['Fe:d']}}
        if not insufficient:report['minimum_outer_max']=4.0
        with ExitStack() as stack:
            stack.enter_context(patch.object(pyw90_remote.wannier_execution, '_parent', return_value=(parent, {})))
            stack.enter_context(patch.object(pyw90_remote.execution, 'attempt_path', return_value={'shell': '/parent'}))
            stack.enter_context(patch.object(pyw90_remote, '_remote_num_wann', return_value=('wannier90.win', 2)))
            stack.enter_context(patch.object(pyw90_remote, '_file_hashes', side_effect=[
                {'OUTCAR': 'outcar'}, hashes, {**hashes, 'EIGENVAL': 'changed'} if changed else hashes, {'OUTCAR':'outcar'}]))
            stack.enter_context(patch.object(pyw90_remote, '_interface_check', return_value={
                'basis':{'num_wann':2,'spinors':False}, 'candidates':{'outer':[],'frozen':[{'valid':True}]}}))
            run = stack.enter_context(patch.object(pyw90_remote, '_run', return_value={
                'stdout':'FPILOT_DOS_REPORT='+json.dumps(report),'stderr':'warning'}))
            result = pyw90_remote.recommend({'id': 'p'}, 'w', 'parent', 'jutai-1', 'wannier90.2',
                                            'pre', -2, 3, {'fermi_eV': 2.5, 'outcar_sha256': 'outcar'},projection_lines=['Fe:d'])
            self.assertEqual(run.call_count,1)
            args=run.call_args.args[2];self.assertEqual(args[0],'dos-report')
            request=json.loads(args[1]);self.assertEqual(request['absolute_range'],[.5,5.5])
            self.assertEqual(request['channel'],'down');self.assertEqual(request['num_wann'],2)
            self.assertEqual(request['projection_lines'],['Fe:d'])
            return result

    def test_pre_uses_parent_absolute_reference_and_keeps_channel_receipt(self):
        result = self.recommend()
        self.assertEqual(result['advice']['frozen'][0]['dis_froz_min'], -1.5)
        self.assertEqual(result['advice']['eigenval']['channel'], 'down')
        self.assertEqual(result['advice']['frozen'][0]['N'], 2)
        self.assertEqual(result['advice']['frozen'][0]['pdos'], 1.5)
        self.assertEqual(result['runs'][0]['stderr'], 'warning')
        self.assertEqual(result['interface_source_hashes'], {'OUTCAR':'outcar'})

    def test_changed_analysis_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '输入发生变化'):
            self.recommend(changed=True)

    def test_insufficient_states_do_not_expose_placeholder_outer_limit(self):
        result = self.recommend(insufficient=True)
        self.assertNotIn('minimum_outer_max', result['advice'])

    def test_full_table_is_not_silently_cut_at_fifty(self):
        output='N pdos\n'+'\n'.join(f'{i} {i} {i/2}' for i in range(75))
        self.assertEqual(len(pyw90_remote._table(output,('N','pdos'))),75)

    def test_eig_absolute_cli_bounds_and_count_columns_survive_conversion(self):
        parent={'id':'parent'}
        hashes={'OUTCAR':'outcar','wannier90.win':'win','wannier90.eig':'eig'}
        output='dis_win_min dis_win_max i+1_min i_max Nleast Nmost\n0 1 8 2 0 1 2\ndis_froz_min dis_froz_max N\n0 2 4 2\n'
        with patch.object(pyw90_remote,'_source',return_value=(parent,'/parent','wannier90.win',3,5.5,hashes)), \
             patch.object(pyw90_remote,'_run',return_value={'stdout':output,'stderr':'warning'}) as run, \
             patch.object(pyw90_remote,'_interface_check',return_value={'basis':{'num_wann':3},'candidates':{'outer':[{}],'frozen':[{}]}}), \
             patch.object(pyw90_remote,'_file_hashes',return_value=hashes):
            result=pyw90_remote.recommend({'id':'p'},'w','parent','jutai-1','wannier90','eig',-2,3,{'fermi_eV':5.5},relative_windows={'dis_win_min':-80,'dis_win_max':90,'dis_froz_min':-60,'dis_froz_max':70})
        args=run.call_args.args[2]
        self.assertNotIn('--rm-fermi',args)
        self.assertEqual(args[args.index('-e')+1:args.index('-e')+3],['3.5','8.5'])
        row=result['advice']['outer'][0]
        self.assertEqual(row['Nmost'],2)
        self.assertEqual(row['i_max'],-5.5)
        self.assertEqual(result['advice']['frozen'][0]['N'],2)

    def test_preview_rejects_changed_source_instead_of_adopting_old_candidate(self):
        with patch.object(pyw90_remote,'_source',return_value=({},'/parent','wannier90.win',2,5,{'OUTCAR':'new'})), \
             patch.object(pyw90_remote,'_interface_check') as run:
            with self.assertRaisesRegex(ValueError,'来源已变化'):
                pyw90_remote.check({},'w','p','jutai-1','wannier90',-2,3,{},expected_source_hashes={'OUTCAR':'old'})
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
