import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from backend import ssh_onboarding as wizard, site_registration as sites


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        home=patch.object(Path,'home',return_value=self.home);home.start();self.addCleanup(home.stop)
        self.target={'host':'compute.invalid','user':'researcher','port':'2201'}
        self.jump={'host':'jump.invalid','user':'visitor','port':'2222'}

    def test_direct_and_jump_profiles_resolve_and_retry_without_overwriting(self):
        root=self.home/'.ssh';root.mkdir()
        path=root/'config';original=b'Host original\n HostName old.invalid\n'
        path.write_bytes(original)
        data={'target':self.target,'alias':'research','jump':self.jump}
        wizard.save_config(data)
        saved=path.read_bytes()
        self.assertTrue(saved.endswith(original))
        wizard.save_config(data);self.assertEqual(path.read_bytes(),saved)
        self.assertEqual(list(root.glob('config.before-*'))[0].read_bytes(),original)
        resolved=sites.check_ssh('research')['resolved']
        self.assertEqual((resolved['hostname'],resolved['user'],resolved['port'],resolved['proxyjump']),('compute.invalid','researcher','2201','research-jump'))
        self.assertEqual(sites.check_ssh('research-jump')['resolved']['port'],'2222')
        self.assertEqual(sites.check_ssh('original')['resolved']['hostname'],'old.invalid')
        with self.assertRaises(ValueError):wizard.save_config({**data,'target':self.jump})

    def test_password_not_accepted_and_input_cannot_change_config_shape(self):
        for value in ({'password':'do not record'},{'jump':{'host':'ok\nHost injected','port':'22','user':'x'}},{'alias':'-bad'}):
            with self.assertRaises(ValueError):wizard.profile({'alias':'new','target':self.target,**value})
        wizard.save_config({'alias':'new','target':self.target})
        self.assertNotIn('ProxyJump',(self.home/'.ssh/config').read_text())

    def test_fresh_verification_checks_both_hops_and_no_python_is_still_connected(self):
        wizard.save_config({'target':self.target,'alias':'research','jump':self.jump})
        def verify(argv,**kwargs):
            import subprocess
            config=argv[argv.index('-F')+1]
            for host in ('research','research-jump'):
                resolved=subprocess.check_output(['ssh','-G','-F',config,host],text=True,stderr=subprocess.DEVNULL)
                self.assertRegex(resolved,r'(?m)^batchmode (yes|true)$')
                self.assertRegex(resolved,r'(?m)^controlmaster (no|false)$')
                self.assertNotRegex(resolved,r'(?m)^controlpath (?!none$)')
            self.assertIn('FPILOT_CONNECTION_OK',argv[-1])
            return {'exit_code':0,'stdout':'FPILOT_SSH_OK\nFPILOT_CONNECTION_OK\n','stderr':''}
        with patch('backend.remote_transport.legacy',side_effect=verify) as call:
            result=sites.test_connection('research',fresh=True)
            self.assertTrue(result['connected']);self.assertIsNone(result['python'])
            call.assert_called_once()

    def test_no_keys_once_and_repeat_without_second_password_prompt(self):
        import os, subprocess
        from contextlib import redirect_stdout
        from io import StringIO
        data={'alias':'research','target':self.target}
        statuses=[]
        with patch.dict(os.environ,FPILOT_REMOTE_DISABLED='0'),patch('builtins.input',return_value='1'),\
             patch.object(wizard,'_authorize') as install,patch.object(wizard,'_verified',return_value=True),\
             redirect_stdout(StringIO()):
            wizard.interactive(data,lambda stage,note:statuses.append(stage))
            path=self.home/'.ssh/id_ed25519_fpilot_research'
            self.assertEqual(statuses,['confirm','key','login'])
            material=path.read_bytes()
            public=subprocess.check_output(['ssh-keygen','-y','-P','','-f',str(path)],text=True)
            self.assertEqual(install.call_args.args[1].split()[:2],public.split()[:2])
            wizard.interactive(data,lambda *_:None)
            self.assertEqual(path.read_bytes(),material)
            install.assert_called_once()

    def test_public_key_append_only_and_idempotent_in_fake_remote_home(self):
        import os,subprocess
        if os.name=='nt':self.skipTest('remote sh script')
        directory=self.home/'remote'
        (directory/'.ssh').mkdir(parents=True)
        dest=directory/'.ssh/authorized_keys'
        dest.write_text('original entry\n')
        public='ssh-ed25519 '+'A'*68+' fpilot-research'
        with patch.object(wizard.subprocess,'run') as call:
            wizard._authorize('research',public)
        argv=call.call_args.args[0]
        self.assertIn('StrictHostKeyChecking=ask',argv)
        self.assertNotIn('input',call.call_args.kwargs)
        for _ in range(2):
            subprocess.run(['sh','-c',argv[-1]],env={**os.environ,'HOME':str(directory)},check=True)
        self.assertTrue(dest.read_text().startswith('original entry\n'))
        self.assertEqual(dest.read_text().count(public),1)

    def test_existing_alias_resumable_and_cancellation_has_no_side_effects(self):
        import os
        data={'alias':'research','target':self.target}
        with patch.dict(os.environ,FPILOT_REMOTE_DISABLED='0'),patch('builtins.print'),patch('builtins.input',return_value=''):
            with self.assertRaises(KeyboardInterrupt):wizard.interactive(data,lambda *_:None)
            self.assertFalse((self.home/'.ssh').exists())
        root=self.home/'.ssh';root.mkdir()
        config=root/'config'
        original='Host research\n HostName test.invalid\n User lab\n Port 2212\n'
        config.write_text(original)
        with patch.dict(os.environ,FPILOT_REMOTE_DISABLED='0'),patch('builtins.print'),patch('builtins.input',return_value='1'),\
             patch.object(wizard,'_authorize') as install,patch.object(wizard,'_verified',return_value=False):
            for _ in range(2):wizard.interactive({'setup':'research'},lambda *_:None)
            self.assertEqual(install.call_count,2)
        self.assertTrue(config.read_text().endswith(original))
        self.assertEqual(config.read_text().count('IdentityFile'),1)
        self.assertEqual(sites.check_ssh('research')['resolved']['port'],'2212')

    def test_diagnoses_hide_escaped_bytes_and_distinguish_fingerprint_changes(self):
        for sample,expected in [('Permission denied','免交互'),('Host key verification failed','指纹'),
                ('REMOTE HOST IDENTIFICATION HAS CHANGED! Host key verification failed','已变化'),
                ('Connection refused','端口'),('Connection timed out','校园网'),('','SSH')]:
            message=sites.ssh_failure(sample+r' \345\257\206\351\222\245')
            self.assertIn(expected,message)
            self.assertNotIn('\\',message)

    def test_launcher_reports_only_stages_and_disabled_mode_cannot_launch(self):
        import os
        payload={'alias':'research','target':self.target}
        with patch.dict(os.environ,FPILOT_REMOTE_DISABLED='1'),patch.object(wizard,'_launch') as launch:
            with self.assertRaises(ValueError):wizard.native_command(payload)
            launch.assert_not_called()
        with patch.dict(os.environ,FPILOT_REMOTE_DISABLED='0'),patch.object(wizard,'_launch') as launch:
            with self.assertRaises(ValueError):wizard.native_command({**payload,'password':'forbidden'})
            launch.assert_not_called()
            result=wizard.native_command(payload)
            token=result['session']
            self.addCleanup(lambda: wizard._sessions.pop(token)[1].cleanup())
            directory=launch.call_args.args[0]
            self.assertEqual(wizard.progress(token)['state'],'opening')
            with patch.object(wizard,'interactive',side_effect=EOFError),patch('builtins.print'),patch('builtins.input',return_value=''):
                wizard.main(directory)
            self.assertEqual(wizard.progress(token)['state'],'cancelled')
            self.assertEqual(set(wizard.progress(token)),{'state','message'})
            with self.assertRaises(ValueError):wizard.progress('../invalid')

    def test_macos_launcher_uses_local_script_without_escaped_address_payload(self):
        import os
        if os.name=='nt':self.skipTest('macOS launcher')
        with patch.object(wizard.sys,'platform','darwin'),patch.object(wizard.subprocess,'run') as run:
            wizard._launch(self.home)
        script=Path(run.call_args.args[0][-1])
        self.assertIn('com.apple.Terminal',run.call_args.args[0])
        self.assertEqual(script.stat().st_mode & 0o777,0o700)
        self.assertNotIn('target',script.read_text())
        self.assertIn('ssh_onboarding.py',script.read_text())

    def test_installed_windows_launcher_uses_console_interpreter(self):
        with patch.object(wizard.sys,'executable',str(self.home/'pythonw.exe')):
            self.assertEqual(wizard._console_python(),self.home/'python.exe')

    def test_portal_does_not_install_and_agent_failure_does_not_continue(self):
        import os
        payload={'alias':'research','target':self.target}
        with patch.dict(os.environ,FPILOT_REMOTE_DISABLED='0'),patch('builtins.print'),\
             patch.object(wizard,'_authorize') as install,patch.object(wizard,'_key',return_value=(self.home/'test','public')),\
             patch.object(wizard.subprocess,'run') as run:
            with patch('builtins.input',side_effect=['3','y']):
                wizard.interactive(payload,lambda *_:None)
            self.assertEqual(run.call_args.args[0][-1],'true')
            with patch('builtins.input',return_value='2'),patch.object(wizard.shutil,'which',return_value=None):
                with self.assertRaisesRegex(ValueError,'ssh-agent'):wizard.interactive(payload,lambda *_:None)
            install.assert_not_called()

    def test_incomplete_key_not_overwritten(self):
        root=self.home/'.ssh';root.mkdir()
        pub=root/'id_ed25519_fpilot_research.pub'
        pub.write_text('original')
        with self.assertRaisesRegex(ValueError,'不完整'):wizard._key('research',False)
        self.assertEqual(pub.read_text(),'original')
        self.assertFalse(pub.with_suffix('').exists())
