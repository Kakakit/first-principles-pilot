import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from backend import app, workbench_settings


class PersonalModuleSettingsTests(unittest.TestCase):
    def test_mixed_order_and_stage_members_round_trip(self):
        layout = {'shown':['mine'], 'hidden':[], 'order':['system:3','mine','system:0'],
                  'members':{'0':['EDIFF','PREC'], 'custom:mine':['ENCUT','SIGMA']}}
        library = {'modules':[{'id':'mine','name':'精度','tags':['SIGMA']}],
                   'fields':{}, 'stages':{'scf':layout}}
        with tempfile.TemporaryDirectory() as temp, patch.object(workbench_settings, 'ROOT', Path(temp)):
            app.workbench_settings_save({'parameter_modules_revision':0,'parameter_modules':library})
            self.assertEqual(app.workbench_settings_read()['parameter_modules'], library)
            for invalid in [{'order':['mine','mine']}, {'order':['missing']},
                            {'members':{'custom:mine':['ENCUT','ENCUT']}}]:
                with self.assertRaises(HTTPException):
                    app.workbench_settings_save({'parameter_modules_revision':1,
                        'parameter_modules':{**library,'stages':{'scf':{**layout,**invalid}}}})
            self.assertEqual(app.workbench_settings_read()['parameter_modules'], library)

    def test_settings_survive_other_clients_and_stale_changes(self):
        library = {'modules': [{'id': 'output', 'name': '输出', 'tags': ['LVTOT']}],
                   'fields': {'LVTOT': {'tag':'LVTOT','kind':'boolean','label':'总势','choices':[]}},
                   'stages': {'dos': {'shown':['output'],'hidden':['2']}}}
        with tempfile.TemporaryDirectory() as temp, patch.object(workbench_settings, 'ROOT', Path(temp)):
            def save(revision, value):
                return app.workbench_settings_save({'parameter_modules_revision':revision,'parameter_modules':value})
            save(0, library)
            app.workbench_settings_save({'history_limit':10})
            self.assertEqual(app.workbench_settings_read()['parameter_modules'], library)
            with self.assertRaises(HTTPException) as stale:
                save(0, {**library, 'stages':{}})
            self.assertEqual(stale.exception.status_code, 409)
            with self.assertRaises(HTTPException) as nodes:
                save(1, {**library, 'nodes':{}})
            self.assertEqual(nodes.exception.status_code, 422)
            self.assertEqual(app.workbench_settings_read()['parameter_modules_revision'], 1)
            self.assertEqual(save(1, {**library, 'stages':{}})['history_limit'], 10)

    def test_projection_round_trip_through_input_renderer_and_audit(self):
        from backend import inputs, parameter_catalog, incar_text
        value = '"1 3 : d : Pr\n2 : p : Ps\n4 : s : Hy"'
        self.assertEqual(parameter_catalog.validate_value('LOCPROJ', value), 'typed')
        self.assertEqual(parameter_catalog.projection_sites(value), [1, 3, 2, 4])
        output = incar_text.render(inputs.scalar_tags({'LOCPROJ': value, 'ENCUT':'500'}), [])
        tags, duplicates, malformed = incar_text.parse(output)
        self.assertEqual((tags['LOCPROJ'], duplicates, malformed), (value, [], []))
        self.assertIsNone(parameter_catalog.projection_sites('1 : d : Pr\nENCUT = 10'))

    def test_stage_defaults_and_named_templates(self):
        template = {'name':'自洽', 'incar':'ENCUT = 510\nLCHARG = .FALSE.\n'}
        layout = {'shown':[], 'hidden':[], 'defaults':{'ENCUT':'500','LCHARG':'false'}}
        library = {'modules':[], 'fields':{}, 'stages':{'scf':layout}, 'templates':[template]}
        with tempfile.TemporaryDirectory() as temp, patch.object(workbench_settings, 'ROOT', Path(temp)):
            app.workbench_settings_save({'parameter_modules_revision':0, 'parameter_modules':library})
            for change in [{'templates':[template,template]}, {'templates':[dict(template,incar=' ')]},
                           {'stages':{'scf':dict(layout, defaults={'ENCUT':'2\nNSW=5'})}}]:
                with self.assertRaises(HTTPException):
                    app.workbench_settings_save({'parameter_modules_revision':1,'parameter_modules':{**library,**change}})
            self.assertEqual(app.workbench_settings_read()['parameter_modules'],library)
