"""Persistent-session, cache, transfer, and dispatch boundary regression tests."""
from contextlib import closing
import importlib.util,json,os,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from backend import remote_transport as transport,remote_cache,remote_energy,interactive_plots,fast_dispatch,servers,execution,recycle


class SessionTests(unittest.TestCase):
    def setUp(self):
        from backend import remote_health
        self.offline=patch.dict(os.environ,{'FPILOT_REMOTE_DISABLED':'0'});self.offline.start()
        self.temp=tempfile.TemporaryDirectory()
        self.health=patch.object(remote_health,'ROOT',Path(self.temp.name));self.health.start()
    def tearDown(self):
        transport.close_all();self.health.stop();self.temp.cleanup();self.offline.stop()
    def local_worker(self):
        original=subprocess.Popen
        source=Path(transport.__file__).with_name('remote_worker.py')
        return patch.object(transport.subprocess,'Popen',side_effect=lambda argv,**kw:original([sys.executable,'-u',str(source)],**kw))
    def test_persistent_session_batches_and_isolates_command_environment(self):
        with self.local_worker(),patch.object(transport,'_interpreter',return_value=sys.executable),transport.operation('test') as scope:
            rows=transport.parallel([lambda:transport.run('test','printf one'),lambda:transport.run('test','printf two')])
            self.assertEqual([r['stdout'] for r in rows],['one','two'])
            self.assertEqual(sum(r['timing']['ssh_requests'] for r in rows),1)
            self.assertEqual(rows[0]['timing']['batch_size'],2)
            process=next(iter(transport.SESSIONS.values())).process.pid
            transport.run('test','cd /private/tmp; export FPILOT_TEST_VALUE=changed; printf changed')
            result=transport.run('test','printf "%s" "${FPILOT_TEST_VALUE:-empty}"')
            self.assertEqual(result['stdout'],'empty')
            self.assertEqual(next(iter(transport.SESSIONS.values())).process.pid,process)
            memo=transport.run('test','printf one')
            self.assertEqual(memo['timing']['ssh_requests'],0)
            self.assertTrue(memo['timing']['cache_hit'])
    def test_neither_dispatch_nor_readonly_failure_is_replayed_immediately(self):
        for mutating,expected in ((True,1),(False,1)):
            transport.close_all()
            from backend import remote_health
            (remote_health.root()/'connection-health.json').unlink(missing_ok=True)
            with patch.object(transport.Session,'_request',side_effect=ConnectionError('offline')) as request:
                result=transport.run('test','qsub task' if mutating else 'stat file',mutating=mutating)
                self.assertIsNone(result['exit_code']);self.assertEqual(request.call_count,expected)
    def test_remote_timeout_has_no_automatic_dispatch_replay(self):
        with self.local_worker(),patch.object(transport,'_interpreter',return_value=sys.executable):
            result=transport.run('test','sleep 1',timeout=.05,mutating=True)
            self.assertIsNone(result['exit_code']);self.assertIn('do not replay',result['stderr'])

    def test_startup_failure_proves_not_sent_but_failed_write_is_uncertain(self):
        with patch.object(transport.Session,'_start',side_effect=ConnectionError('offline')) as start:
            result=transport.run('test','qsub task',mutating=True)
            self.assertEqual(result['transport_state'],'NOT_SENT')
            self.assertEqual(start.call_count,1)
        transport.close_all()
        from backend import remote_health
        (remote_health.root()/'connection-health.json').unlink(missing_ok=True)
        def write_failure(session):
            from unittest.mock import Mock
            session.process=Mock()
            session.process.stdin.write.side_effect=BrokenPipeError('write failed')
            session.process.poll.return_value=0
            return 0
        with patch.object(transport.Session,'_start',write_failure):
            result=transport.run('test','qsub task',mutating=True)
            self.assertEqual(result['transport_state'],'UNCERTAIN')

    def test_lost_result_is_uncertain_after_command_was_sent(self):
        original=transport.Session._line
        def lose_result(session,deadline):
            if session.buffer or session.process is not None and getattr(session,'ready_for_test',False):
                raise ConnectionError('result lost')
            result=original(session,deadline)
            session.ready_for_test=True
            return result
        with self.local_worker(),patch.object(transport,'_interpreter',return_value=sys.executable),patch.object(transport.Session,'_line',lose_result):
            result=transport.run('test','printf submitted',mutating=True)
            self.assertEqual(result['transport_state'],'UNCERTAIN')


