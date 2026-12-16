import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import extension_runs as runs
from backend.storage import WorkspaceStore
from test_node_editability import project


class AnalysisCardTests(unittest.TestCase):
    def test_save_and_reopen_card(self):
        p = project()
        data = dict(kind='analysis', executionMode='analysis', stageSequence=10, stageSlug='analysis',
                    params={}, analysisBinding={'report':{'nodeId':'up','analysisId':'record','path':'r.json'}})
        p['nodes'].append({'id':'card','data':data})
        workspace = {'activeId':p['id'],'projects':[p]}
        with tempfile.TemporaryDirectory() as tmp:
            store = WorkspaceStore(Path(tmp))
            store.save(workspace, 0)
            self.assertEqual(store.read()['workspace'], workspace)
            data['analysisBinding']['report'].pop('path')
            with self.assertRaises(ValueError):
                store.save(workspace, 1)

    def test_legacy_optional_report_can_only_run_with_raw_inputs(self):
        rule = dict(field='wf', auto_when='auto')
        manifest = {'ui_schema':{'ui:projectArtifact':rule},
                    'options_schema':{'type':'object','properties':{'auto':{'type':'boolean'},'wf':{'type':'string'}}}}
        self.assertEqual(runs.independent_options({'options':{'auto':False}}, manifest), {'auto':False})
        for options in ({'wf':'data:text/plain;base64,e30='},{'auto':True}):
            with self.assertRaisesRegex(ValueError, '报告'):
                runs.independent_options({'options':options}, manifest)
        manifest['options_schema']['required']=['wf']
        with self.assertRaisesRegex(ValueError, '必需报告'):
            runs.independent_options({}, manifest)
        manifest['ui_schema']={'ui:projectArtifacts':[rule]}
        with self.assertRaisesRegex(ValueError, '必需报告'):
            runs.independent_options({}, manifest)

    def test_reuse_accepts_renamed_report_and_rejects_changed_binding(self):
        rule = dict(field='wf', producer='orbitals', path='wf.json', match='same_sources', source_count=2)
        source = dict(id='a'*32, sources=[dict(attempt_id='up'), dict(attempt_id='down')], extension_id='orbitals',
                      state='COMPLETED', outputs=[dict(path='wf.json', available=True, size_bytes=2)])
        consumer = dict(id='x', manifest=dict(name='consumer'), state='COMPLETED', extension_id='consumer',
                        sources=source['sources'][::-1], created_at='t',
                        options=dict(wf='data:application/json;name=renamed.json;base64,e30='))
        other = {**consumer, 'upstream_artifact':dict(analysis_id='other', path='wf.json')}
        changed = {**consumer, 'options':dict(wf='data:application/json;base64,W10=')}
        with tempfile.TemporaryDirectory() as tmp, patch.object(runs,'ROOT',Path(tmp)), patch.object(runs,'card_records',return_value=[source]), patch.object(runs,'history',return_value=[other,changed,consumer]), patch.object(runs.p,'installed',return_value={'manifest':{'ui_schema':{'ui:projectArtifact':rule}}}):
            file = runs.directory(source['id'])/'outputs/wf.json'
            file.parent.mkdir(parents=True)
            file.write_bytes(b'{}')
            self.assertEqual([r['id'] for r in runs.reusable_analyses('project',source['id'],'consumer')],['x'])
