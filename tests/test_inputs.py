"""Synthetic POTCAR headers test contracts only, not VASP executability."""
import base64
import copy
import io
import json
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path
from isolated_settings import isolate_settings
from backend import inputs, execution


class InputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = inputs.ROOT
        inputs.ROOT = Path(self.temp.name)
        self.machine_settings = isolate_settings(self, inputs.ROOT)
        structure = json.loads((Path(__file__).parent / 'fixtures/Si.structure.json').read_text())
        self.potcar = b'TITEL = PAW_PBE Si 05Jan2001\nLEXCH = PE\nENMAX = 245.0;\nEnd of Dataset\n'
        key = inputs.upload_potcar(base64.b64encode(self.potcar).decode())['id']
        self.project = {'id': 'p', 'name': 'test', 'remoteSlug': 'test', 'nodes': [
            {'id': 's', 'data': {'kind': 'structure', 'structure': structure}},
            {'id': 'c', 'data': {'kind': 'scf', 'parameters': {'preset': 'basic', 'values': {}},
                                'inputDraft': {'grid': '4 4 4', 'center': 'Gamma', 'potcar_id': key}}}],
            'edges': [{'source': 's', 'target': 'c'}],
            'parameters': {'shared': {'values': {'XC_FUNCTIONAL': 'PBE', 'ENCUT': '400', 'EDIFF': '1e-6',
                'ISPIN': '1', 'ISMEAR': '0', 'SIGMA': '0.05', 'LDAU': 'false'}}}}
        for sequence, node in enumerate(self.project['nodes'], 1):
            node['data'].update(executionMode='vasp', stageSequence=sequence, stageSlug=node['data']['kind'])

    def test_stage_defaults_enter_chain_and_frozen_files_without_overriding_manual_values(self):
        from backend import chain_runs
        layer = self.project['nodes'][1]['data']['parameters']
        layer['stageDefaults'] = {'ENCUT':'500', 'NELM':'95', 'LWAVE':'false', 'LASPH':'true'}
        layer['values']['LASPH'] = None
        workflow, changes = chain_runs._workflow_project(self.project, ['c'])
        preview = inputs.generate(workflow, 'c')
        self.assertNotIn('LWAVE', changes['c'])
        self.assertIn('LWAVE = .FALSE.', preview['files']['INCAR'])
        self.assertEqual(preview['parameters']['NELM']['source'], '阶段默认值')
        frozen = inputs.freeze(self.project, 'c', '默认值')
        layer['stageDefaults']['NELM'] = '120'
        text = inputs.frozen_preview(frozen['id'], 'p', 'c')['files']['INCAR']
        self.assertIn('NELM = 95', text)
        self.assertIn('ENCUT = 400', text)
        self.assertNotIn('LASPH', text)
        layer.update(incarMode='complete',completeIncarText='ENCUT = 777\n')
        self.assertEqual(inputs.generate(self.project, 'c', live=True)['files']['INCAR'], 'ENCUT = 777\n')

    def test_preview_reads_saved_text_even_after_draft_and_library_change(self):
        result = inputs.freeze(self.project, 'c', '原始设置')
        self.project['parameters']['shared']['values']['ENCUT'] = '525'
        draft = self.project['nodes'][1]['data']['inputDraft']
        (inputs.ROOT / 'potcars' / draft['potcar_id']).unlink()
        saved = inputs.frozen_preview(result['id'], 'p', 'c')
        self.assertEqual(set(saved['files']), {'INCAR', 'POSCAR', 'KPOINTS', 'POTCAR'})
        self.assertIn('ENCUT = 400', saved['files']['INCAR'])
        self.assertEqual(saved['files']['POTCAR'], self.potcar.decode())
        self.assertEqual(saved['reason'], '原始设置')
        self.assertEqual(inputs.history('p','another'), [])
        with self.assertRaises(ValueError):
            inputs.frozen_preview(result['id'], 'another', 'c')
        with self.assertRaises(ValueError):
            inputs.frozen_preview(result['id'], 'p', 'another')
        archive = inputs.ROOT / 'inputs' / (result['id'] + '.zip')
        archive.write_bytes(archive.read_bytes() + b'changed')
        with self.assertRaisesRegex(ValueError, '校验失败'):
            inputs.frozen_preview(result['id'], 'p', 'c')

    def test_node_constraints_and_shift_survive_freeze_without_editing_source(self):
        before = copy.deepcopy(self.project['nodes'][0]['data']['structure'])
        count = len(before['atoms'])
        draft = self.project['nodes'][1]['data']['inputDraft']
        base = inputs.generate(self.project, 'c')['reference_geometry_sha256']
        draft.update(selective_base=base, selective_flags='FFT'+'TTT'*(count-1), mesh_shift='0.5 0 0')
        report = inputs.generate(self.project, 'c')
        self.assertEqual(report['errors'], [])
        self.assertIn('F F T', report['files']['POSCAR'])
        self.assertTrue(report['files']['KPOINTS'].endswith('0.5 0 0\n'))
        frozen = inputs.freeze(self.project, 'c', 'local constraints')
        with zipfile.ZipFile(inputs.ROOT/'inputs'/(frozen['id']+'.zip')) as archive:
            self.assertEqual(archive.read('POSCAR').decode(), report['files']['POSCAR'])
        self.assertEqual(self.project['nodes'][0]['data']['structure'], before)
        draft['selective_base'] = 'stale'
        self.assertTrue(any('结构已变化' in err for err in inputs.generate(self.project,'c')['errors']))
        draft['kpoints_edit'] = ''
        self.assertTrue(any('尚未应用' in err for err in inputs.generate(self.project,'c')['errors']))

    def tearDown(self):
        self.machine_settings.close()
        inputs.ROOT = self.old
        self.temp.cleanup()

    def test_shared_impact_compares_actual_incar_and_keeps_invalid_nodes_visible(self):
        previous = copy.deepcopy(self.project['parameters']['shared'])
        self.project['parameters']['shared']['values']['ENCUT'] = '520'
        for key in ('override','incomplete'):
            node = copy.deepcopy(self.project['nodes'][1])
            node['id'] = key
            node['data']['stageSequence'] = len(self.project['nodes'])+1
            node['data']['parameters']['values'] = {'ENCUT':'400'}
            self.project['nodes'].append(node)
            if key == 'override':
                self.project['edges'].append({'source':'s','target':key})
        rows = {r['node_id']:r for r in inputs.shared_parameter_impact(self.project, previous)['nodes']}
        self.assertEqual(rows['c']['tags'], ['ENCUT'])
        self.assertTrue(rows['c']['changed'])
        self.assertFalse(rows['override']['changed'])
        self.assertTrue(rows['incomplete']['issues'])
        self.assertEqual(previous['values']['ENCUT'], '400')

    def test_known_static_and_regenerated_geometry(self):
        self.project['nodes'][0]['data']['structure']['poscar'] = 'not a POSCAR'
        result = inputs.generate(self.project, 'c')
        self.assertEqual(result['errors'], [])
        self.assertTrue(result['ready'])
        self.assertIn('GGA = PE\n', result['files']['INCAR'])
        self.assertNotIn('XC_FUNCTIONAL', result['files']['INCAR'])
        self.assertEqual(result['files']['KPOINTS'], 'Regular mesh\n0\nGamma\n4 4 4\n0 0 0\n')
        self.assertNotEqual(result['files']['POSCAR'], 'not a POSCAR')

    def test_native_spacing_frozen_bundle_and_dispatch_payload(self):
        import tarfile
        from backend import source_contracts
        node=self.project['nodes'][1]['data']
        draft=node['inputDraft']
        draft.update(sampling='spacing',kspacing='0.25',kgamma='.FALSE.',grid='unused')
        report=inputs.generate(self.project,'c')
        self.assertTrue(report['ready'],report['errors'])
        self.assertNotIn('KPOINTS',report['files'])
        self.assertIn('KGAMMA = .FALSE.',report['files']['INCAR'])
        with patch.object(execution,'ROOT',inputs.ROOT):
            frozen=inputs.freeze(self.project,'c','合成输入')
            _,files=execution.bundle(frozen['id'])
            self.assertNotIn('KPOINTS',files)
            config={'alias':'jutai-5','vasp_executable':'/opt/vasp_std','remote_workspace_root':'$HOME/230269265lht'}
            rendered={'resource_ready':True,'profile':{'node':'node02','ppn':4},'script':'#!/bin/bash\ntrue\n'}
            root={'exit_code':0,'stdout':'FPILOT_ROOT_ABS=/home/user/230269265lht\nFPILOT_ROOT_SNAPSHOT=1:2:3:4\n','stderr':''}
            with patch.object(execution.servers,'preview',return_value=rendered),patch.object(execution,'ssh',return_value=root):
                prepared=execution.prepare.__wrapped__(frozen['id'],config,'probe','node02',cores=4)
            self.assertTrue(prepared['input_audit']['checks']['required_inputs_nonempty'])
            with patch.object(execution.servers,'capacity_probe',return_value={'id':'test'}),patch.object(execution.servers,'preview',return_value=rendered),patch.object(execution,'ssh',return_value={'exit_code':0,'stdout':'FPILOT_JOB_ID=12.site\n','stderr':''}) as remote:
                execution.submit(prepared['id'])
            with tarfile.open(fileobj=io.BytesIO(remote.call_args_list[0].args[2])) as tar:
                self.assertNotIn('KPOINTS',tar.getnames())
                self.assertEqual(tar.extractfile('INCAR').read(),files['INCAR'])
        self.assertTrue(source_contracts.same_wave_sampling(files,report['files']))
        draft.update(sampling='explicit',grid='4 4 4')
        fixed=inputs.generate(self.project,'c')['files']['KPOINTS']
        lattice=self.project['nodes'][0]['data']['structure']['lattice']
        self.project['nodes'][0]['data']['structure']['lattice']=[[2*v for v in row] for row in lattice]
        self.assertEqual(inputs.generate(self.project,'c')['files']['KPOINTS'],fixed)
        draft['sampling']='spacing'
        bigger=inputs.generate(self.project,'c')
        self.assertFalse(source_contracts.same_wave_sampling(files,bigger['files']))

    def test_sampling_precedence_and_invalid_native_spacing(self):
        data=self.project['nodes'][1]['data']
        data['parameters'].update(incarMode='complete',completeIncarText='KSPACING=0.2\n')
        self.assertIn('KPOINTS 优先',inputs.generate(self.project,'c')['sampling_note'])
        data['inputDraft'].update(sampling='spacing',kspacing='0.5')
        self.assertEqual(inputs.generate(self.project,'c')['files']['INCAR'],'KSPACING=0.2\n')
        for text in ('KSPACING=0','KSPACING=nan','ENCUT=400','KSPACING=0.2\nKGAMMA=maybe'):
            data['parameters']['completeIncarText']=text
            self.assertFalse(inputs.generate(self.project,'c')['ready'])

    def test_complete_incar_is_the_exact_frozen_document_and_keeps_overlay_draft(self):
        layer=self.project['nodes'][1]['data']['parameters']
        text='# hand written\nCUSTOM_TAG = any value\nNSW = 7\nNCORE = 6\nLCALCPOL=.TRUE.\n'
        layer.update(incarMode='complete',completeIncarText=text,completeIncarFilename='my-input.txt',manualIncarText='ENCUT=900\n')
        report=inputs.generate(self.project,'c')
        self.assertEqual(report['errors'],[])
        self.assertEqual(report['files']['INCAR'],text)
        with patch('backend.branch_bindings.check',return_value=None):
            result=inputs.freeze(self.project,'c','manual input')
        with zipfile.ZipFile(inputs.ROOT/'inputs'/(result['id']+'.zip')) as bundle:
            self.assertEqual(bundle.read('INCAR'),text.encode())
            manifest=json.loads(bundle.read('manifest.json'))
        self.assertEqual(manifest['incar_mode'],'complete')
        self.assertEqual(manifest['parameter_review'],'advisory-v1')
        layer['incarMode']='overlay'
        self.assertIn('ENCUT=900',inputs.generate(self.project,'c')['files']['INCAR'])
        self.assertEqual(layer['completeIncarText'],text)

    def test_duplicate_advice_preserves_both_drafts_and_outputs_one_assignment(self):
        layer=self.project['nodes'][1]['data']['parameters']
        layer['values']['ENCUT']='450';layer['manualIncarText']='# additional\nENCUT=520\n'
        report=inputs.generate(self.project,'c')
        self.assertEqual(report['errors'],[])
        self.assertEqual(report['manual_duplicates'][0]['form_value'],'450')
        self.assertEqual(report['files']['INCAR'].count('ENCUT'),1)
        self.assertEqual(layer['values']['ENCUT'],'450')
        self.assertEqual(layer['manualIncarText'],'# additional\nENCUT=520\n')

    def test_complete_incar_scan_changes_only_the_derived_case(self):
        from backend.scans import case_project
        layer=self.project['nodes'][1]['data']['parameters']
        text='# baseline\nENCUT=410\nCUSTOM = untouched\n'
        layer.update(incarMode='complete',completeIncarText=text)
        derived=case_project(self.project,'c',[{'kind':'incar','tag':'ENCUT'}],['520'])
        self.assertEqual(layer['completeIncarText'],text)
        generated=inputs.generate(derived,'c')
        self.assertEqual(generated['errors'],[])
        self.assertEqual(inputs.incar_text.parse(generated['files']['INCAR'])[0]['ENCUT'],'520')
        self.assertIn('CUSTOM = untouched',generated['files']['INCAR'])

    def test_complete_incar_parse_diagnostics_do_not_rewrite_or_block_text(self):
        layer=self.project['nodes'][1]['data']['parameters']
        text='USER_TAG = "unfinished\n'
        layer.update(incarMode='complete',completeIncarText=text)
        generated=inputs.generate(self.project,'c')
        self.assertEqual(generated['errors'],[])
        self.assertEqual(generated['files']['INCAR'],text)
        self.assertTrue(any('未解析' in w for w in generated['warnings']))

    def test_manual_incar_override_delete_and_exact_frozen_text(self):
        from backend import incar_text
        from unittest.mock import patch
        shared=self.project['parameters']['shared']
        local=self.project['nodes'][1]['data']['parameters']
        shared['manualIncarText']='# shared\nENCUT=420; NELM=90\n'
        local['values']['ENCUT']='500'
        local['manualIncarText']='# local\nENCUT=520\nCUSTOM_TAG=odd value\n'
        with patch.object(execution,'ssh',side_effect=AssertionError('local text preview must not use SSH')):
            report=inputs.generate(self.project,'c')
            self.assertEqual(report['errors'],[])
            self.assertEqual(report['incar_tags']['ENCUT']['value'],'520')
            self.assertIn('手动文本',report['incar_tags']['ENCUT']['source'])
            self.assertEqual(incar_text.parse(report['files']['INCAR'])[1],[])
            frozen=inputs.freeze(self.project,'c','manual text')
        with zipfile.ZipFile(inputs.ROOT/'inputs'/(frozen['id']+'.zip')) as archive:
            self.assertEqual(archive.read('INCAR').decode(),report['files']['INCAR'])
        local['manualIncarText']=''
        self.assertEqual(inputs.generate(self.project,'c')['incar_tags']['ENCUT']['value'],'500')
        del local['values']['ENCUT']
        self.assertEqual(inputs.generate(self.project,'c')['incar_tags']['ENCUT']['value'],'420')

    def test_manual_moments_and_hubbard_do_not_need_form_tables(self):
        local=self.project['nodes'][1]['data']['parameters']
        local['manualIncarText']='ISPIN=2\nMAGMOM=1 \\\n -1\nLDAU=.TRUE.\nLDAUTYPE=2\nLMAXMIX=2\nLDAUL=1\nLDAUU=3\nLDAUJ=0\n'
        report=inputs.generate(self.project,'c')
        self.assertEqual(report['errors'],[])
        self.assertEqual(report['incar_tags']['LDAUU']['value'],'3')
        self.assertIn('MAGMOM=1 \\\n -1',report['files']['INCAR'])
        local['manualIncarText']='ICHARG=11\n'
        self.assertTrue(any('来源建议' in s for s in inputs.generate(self.project,'c')['warnings']))
        from backend import source_contracts
        local['manualIncarText']='LSORBIT=1\nISPIN=1\nMAGMOM=0 0 1 0 0 -1\n'
        frozen=inputs.freeze(self.project,'c','manual SOC runtime')
        self.assertTrue(next(r for r in inputs.history('p') if r['id']==frozen['id'])['requires_ncl'])
        self.assertEqual(source_contracts.tag(inputs.generate(self.project,'c')['files']['INCAR'],'LSORBIT'),'.TRUE.')
        with self.assertRaisesRegex(ValueError,'NCORE=1'):
            source_contracts.validate_pead('LCALCPOL=1; NCORE=6\n')

    def test_explicit_poscar_text_reaches_generation_and_frozen_zip_verbatim(self):
        from backend.structure_edit import edit_poscar
        parent = self.project['nodes'][0]['data']['structure']
        lines = parent['poscar'].splitlines(keepends=True)
        lines[0], lines[1] = 'EOS length scale\n', '1.01\n'
        text = ''.join(lines)
        doc = edit_poscar(parent, text)['structure']
        self.project['nodes'][0]['data']['structure'] = doc
        report = inputs.generate(self.project, 'c')
        self.assertFalse(report['errors'])
        self.assertEqual(report['files']['POSCAR'], text)
        frozen = inputs.freeze(self.project, 'c', 'EOS scale')
        with zipfile.ZipFile(inputs.ROOT / 'inputs' / (frozen['id'] + '.zip')) as bundle:
            self.assertEqual(bundle.read('POSCAR').decode(), text)
        doc['poscarText'] = text.replace('1.01\n', '1.02\n', 1)
        with self.assertRaisesRegex(ValueError, '不一致'):
            inputs.freeze(self.project, 'c', 'stale text must not freeze')

    def test_mesh_generation_information_is_optional_frozen_and_never_recalculates_old_grid(self):
        from backend import kpoints
        lattice=self.project['nodes'][0]['data']['structure']['lattice']
        suggestion=kpoints.suggest(lattice,.04)
        draft=self.project['nodes'][1]['data']['inputDraft']
        draft.update(grid=' '.join(map(str,suggestion['grid'])),center=suggestion['center'],kmesh_info=json.dumps({**suggestion,'lattice':lattice,'source':{'kind':'reference','label':'导入结构'}}))
        report=inputs.generate(self.project,'c')
        self.assertFalse(report['errors']);self.assertEqual(report['kmesh_generation']['grid'],suggestion['grid'])
        frozen=inputs.freeze(self.project,'c','test mesh provenance')
        self.assertEqual(frozen['manifest']['kmesh_generation'],report['kmesh_generation'])
        original=(inputs.ROOT/'inputs'/(frozen['id']+'.zip')).read_bytes()
        draft.update(grid='8 8 8');draft.pop('kmesh_info')
        updated=inputs.generate(self.project,'c');self.assertNotIn('kmesh_generation',updated)
        self.assertIn('8 8 8',updated['files']['KPOINTS'])
        self.assertEqual((inputs.ROOT/'inputs'/(frozen['id']+'.zip')).read_bytes(),original)

    def test_wiki_enum_values_survive_incar_generation(self):
        layer = self.project['nodes'][1]['data']['parameters']
        layer['values'].update(ICHARG='12', ALGO='Exact', PREC='SingleN',
                               ISMEAR='4', LORBIT='14', LDAU='true',
                               LDAUTYPE='3', LMAXMIX='4')
        layer['hubbard'] = {'Si': {'l':'1', 'u':'-0.2', 'j':'0.1'}}
        report = inputs.generate(self.project, 'c')
        self.assertEqual(report['errors'], [])
        for tag, value in layer['values'].items():
            self.assertEqual(report['parameters'][tag]['validation'], 'typed')
            if tag != 'LDAU':
                self.assertIn(f'{tag} = {value}\n', report['files']['INCAR'])
        self.assertIn('LDAUU = -0.2\n', report['files']['INCAR'])
        self.assertIn('LDAUJ = 0.1\n', report['files']['INCAR'])

    def test_catalog_typed_passthrough_custom_and_restart_contract(self):
        layer=self.project['nodes'][1]['data']['parameters']
        layer['values'].update(ALGO='All',NBANDS='16',
                               LWAVE='true',LCHARG='true',LASPH='true',LREAL='Auto',ISYM='0',
                               NCORE='2',KPAR='2',ADDGRID='.TRUE.')
        report=inputs.generate(self.project,'c')
        self.assertEqual(report['errors'],[])
        self.assertIn('ALGO = All\n',report['files']['INCAR'])
        self.assertIn('ADDGRID = .TRUE.\n',report['files']['INCAR'])
        self.assertIn('LWAVE = .TRUE.\n',report['files']['INCAR'])
        self.assertEqual(report['parameters']['ADDGRID']['validation'],'official-passthrough')
        self.assertEqual(report['incar_tags']['LWAVE']['value'],'.TRUE.')
        self.assertEqual(report['incar_tags']['GGA']['source'],'XC_FUNCTIONAL')
        self.assertEqual(len(report['parameter_catalog']['revision']),64)
        layer['values'].update(NEDOS='501',EMIN='-5',EMAX='5')
        self.assertTrue(inputs.generate(self.project,'c')['warnings'])
        for tag in ('NEDOS','EMIN','EMAX'): del layer['values'][tag]
        layer['values']['MYTAG']='7'
        self.assertEqual(inputs.generate(self.project,'c')['errors'], [])
        layer['confirmed_custom_tags']=['MYTAG']
        self.assertEqual(inputs.generate(self.project,'c')['parameters']['MYTAG']['validation'],'unverified-custom')
        for key,value in [('MYTAG','1; LCHARG=.FALSE.'),('ISTART','1'),('ICHARG','11')]:
            layer['values'][key]=value
            self.assertTrue(inputs.generate(self.project,'c')['warnings'],key)
            layer['values'][key]='0' if key=='ISTART' else '2' if key=='ICHARG' else '7'
        layer['values']['EMAX']='-6'
        self.assertTrue(inputs.generate(self.project,'c')['warnings'])

    def test_conditional_files_follow_final_incar(self):
        data = self.project['nodes'][1]['data']
        layer = data['parameters']
        layer.update(incarMode='complete')
        for text, expected in [('ICHARG=12', []), ('ICHARG=11', ['CHGCAR']),
                               ('ISTART=3; ICHARG=2', ['WAVECAR', 'TMPCAR']),
                               ('ICHARG=14', ['POT'])]:
            with self.subTest(text=text):
                layer['completeIncarText'] = text
                report = inputs.generate(self.project, 'c')
                self.assertEqual([row['file'] for row in report['file_requirements']], expected)
                self.assertEqual(bool(report['errors']), bool(expected), report['errors'])
        layer['completeIncarText'] = 'ICHARG=1'
        report = inputs.generate(self.project, 'c')
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['file_requirements'][0]['status'], '待选择')
        layer['completeIncarText'] = 'ICHARG=5'
        self.assertTrue(any('vasp.lock' in msg for msg in inputs.generate(self.project, 'c')['errors']))

    def test_parallel_parameters_match_selected_mpi_ranks(self):
        execution.validate_parallel('ENCUT = 400\nKPAR = 3\nNCORE = 2\n',12)
        with self.assertRaisesRegex(ValueError,'不整除'):
            execution.validate_parallel('KPAR = 3\nNCORE = 2\n',16)
        with self.assertRaisesRegex(ValueError,'正整数'):
            execution.validate_parallel('KPAR = 0\n',16)

    def test_parameter_advice_does_not_block_freeze(self):
        for key,value in [('ENCUT',None),('ENCUT','-1'),('ENCUT','NaN'),('NSW','3')]:
            p=copy.deepcopy(self.project);p['nodes'][1]['data']['parameters']['values'][key]=value
            report=inputs.generate(p,'c')
            self.assertEqual(report['errors'],[],(key,value))
            self.assertTrue(report['warnings'])
            self.assertEqual(inputs.freeze(p,'c','explicit parameter choice')['manifest']['parameter_review'],'advisory-v1')


    def test_potcar_order_xc_and_corruption(self):
        for raw in [self.potcar.replace(b'PBE Si', b'PBE Fe'), self.potcar.replace(b'PE\n', b'CA\n')]:
            key = inputs.upload_potcar(base64.b64encode(raw).decode())['id']
            self.project['nodes'][1]['data']['inputDraft']['potcar_id'] = key
            report=inputs.generate(self.project,'c')
            self.assertTrue(report['errors'] if b'PBE Fe' in raw else report['warnings'])
        (inputs.ROOT / 'potcars' / key).write_bytes(b'broken')
        self.assertTrue(inputs.generate(self.project, 'c')['errors'])

    def test_moments_atom_order_and_hubbard(self):
        shared = self.project['parameters']['shared']
        shared['values'].update(ISPIN='2', LDAU='true', LDAUTYPE='2', LMAXMIX='2')
        atoms = self.project['nodes'][0]['data']['structure']['atoms']
        shared['moments'] = {atoms[1]['id']: '-1', atoms[0]['id']: '1'}
        shared['hubbard'] = {'Si': {'l': '1', 'u': '2', 'j': '0.5'}}
        report = inputs.generate(self.project, 'c')
        self.assertEqual(report['errors'], [])
        self.assertIn('MAGMOM = 1.0 -1.0\n', report['files']['INCAR'])
        self.assertIn('LDAUU = 2.0\n', report['files']['INCAR'])
        del shared['moments'][atoms[0]['id']]
        self.assertTrue(inputs.generate(self.project, 'c')['warnings'])

    def test_relax_and_pending_downstream(self):
        relax = self.project['nodes'][1]
        relax['data']['kind'] = 'relax'
        relax['data']['parameters']['values'].update(NSW='80', EDIFFG='-0.02')
        self.assertTrue(inputs.generate(self.project, 'c')['ready'])
        scf = copy.deepcopy(relax); scf['id'] = 'd'; scf['data']['kind'] = 'scf'
        scf['data']['parameters']['values'] = {}
        self.project['nodes'].append(scf); self.project['edges'].append({'source': 'c', 'target': 'd'})
        report = inputs.generate(self.project, 'd')
        self.assertEqual(report['errors'], [])
        self.assertFalse(report['ready'])
        self.assertNotIn('POSCAR', report['files'])
        self.assertEqual(report['dependencies'][0]['file'], 'CONTCAR')
        key = inputs.freeze(self.project, 'd', 'pending')['id']
        saved = inputs.frozen_preview(key, 'p', 'd')
        self.assertIn('POSCAR.reference', saved['files'])
        self.assertNotIn('POSCAR', saved['files'])
        self.assertEqual(saved['sources'], ['CONTCAR'])

    def test_bands_charge_dependency_and_bad_kpoints(self):
        bands = copy.deepcopy(self.project['nodes'][1]); bands['id'] = 'b'; bands['data']['kind'] = 'bands'
        bands['data']['inputDraft'].update(line_points='20', path='0 0 0 G\n0.5 0 0 X')
        self.project['nodes'].append(bands); self.project['edges'].append({'source': 'c', 'target': 'b'})
        report = inputs.generate(self.project, 'b')
        self.assertEqual(report['errors'], [])
        self.assertIn('ICHARG = 11', report['files']['INCAR'])
        self.assertEqual([d['file'] for d in report['dependencies']], ['POSCAR', 'CHGCAR'])
        bands['data']['inputDraft']['path'] = '0 0 0'
        self.assertTrue(inputs.generate(self.project, 'b')['errors'])

    def test_dos_window_is_typed_and_preserves_charge_contract(self):
        import copy
        dos=copy.deepcopy(self.project['nodes'][1]);dos['id']='d';dos['data']['kind']='dos'
        dos['data']['parameters']['values'].update(NEDOS='501',EMIN='-5',EMAX='5',ICHARG='11')
        self.project['nodes'].append(dos);self.project['edges'].append({'source':'c','target':'d'})
        report=inputs.generate(self.project,'d')
        self.assertEqual(report['errors'],[])
        self.assertIn('EMIN = -5\n',report['files']['INCAR'])
        self.assertIn('ICHARG = 11\n',report['files']['INCAR'])
        self.assertEqual([d['file'] for d in report['dependencies']],['POSCAR','CHGCAR'])

    def test_project_history_isolated_before_recent_limit_and_recoverable(self):
        first=inputs.freeze(self.project,'c','project one')
        other=copy.deepcopy(self.project);other['id']='other';other['name']='other';other['remoteSlug']='other'
        second=inputs.freeze(other,'c','project two')
        self.assertEqual([row['id'] for row in inputs.history('p')],[first['id']])
        self.assertFalse(inputs.history('p')[0]['requires_ncl'])
        self.assertEqual([row['id'] for row in inputs.history('other')],[second['id']])
        marker=inputs.ROOT/'recycle'/'inputs'/first['id'];marker.parent.mkdir(parents=True);marker.write_text('{}')
        self.assertEqual(inputs.history('p'),[])
        marker.unlink()
        self.assertEqual(inputs.history('p')[0]['id'],first['id'])

    def test_history_reports_runtime_requirement_from_frozen_incar(self):
        values=self.project['parameters']['shared']['values']
        values.update(ISPIN='1', LSORBIT='true', LNONCOLLINEAR='true', SAXIS='0 0 1')
        self.project['nodes'][1]['data']['parameters']['moments']={atom['id']:'0 0 1' for atom in self.project['nodes'][0]['data']['structure']['atoms']}
        frozen=inputs.freeze(self.project,'c','SOC runtime review')
        row=next(item for item in inputs.history('p') if item['id']==frozen['id'])
        self.assertTrue(row['requires_ncl'])

    def test_shared_potcar_and_dos_managed_charge(self):
        key=self.project['nodes'][1]['data']['inputDraft'].pop('potcar_id')
        self.project['sharedPotcar']={'id':key}
        self.project['parameters']['shared']['values']['ICHARG']='2'
        dos=copy.deepcopy(self.project['nodes'][1]);dos['id']='d';dos['data']['kind']='dos'
        self.project['nodes'].append(dos);self.project['edges'].append({'source':'c','target':'d'})
        report=inputs.generate(self.project,'d')
        self.assertEqual(report['errors'],[])
        self.assertEqual(report['potcar_source'],'项目共享')
        self.assertIn('ICHARG = 2\n',report['files']['INCAR'])
        self.assertEqual(report['incar_tags']['ICHARG']['source'],'共享设置')
        self.assertNotIn('LORBIT',report['incar_tags'])
        dos['data']['parameters']['values']['LORBIT']='10'
        self.assertIn('LORBIT = 10\n',inputs.generate(self.project,'d')['files']['INCAR'])

    def test_soc_and_noncollinear_require_vector_moments(self):
        shared=self.project['parameters']['shared']
        atoms=self.project['nodes'][0]['data']['structure']['atoms']
        shared['values'].update(LSORBIT='true',SAXIS='0 0 1',GGA_COMPAT='false',LORBMOM='true',LASPH='true')
        shared['moments']={atoms[0]['id']:'0 0 4',atoms[1]['id']:'0 0 -4'}
        result=inputs.generate(self.project,'c')
        self.assertEqual(result['errors'],[])
        incar=result['files']['INCAR']
        for tag,value in [('LSORBIT','.TRUE.'),('SAXIS','0 0 1'),('GGA_COMPAT','.FALSE.'),
                          ('LORBMOM','.TRUE.'),('MAGMOM','0.0 0.0 4.0 0.0 0.0 -4.0')]:
            self.assertIn(f'{tag} = {value}\n',incar)
        with tempfile.TemporaryDirectory() as directory:
            for name, text in result['files'].items():
                Path(directory, 'POSCAR' if name=='POSCAR.reference' else name).write_text(text)
            Path(directory,'POTCAR').write_bytes(self.potcar)
            self.assertEqual(execution.servers.pbs.audit_inputs(directory,profile='static',executable='vasp_ncl')['status'],'PASS')
            self.assertEqual(execution.servers.pbs.audit_inputs(directory,profile='static',executable='vasp_std')['status'],'FAIL')
        shared['values']['ISPIN']='2'
        self.assertTrue(any('ISPIN=1' in error for error in inputs.generate(self.project,'c')['warnings']))
        shared['values']['ISPIN']='1'
        shared['moments'][atoms[1]['id']]='-4'
        self.assertTrue(any('三个初始 MAGMOM' in error for error in inputs.generate(self.project,'c')['warnings']))
        shared['moments'][atoms[1]['id']]='0 0 -4'
        shared['values']['SAXIS']='0 0 0'
        self.assertTrue(any('SAXIS' in error for error in inputs.generate(self.project,'c')['warnings']))

    def test_wannier_projection_count_is_per_channel(self):
        wannier=copy.deepcopy(self.project['nodes'][1]);wannier['id']='w';wannier['data']['kind']='vasp-wannier'
        wannier['data']['stageSlug']='vasp-wannier';wannier['data']['inputDraft'].update(projections='Si:s\nSi:p',num_wann='8')
        self.project['nodes'].append(wannier);self.project['edges'].append({'source':'c','target':'w'})
        self.assertNotIn('LORBIT',inputs.generate(self.project,'w')['incar_tags'])
        wannier['data']['parameters']['values']['LORBIT']='10'
        self.assertIn('LORBIT = 10\n',inputs.generate(self.project,'w')['files']['INCAR'])
        for spin in ('1','2'):
            self.project['parameters']['shared']['values']['ISPIN']=spin
            if spin=='2':
                self.project['parameters']['shared']['moments']={a['id']:'0' for a in self.project['nodes'][0]['data']['structure']['atoms']}
            report=inputs.generate(self.project,'w')
            self.assertEqual(report['errors'],[])
            self.assertEqual(report['incar_tags']['NUM_WANN']['value'],'8')
            self.assertIn('Begin Projections\nSi:s\nSi:p\nEnd Projections',report['files']['INCAR'])
            self.assertIn('ICHARG = 11\n',report['files']['INCAR'])
        wannier['data']['inputDraft']['projections']='Si:q'
        report=inputs.generate(self.project,'w')
        self.assertEqual(report['errors'], [])
        self.assertIn('Si:q',report['files']['INCAR'])

    def test_soc_vasp_wannier_projection_input_is_not_artificially_blocked(self):
        wannier=copy.deepcopy(self.project['nodes'][1]);wannier['id']='w';wannier['data']['kind']='vasp-wannier'
        wannier['data']['stageSlug']='vasp-wannier';wannier['data']['inputDraft'].update(projections='Si:s\nSi:p',num_wann='16')
        self.project['nodes'].append(wannier);self.project['edges'].append({'source':'c','target':'w'})
        atoms=self.project['nodes'][0]['data']['structure']['atoms']
        self.project['parameters']['shared']['values'].update(LSORBIT='true',LNONCOLLINEAR='true',SAXIS='0 0 1')
        self.project['parameters']['shared']['moments']={atom['id']:'0 0 2' for atom in atoms}
        report=inputs.generate(self.project,'w')
        self.assertEqual(report['errors'],[])
        self.assertIn('LSORBIT = .TRUE.\n',report['files']['INCAR'])
        self.assertIn('LNONCOLLINEAR = .TRUE.\n',report['files']['INCAR'])
        self.assertEqual(report['incar_tags']['NUM_WANN']['value'],'16')
        wannier['data']['inputDraft']['num_wann']=''
        self.assertTrue(any('NUM_WANN' in error for error in inputs.generate(self.project,'w')['warnings']))

    def test_freeze_is_deterministic_independent_and_verified(self):
        first = inputs.freeze(self.project, 'c', 'synthetic test only')
        again = inputs.freeze(self.project, 'c', 'synthetic test only')
        self.assertEqual(first['id'], again['id'])
        raw = (inputs.ROOT / 'inputs' / (first['id'] + '.zip')).read_bytes()
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            for name, meta in manifest['files'].items():
                self.assertEqual(inputs.digest(archive.read(name)), meta['sha256'])
        self.project['parameters']['shared']['values']['ENCUT'] = '500'
        changed = inputs.freeze(self.project, 'c', 'new settings')
        self.assertNotEqual(first['id'], changed['id'])
        self.assertEqual(raw, (inputs.ROOT / 'inputs' / (first['id'] + '.zip')).read_bytes())

    def test_fixed_charge_reports_parent_model_changes_for_review(self):
        bands = copy.deepcopy(self.project['nodes'][1]); bands['id'] = 'b'; bands['data']['kind'] = 'bands'
        bands['data']['inputDraft'].update(line_points='20', path='0 0 0 G\n0.5 0 0 X')
        bands['data']['parameters']['values']['ENCUT'] = '500'
        self.project['nodes'].append(bands); self.project['edges'].append({'source': 'c', 'target': 'b'})
        report = inputs.generate(self.project, 'b')
        self.assertEqual(report['errors'], [])
        self.assertTrue(any('ENCUT' in warning for warning in report['warnings']))

    def test_scf_from_scf_declares_charge_handoff(self):
        child = copy.deepcopy(self.project['nodes'][1])
        child['id'] = 'pol'
        child['data']['parameters']['values'].update(ICHARG='1', LCALCPOL='true')
        self.project['nodes'].append(child)
        self.project['edges'].append({'source': 'c', 'target': 'pol'})
        report = inputs.generate(self.project, 'pol')
        self.assertEqual(report['errors'], [])
        self.assertEqual([item['file'] for item in report['dependencies']], ['POSCAR', 'CHGCAR'])
        self.assertIn('ICHARG = 1\n', report['files']['INCAR'])
        self.assertIn('ISTART = 0\n', report['files']['INCAR'])
        self.assertFalse(report['restart_required'])

    def test_assembly_uses_structure_order_not_selection_order(self):
        si = base64.b64encode(self.potcar).decode()
        fe = base64.b64encode(self.potcar.replace(b'PBE Si', b'PBE Fe')).decode()
        key = inputs.assemble_potcar([si, fe], ['Fe', 'Si'])['id']
        raw = inputs.potcar_bytes(key)
        self.assertLess(raw.index(b'PBE Fe'), raw.index(b'PBE Si'))
        with self.assertRaises(ValueError):
            inputs.assemble_potcar([si, si], ['Si'])
        with self.assertRaises(ValueError):
            inputs.assemble_potcar([si], ['Fe', 'Si'])


if __name__ == '__main__':
    unittest.main()