class CacheTests(unittest.TestCase):
    def test_cache_survives_reload_expiry_and_clear_retains_research_files(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(remote_cache,'ROOT',Path(tmp)):
            raw=Path(tmp)/'research';raw.write_text('original')
            remote_cache.write('test',{'source':'one'},{'value':2})
            self.assertEqual(remote_cache.read('test',{'source':'one'})['value'],2)
            self.assertIsNone(remote_cache.read('test',{'source':'two'}))
            self.assertIsNone(remote_cache.read('test',{'source':'one'},max_age=-1))
            remote_cache.clear();self.assertEqual(raw.read_text(),'original')
    def test_recycled_energy_source_cannot_be_used_from_cache(self):
        record={'id':'one','config':{'alias':'test'}}
        with patch.object(recycle,'assert_available',side_effect=ValueError('recycled')),patch.object(remote_energy.execution,'ssh') as ssh:
            with self.assertRaisesRegex(ValueError,'recycled'):remote_energy.reference(record)
            ssh.assert_not_called()


class TransferTests(unittest.TestCase):
    def test_reader_refuses_large_file_directory_and_symlink_before_reading(self):
        path=Path(__file__).parents[1]/'resources/preflight/safe_pull_from_cluster.py'
        spec=importlib.util.spec_from_file_location('safe_pull_test',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);file=folder/'large';file.write_bytes(b'a'*(10485760+1));link=folder/'link';link.symlink_to(file)
            for target in (file,folder,link):
                result=subprocess.run([sys.executable,'-c',module.SMALL_READER,json.dumps([{'remote_path':str(target)}])],capture_output=True)
                self.assertNotEqual(result.returncode,0);self.assertNotIn(b'FPILOT_SAFE_FILE=',result.stdout)
            small=folder/'small';small.write_text('test')
            result=subprocess.run([sys.executable,'-c',module.SMALL_READER,json.dumps([{'remote_path':str(folder/'missing'),'fallback_path':str(small)}])],capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr);self.assertIn(b'"bytes": 4',result.stdout)


class DispatchGuardTests(unittest.TestCase):
    def test_project_parent_reuse_preserves_legacy_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            project=Path(tmp)/'project';metadata=project/'.fpilot/project.json'
            metadata.parent.mkdir(parents=True)
            record={'config':{'alias':'test'},'remote_project_path_absolute':str(project),
                    'project_id':'imported','project_slug':'project'}
            for raw in (json.dumps({'schema':'fpilot.remote-project.v1','project_id':'original','project_slug':'project'},indent=2)+'\n',
                        r'{\"schema\":\"fpilot.remote-project.v1\",\"project_id\":\"old\"}',
                        'invalid JSON'):
                with self.subTest(raw=raw):
                    metadata.write_text(raw)
                    with patch.object(transport,'_interpreter',return_value=sys.executable):
                        command='set -e\n'+execution.project_directory_guard(record)+'printf FPILOT_MUTATION\n'
                    result=subprocess.run(['bash','-c',command],capture_output=True)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertIn(b'FPILOT_MUTATION',result.stdout)
                    self.assertEqual(metadata.read_text(),raw)
            metadata.unlink()
            with patch.object(transport,'_interpreter',return_value=sys.executable):
                command='set -e\n'+execution.project_directory_guard(record)+'printf FPILOT_MUTATION\n'
            result=subprocess.run(['bash','-c',command],capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertNotIn(b'FPILOT_PROJECT_CONFLICT=1',result.stdout)
            self.assertFalse(metadata.exists())

    def test_project_parent_is_created_but_file_in_its_place_stops_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            project=Path(tmp)/'parent with space'/'project'
            record={'remote_project_path_absolute':str(project)}
            command='set -e\n'+execution.project_directory_guard(record)+'printf FPILOT_MUTATION\n'
            result=subprocess.run(['bash','-c',command],capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue(project.is_dir())
            project.rmdir();project.write_text('original')
            result=subprocess.run(['bash','-c',command],capture_output=True)
            self.assertNotEqual(result.returncode,0)
            self.assertNotIn(b'FPILOT_MUTATION',result.stdout)
            self.assertEqual(project.read_text(),'original')

    def test_project_conflict_is_terminal_before_submission_but_capacity_wait_is_not(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(execution,'ROOT',Path(tmp)),patch.object(execution,'save') as save:
            with closing(execution.db()) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS branch_hosts(project_id,scope,alias,state,attempt_id)')
                db.execute("INSERT INTO branch_hosts VALUES('p','n','test','RESERVED','attempt')")
            for conflict,state in ((False,'PREPARED'),(True,'FAILED')):
                with self.subTest(conflict=conflict):
                    record={'id':'attempt'}
                    receipt={'exit_code':1,'stdout':('FPILOT_PROJECT_CONFLICT=1\n' if conflict else '')+'FPILOT_NOT_DISPATCHED=0\n','stderr':'project conflict' if conflict else 'busy'}
                    self.assertTrue(fast_dispatch.known_not_submitted(record,receipt))
                    self.assertEqual(record['state'],state)
                    self.assertTrue(record['not_dispatched']);self.assertIsNone(record['job_id'])
                    self.assertIn(receipt['stderr'],record['note'])
            with closing(execution.db()) as db, db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM branch_hosts WHERE state='RESERVED'").fetchone()[0],0)
            self.assertEqual(save.call_count,2)

    def test_capacity_guard_blocks_busy_and_changed_cores_before_mutation(self):
        profile={'ppn':48};config={'alias':'jutai-1','scheduler':'pbs','queue':'batch','walltime':'01:00:00','runtime_source':'script','program':'vasp_std','vasp_executable':'vasp_std'}
        record={'config':config,'node':'node01','cores':None,'reason':'','profile':profile}
        original=servers.availability_command
        for status,free,cores,okay in (('FULLY_IDLE',48,None,True),('BUSY',0,None,False),('SUSPECT_LOAD',0,None,False),('DOWN',0,None,False),('FULLY_IDLE',24,None,False),('FULLY_IDLE',112,48,True),('FULLY_IDLE',112,None,False)):
            record['cores']=cores
            capacity=f'===== jutai-1 =====\nSCHEDULER=PBS/Torque\nNODE=node01 STATUS={status} CPUS_FREE={free} CPUS_TOTAL={max(48,free)}\n'
            with tempfile.TemporaryDirectory() as tmp:
                bin=Path(tmp);qstat=bin/'qstat';qstat.write_text('#!/bin/sh\nprintf "Queue: batch\\n enabled = True\\n started = True\\n resources_max.walltime = 24:00:00\\n"\n');qstat.chmod(0o700)
                command='printf '+__import__('shlex').quote(capacity)+'\n'
                with patch.object(servers,'availability_command',return_value=command),patch.object(transport,'_interpreter',return_value=sys.executable):
                    body=fast_dispatch.prefix(record)+'printf FPILOT_MUTATION\n'
                result=subprocess.run(['bash','-c',body],capture_output=True,env={**os.environ,'PATH':str(bin)+os.pathsep+os.environ['PATH']})
                self.assertEqual(result.returncode==0,okay,result.stderr)
                self.assertEqual(b'FPILOT_MUTATION' in result.stdout,okay)
                if not okay:self.assertIn(b'FPILOT_NOT_DISPATCHED=0',result.stdout)
                if status in ('BUSY','SUSPECT_LOAD'):
                    self.assertIn(b'FPILOT_CAPACITY_WAIT=1',result.stdout)
                    self.assertNotIn(b'Traceback',result.stderr)
                if status=='DOWN':self.assertIn(b'FPILOT_RESOURCE_BLOCKED=1',result.stdout)

    def test_connection_wait_requires_positive_not_sent_receipt(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(execution,'ROOT',Path(tmp)),patch.object(execution,'save'):
            with closing(execution.db()) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS branch_hosts(project_id,scope,alias,state,attempt_id)')
            for transport_state,known in (('NOT_SENT',True),('UNCERTAIN',False),(None,False)):
                record={'id':'a'}
                receipt={'exit_code':None,'stdout':'','stderr':'offline','transport_state':transport_state}
                self.assertEqual(fast_dispatch.known_not_submitted(record,receipt),known)
                if known:
                    self.assertEqual(record['state'],'PREPARED')
                    self.assertEqual(record['waiting_kind'],'CONNECTION')


if __name__=='__main__':unittest.main()


class SingleDispatchTests(unittest.TestCase):
    def test_new_prepared_attempt_uses_one_remote_call_and_duplicate_click_is_local(self):
        from backend import branch_bindings
        import copy,hashlib
        with tempfile.TemporaryDirectory() as tmp,patch.object(execution,'ROOT',Path(tmp)):
            config=copy.deepcopy(servers.DEFAULT);config['remote_workspace_root']='$HOME/230269265lht'
            key='a'*32;path='/home/u/230269265lht/material-projects/p/flows/main/stages/01-scf/attempts/new-a'
            record={'id':key,'state':'PREPARED','bundle_id':'b'*64,'config':config,'profile':servers.profile(config,'node01',48),
                'node':'node01','cores':None,'reason':'','probe_id':'p'*64,'dispatch_protocol':'fpilot.batch-dispatch.v1',
                'project_id':'p','node_id':'n','project_slug':'p','branch_scopes':['n'],'execution_scope':'n','script':'#!/bin/bash\necho test\n',
                'script_sha256':hashlib.sha256(b'#!/bin/bash\necho test\n').hexdigest(),'source_file_plan':{},
                'path_schema':'fpilot.remote-attempt-path','remote_workspace_root':'$HOME/230269265lht',
                'remote_workspace_root_abs':'/home/u/230269265lht','remote_path_absolute':path,
                'remote_relative_path':'material-projects/p/flows/main/stages/01-scf/attempts/new-a',
                'remote_project_path_absolute':'/home/u/230269265lht/material-projects/p','input_audit':{}}
            with closing(execution.db()) as db, db:db.execute('INSERT INTO attempts VALUES(?,?,?)',(key,'PREPARED',json.dumps(record)))
            files={n:b'test\n' for n in ('INCAR','POSCAR','KPOINTS','POTCAR')}
            waiting={'exit_code':75,'stdout':'FPILOT_CAPACITY_WAIT=1\nFPILOT_NOT_DISPATCHED=0\n','stderr':'busy'}
            offline={'exit_code':None,'stdout':'','stderr':'offline','transport_state':'NOT_SENT'}
            receipt={'exit_code':0,'stdout':'FPILOT_JOB_ID=123.mock\n','stderr':''}
            with patch.object(execution,'bundle',return_value=({'stage':'scf'},files)),patch.object(execution,'ssh',side_effect=[waiting,offline,receipt]) as ssh,patch.object(execution,'start_watcher'),patch.object(servers,'capacity_probe') as probe:
                with patch.object(execution,'source_file_plan',return_value={'changed':True}):
                    with self.assertRaisesRegex(ValueError,'策略与准备时不同'):execution.submit(key)
                self.assertEqual(execution.get(key)['state'],'PREPARED')
                self.assertEqual(branch_bindings.inspect('p',['n'])['state'],'UNBOUND')
                ssh.assert_not_called()
                wait=execution.submit(key);self.assertEqual(wait['state'],'PREPARED');self.assertEqual(wait['waiting_kind'],'CAPACITY')
                wait=execution.submit(key);self.assertEqual(wait['state'],'PREPARED');self.assertEqual(wait['waiting_kind'],'CONNECTION')
                def sent(*args,**kwargs):
                    pending=execution.get(key)
                    self.assertNotIn('not_dispatched',pending);self.assertNotIn('note',pending)
                    return receipt
                ssh.side_effect=sent
                result=execution.submit(key);self.assertEqual(result['state'],'SUBMITTED');self.assertEqual(ssh.call_count,3);probe.assert_not_called()
                self.assertIn('FPILOT_QUEUE_BEGIN',ssh.call_args.args[1]);self.assertIn('fpilot_submitting=1',ssh.call_args.args[1])
                execution.submit(key);self.assertEqual(ssh.call_count,3)
                self.assertEqual(branch_bindings.inspect('p',['n'])['state'],'BOUND')


class RemoteTimeoutDrainTests(unittest.TestCase):
    def test_kernel_io_child_cannot_hold_session_receipt_forever(self):
        from backend import remote_worker
        from unittest.mock import Mock
        process=Mock(pid=123)
        process.stdout.fileno.return_value=10;process.stderr.fileno.return_value=11
        process.wait.side_effect=subprocess.TimeoutExpired('command',1)
        partial=b'FPILOT_SUBMIT_PHASE=DIRECTORY\n'
        seen=set()
        def read(fd,size):
            if fd==10 and fd not in seen:seen.add(fd);return partial
            return b''
        with patch.object(remote_worker.subprocess,'Popen',return_value=process),patch.object(remote_worker.os,'read',side_effect=read),patch.object(remote_worker.os,'killpg') as kill:
            receipt=remote_worker.execute({'command':'mkdir example','timeout':1})
        import base64
        self.assertIsNone(receipt['exit_code'])
        self.assertIn('DIRECTORY',base64.b64decode(receipt['stdout']).decode())
        self.assertIn('do not replay',base64.b64decode(receipt['stderr']).decode())
        self.assertEqual([call.kwargs['timeout'] for call in process.wait.call_args_list],[1,2])
        kill.assert_called_once()
        process.communicate.assert_not_called()
        process.stdout.close.assert_called_once()
