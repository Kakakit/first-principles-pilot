import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import job_templates, verified_templates, servers


class VerifiedTemplateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.script = root / 'fixtures' / 'example' / 'sample.pbs'
        self.script.parent.mkdir(parents=True)
        text = ('#!/bin/bash\n#PBS -N sample\n#PBS -q batch\n#PBS -l nodes=node01:ppn=4\n'
                'cd "$PBS_O_WORKDIR"\nsource /example/env\nMPI_RUN=/example/mpi\n'
                'VASP_STD=/example/vasp_std\n"$MPI_RUN" "$VASP_STD"\n')
        self.script.write_bytes(text.encode())
        self.sample = ('example', self.script.name, hashlib.sha256(text.encode()).hexdigest(),
                       'vasp_std', 'synthetic', True, '')
        for change in (patch.object(job_templates, 'ROOT', root),
                       patch.object(verified_templates, 'SOURCE_ROOT', root / 'fixtures'),
                       patch.object(servers, 'load_registry', return_value={'hosts':{'example':{}}})):
            change.start()
            self.addCleanup(change.stop)

    def test_registered_host_does_not_expose_a_bundled_script(self):
        self.assertEqual(verified_templates.catalog(), [])
        with self.assertRaises(ValueError):
            verified_templates.import_verified('example')
        self.assertEqual(job_templates.list_templates(), [])

    def fixture(self):
        return patch.object(verified_templates, 'SOURCES', (self.sample,))

    def test_peer_source_is_preserved_and_only_resources_are_mapped(self):
        with self.fixture():
            entry, text = verified_templates.source('example')
            result = verified_templates.import_verified('example')
        record = result['template']
        self.assertEqual(record['original_text'], text)
        self.assertEqual(record['original_hash'], entry['source_hash'])
        preview = job_templates.render_template(record['id'], dict(node='node03', ppn=48, name='sample', walltime='00:10:00'))
        self.assertTrue(preview['submission_supported'], preview['execution_blockers'])
        self.assertEqual(job_templates.code_lines(text), job_templates.code_lines(preview['rendered_text']))
        self.assertIn('#PBS -l nodes=node03:ppn=48', preview['rendered_text'])
        self.assertFalse(job_templates.render_template(record['id'], {}, alias='other')['submission_supported'])
        changed = text + 'exit 0\n'
        copy = job_templates.import_template(changed, 'example', 'vasp_std', 'edited')
        self.assertTrue(job_templates.render_template(copy['id'])['submission_supported'])

    def test_changed_registry_runtime_is_not_covered_by_peer_receipt(self):
        config = dict(vasp_executable='/example/vasp_std', environment_script='/example/env', mpi_executable='/example/mpi')
        with self.fixture(), patch.object(servers, 'select_profile', return_value=config):
            _, text = verified_templates.source('example')
            self.assertTrue(verified_templates.matches(text, 'example'))
            config['vasp_executable'] = '/other/vasp_std'
            self.assertFalse(verified_templates.matches(text, 'example'))

    def test_source_drift_blocks_import_before_writing(self):
        self.script.write_text('changed')
        with self.fixture():
            self.assertFalse(verified_templates.catalog()[0]['executable'])
            with self.assertRaises(ValueError):
                verified_templates.import_verified('example')
            self.assertEqual(job_templates.list_templates(), [])

    def test_static_catalog_route_is_not_shadowed_by_id_route(self):
        from backend.app import app
        from starlette.routing import Match
        route = next(route for route in app.routes if route.matches(dict(type='http', path='/api/job-templates/verified', method='GET'))[0] == Match.FULL)
        self.assertEqual(route.name, 'verified_template_list')
        self.assertEqual(route.endpoint(), [])
        route = next(route for route in app.routes if route.matches(dict(type='http', path='/api/job-templates/verified/example/import', method='POST'))[0] == Match.FULL)
        with self.fixture():
            self.assertEqual(route.endpoint('example')['template']['alias'], 'example')
