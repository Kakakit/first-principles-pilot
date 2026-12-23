"""Historical VASP observations use real read-only reader on synthetic files."""
import hashlib
import subprocess
import sys
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import test_chain_runs
from backend import (artifact_delete, chain_runs, extension_runs, structure_snapshots, artifacts, execution as ex, external_vasp as imports, inputs, file_lifecycle,
                     recycle, remote_cleanup, result_overview, source_contracts, source_files)


class ExternalTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.enterContext = stack.enter_context
        fixture = test_chain_runs.ChainRunTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.project = fixture.project
        self.project['nodes'].pop(1)
        self.project['nodes'][1]['data']['parameters']['values']['LCHARG'] = 'true'
        self.project['edges'] = [{'source':'s','target':'c'}, *self.project['edges'][2:]]
        root = fixture.root.resolve()
        for obj in (artifacts, recycle):
            self.enterContext(patch.object(obj, 'ROOT', root))
        self.enterContext(patch.object(imports.remote_transport, '_interpreter', return_value=sys.executable))
        self.enterContext(patch.object(imports, '_identity', return_value={'host':'test'}))
        self.enterContext(patch.object(ex, 'ssh', side_effect=self.ssh))
        self.path = root/"old $one; echo 'two'"
        self.path.mkdir()
        _, files = ex.bundle(inputs.freeze(self.project, 'c', 'fixture')['id'], allow_dependencies=True)
        for name in ('INCAR','POSCAR','KPOINTS','POTCAR'):
            (self.path/name).write_bytes(files[name])
        (self.path/'CHGCAR').write_bytes(files['POSCAR'])
        (self.path/'OSZICAR').write_text('DAV: 7 -7.5 1E-9 1E-10\n 1 F= -7.5\n')
        (self.path/'OUTCAR').write_text('free  energy   TOTEN = -7.5 eV\nGeneral timing and accounting informations\n')
        (self.path/'private.txt').write_text('not an output')

    def ssh(self, alias, command, **kwargs):
        self.assertEqual(alias, 'one')
        if 'FPILOT_ROOT_ABS=' in command:
            return dict(exit_code=0,stdout='FPILOT_ROOT_ABS=/new-work\nFPILOT_ROOT_SNAPSHOT=1:2:3:4\n',stderr='')
        if 'FPILOT_FILE=' in command:
            # Simulate GNU stat on the macOS host while checking the original bytes.
            return dict(exit_code=0, stdout=''.join(
                'FPILOT_FILE='+f.name+'|'+(hashlib.sha256(f.read_bytes()).hexdigest() if f.name!='CHGCAR' else '-')+
                '|'+str(f.stat().st_size)+'|stamp\n' for f in self.path.iterdir() if 'FPILOT_FILE='+f.name+'|' in command))
        result = subprocess.run(['/bin/bash','-c',command],text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        return dict(exit_code=0, stdout=result.stdout)

    def add(self):
        return imports.register(self.project, 'c', 'one', str(self.path))['id']

    def test_results_and_downstream_freeze(self):
        key = self.add()
        self.assertEqual(key,self.add())
        record = ex.get(key)
        self.assertEqual(record['state'],'COMPLETED')
        self.assertFalse(record.get('job_id'))
        self.assertIsNone(record['evidence']['scheduler_state'])
        self.assertEqual(ex.refresh(key),record)
        summary = result_overview.summarize_record(record, {}, {})
        self.assertTrue(summary['dos_source_candidate'])
        self.assertEqual(summary['metrics']['energy']['value'],-7.5)
        self.assertIn('EDIFF',summary['input']['parameters'])
        self.assertTrue(artifacts.preview(key,'POSCAR')['structure'])
        for name in ('private.txt','POTCAR'):
            with self.assertRaises(ValueError):
                artifacts.preview(key,name)
        self.project['nodes'][2]['data']['sourceDraft'] = {'mode':'upstream','attempt_id':key}
        frozen = inputs.freeze(self.project,'d','imported SCF')
        manifest,_ = ex.bundle(frozen['id'],allow_dependencies=True)
        contract = manifest['source_contract']
        snap = source_contracts.materialize(contract,'one')
        self.assertEqual(snap['source_attempt_id'],key)
        self.assertEqual(ex.source_file_plan(snap,b'LCHARG = .FALSE.\n')['CHGCAR']['mode'],'reflink-or-copy')
        (self.path/'CHGCAR').write_text('changed')
        with self.assertRaisesRegex(ValueError,'已变化'):
            source_contracts.materialize(contract,'one')
        self.assertNotEqual(key,self.add())

    def test_new_preparation_uses_separate_managed_directory(self):
        key = self.add()
        self.project['nodes'][2]['data']['sourceDraft'] = {'mode':'upstream','attempt_id':key}
        frozen = inputs.freeze(self.project,'d','normal DOS')['id']
        config = dict(alias='one',vasp_executable='/opt/vasp_std',remote_workspace_root='/new-work')
        preview = dict(resource_ready=True,profile=dict(node='node02', ppn=4),script='#!/bin/bash\nset -e\ntrue\n')
        with patch.object(ex.servers,'preview',return_value=preview), \
             patch('backend.workbench_settings.snapshot',return_value={}), \
             patch.object(ex.servers.pbs,'audit_inputs',return_value={'status':'PASS'}):
            child = ex.prepare.__wrapped__(frozen, config,'probe','node02',cores=4,project_id='p')
        self.assertEqual(child['state'],'PREPARED')
        self.assertEqual(child['path_schema'],'fpilot.remote-attempt-path')
        self.assertTrue(child['remote_path_absolute'].startswith('/new-work/'))
        self.assertEqual(child['source_file_plan']['CHGCAR']['mode'],'reflink-or-copy')
        self.assertFalse(ex.get(key).get('dispatch_started_at'))

    def test_recycle_and_purge_leave_original_intact(self):
        original = {p:p.read_bytes() for p in self.path.iterdir()}
        key = self.add()
        record = ex.get(key)
        self.assertIsNone(file_lifecycle._candidate('attempts', record))
        with self.assertRaises(ValueError):
            remote_cleanup.validate_record(record)
        recycle.move('attempts',key)
        with self.assertRaisesRegex(ValueError,'回收'):
            self.add()
        recycle.restore('attempts',key)
        self.assertEqual(self.add(),key)
        recycle.move('attempts',key)
        recycle.purge('attempts',key,True)
        self.assertFalse(imports._file(record['bundle_id']).exists())
        self.assertEqual(original,{p:p.read_bytes() for p in self.path.iterdir()})

    def test_node_removal_and_read_only_analysis(self):
        key = self.add()
        with self.assertRaises(ValueError):
            artifact_delete.preview('p',key,'OUTCAR')
        self.assertEqual(structure_snapshots.snapshot('p',key,'POSCAR')['origin']['attempt_id'],key)
        row = extension_runs.describe_sources([dict(kind='attempt',attempt_id=key)],'p',True)[0]
        self.assertTrue(row['external'])
        self.assertEqual(row['stage'],'scf')
        self.assertEqual(file_lifecycle.preview('nodes','c','p',self.project)['assets'],[])
        result = recycle.move('nodes','c',self.project,'p')
        self.assertTrue(recycle.is_recycled('attempts',key))
        recycle.restore('nodes',result['key'])
        self.assertFalse(recycle.is_recycled('attempts',key))
        self.assertTrue((self.path/'OUTCAR').exists())

    def test_reuse_in_chain(self):
        key = self.add()
        report = chain_runs.preview(self.project,['d'],'one',{'c':key})
        self.assertEqual(report['reuse_bindings']['c']['attempt_id'], key)

    def test_mismatched_files_and_target(self):
        key = self.add()
        with patch.object(imports, '_identity',return_value={'host':'other'}):
            with self.assertRaisesRegex(ValueError,'连接目标'):
                imports.verify(ex.get(key))
        with (self.path/'OUTCAR').open('a') as f:
            f.write('NIONS = 2000\n')
        with self.assertRaisesRegex(ValueError,'原子数'):
            self.add()

    def test_missing_optional_files_allow_structure_and_metrics(self):
        for name in ('POTCAR','CHGCAR','OSZICAR'):
            (self.path/name).unlink()
        key = self.add()
        record = ex.get(key)
        summary = result_overview.summarize_record(record, {}, {})
        self.assertFalse(summary['dos_source_candidate'])
        self.assertEqual(summary['metrics']['energy']['value'],-7.5)
        self.assertIsNone(record['evidence']['ediff_reached'])
        self.assertTrue(artifacts.preview(key,'POSCAR')['structure'])
        self.assertEqual(len(record['external_warnings']),3)

    def test_commented_incar_and_real_ediff(self):
        raw = 'ISPIN = 1   (Spin)\nICHARG = 2  (Atomic)\nNSW = 0  (Max ionic steps)\nEDIFF = 1E-6  (SCF; in eV)\n'
        (self.path/'INCAR').write_text(raw)
        with (self.path/'OUTCAR').open('a') as f:
            f.write(' EDIFF = 0.1E-6 stopping-criterion for ELM\n')
        (self.path/'OSZICAR').write_text('DAV: 7 -7.5 5E-7 2E-9\n')
        key = self.add()
        record = ex.get(key)
        self.assertEqual(record['evidence']['ediff_value'],1e-7)
        self.assertFalse(record['evidence']['ediff_reached'])
        self.assertIn('EDIFF',record['external_warnings'][0])
        self.assertEqual(artifacts.preview(key,'INCAR')['text'],raw)
        self.assertEqual(result_overview.frozen_input(record)['parameters']['ICHARG'],'2')

    def test_pressure_enthalpy_does_not_replace_free_energy(self):
        with (self.path/'OUTCAR').open('a') as f:
            f.write(' enthalpy is  TOTEN = -5.0 eV   P V= 2.5\n')
        summary = result_overview.summarize_record(ex.get(self.add()), {}, {})
        self.assertEqual(summary['metrics']['energy']['value'],-7.5)

    def test_partial_and_invalid(self):
        (self.path/'OUTCAR').write_text('free  energy   TOTEN = -7 eV\n')
        record = ex.get(self.add())
        self.assertEqual(record['state'],'IMPORTED')
        self.assertTrue(source_contracts.eligible(record,'upstream','charge'))
        (self.path/'OUTCAR').unlink()
        with self.assertRaisesRegex(ValueError,'OUTCAR'):
            self.add()
        (self.path/'OUTCAR').symlink_to(self.path/'private.txt')
        with self.assertRaisesRegex(ValueError,'普通文件'):
            self.add()
