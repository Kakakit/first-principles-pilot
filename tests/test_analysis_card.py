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

    def test_two_reports_freeze_independently_and_require_consistent_wannier_model(self):
        import base64
        import json
        from backend import recycle, file_lifecycle

        roles = [('population','occupancy'),('center','centroid')]
        rules = [dict(field=f, title=f, path=f+'.json', producer=producer, match='same_sources',
                      source_count=1, identity_fields={'wf_model':'basis.model'}) for f,producer in roles]
        schema = dict(type='object',properties={f:{'type':'string','format':'data-url'} for f,_ in roles})
        manifest = {'ui_schema':{'ui:projectArtifacts':rules},'options_schema':schema}
        sources = [{'attempt_id':'w90-run'}]
        refs,records = {},{}
        with tempfile.TemporaryDirectory() as tmp, patch.object(runs,'ROOT',Path(tmp)), patch.object(recycle,'ROOT',Path(tmp)), patch.object(file_lifecycle,'remote_is_cleaned',return_value=False), patch.object(runs,'get',side_effect=records.__getitem__):
            for index,(field,producer) in enumerate(roles):
                key=str(index)*32
                filename=field+'.json'
                report=runs.directory(key)/'outputs'/filename
                report.parent.mkdir(parents=True)
                report.write_text(json.dumps({'basis':{'model':'A'},field:1+index}))
                records[key]=dict(id=key,extension_id=producer,state='COMPLETED',project_id='p',manifest={'name':producer},
                                  outputs=[dict(path=filename,size_bytes=report.stat().st_size,available=True)],sources=sources)
                refs[field]={'analysis_id':key,'path':filename}
            payload=dict(project_id='p',upstream_artifacts=refs)
            options,lineage=runs.bound_options(payload,manifest,sources)
            self.assertEqual(set(lineage['upstream_artifacts']),{'center','population'})
            self.assertEqual(lineage['upstream_artifacts']['center']['reference']['schema'],'fpilot.artifact-ref.v1')
            for bad,reason in [({**payload,'project_id':'other'},'来源项目'),({**payload,'upstream_artifacts':{}},'每个'),({**payload,'options':{'center':'manual'}},'手动')]:
                with self.assertRaisesRegex(ValueError,reason):
                    runs.bound_options(bad,manifest,sources)
            with self.assertRaisesRegex(ValueError,'计算运行来源'):
                runs.bound_options(payload,manifest,[{'attempt_id':'other'}])
            report.write_text(report.read_text().replace('"A"','"B"'))
            with self.assertRaisesRegex(ValueError,'wf_model'):
                runs.bound_options(payload,manifest,sources)
            self.assertEqual(json.loads(base64.b64decode(options['center'].split(',')[1]))['basis']['model'],'A')
