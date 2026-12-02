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

    def test_frozen_report_matches_bytes_project_and_source_pair(self):
        record = dict(id='a'*32, extension_id='producer', state='COMPLETED', project_id='p',
                      outputs=[dict(path='wf.json',size_bytes=2,available=True)],
                      sources=[dict(attempt_id='up'),dict(attempt_id='down')])
        rule = dict(field='wf',path='wf.json',producer='producer',match='same_sources',source_count=2)
        manifest = {'ui_schema':{'ui:projectArtifact':rule}}
        args = [dict(project_id='p',upstream_artifact=dict(analysis_id=record['id'],path='wf.json')),
                manifest,dict(wf='data:application/json;base64,e30='),record['sources'][::-1]]
        with tempfile.TemporaryDirectory() as tmp, patch.object(runs,'ROOT',Path(tmp)), patch.object(runs,'get',return_value=record), patch.object(runs,'assert_available'):
            file = runs.directory(record['id'])/'outputs/wf.json'
            file.parent.mkdir(parents=True)
            file.write_bytes(b'{}')
            self.assertEqual(runs.artifact_binding(*args)['upstream_artifact']['analysis_id'],record['id'])
            with self.assertRaisesRegex(ValueError,'计算来源'):
                runs.artifact_binding(*args[:3],[dict(attempt_id='other'),dict(attempt_id='up')])
            with self.assertRaisesRegex(ValueError,'项目'):
                runs.artifact_binding({**args[0],'project_id':'other'},*args[1:])
            file.write_bytes(b'[]')
            with self.assertRaisesRegex(ValueError,'内容已变化'):
                runs.artifact_binding(*args)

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
