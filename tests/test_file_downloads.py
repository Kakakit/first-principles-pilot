import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import nullcontext
from datetime import datetime, timezone
from fastapi import Request
from backend import file_downloads as downloads, file_transfers as transfers, workbench_settings, execution
from backend.file_transfer_api import download_files


class FileDownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for module in (workbench_settings,execution):
            self.mock(patch.object(module, 'ROOT', self.root))
        transfers._stop.clear()
        self.dest = self.root/'下载 目录'
        self.dest.mkdir()
        self.source = self.root / 'remote'
        self.source.mkdir()
        workbench_settings.save({'download_directory':str(self.dest)})
        self.items = []
        self.files = []
        self.mock(patch('backend.artifact_refs.catalog',return_value={'items':self.items}))
        self.mock(patch('backend.recycle.inactive',return_value=False))
        self.mock(patch('backend.file_lifecycle.remote_is_cleaned',return_value=False))

    def mock(self, manager):
        result = manager.start()
        self.addCleanup(manager.stop)
        return result

    def add(self,name,data):
        source = self.source/name
        source.parent.mkdir(exist_ok=True,parents=True)
        source.write_bytes(data)
        version = {'size_bytes':len(data),'mtime_ns':source.stat().st_mtime_ns,
                   'modified_at':datetime.fromtimestamp(source.stat().st_mtime,timezone.utc).isoformat()}
        self.items.append({'origin_kind':'local','locations':[{'kind':'local','path':str(source)}],
                           'reference':{'artifact_id':name,'version':version}})
        self.files.append(dict(path=name,size_bytes=len(data),modified_at=version['modified_at']))
        return source

    def queue(self):
        req = Request({'type':'http','method':'POST','path':'/','headers':[], 'scheme':'http',
                       'server':('127.0.0.1',8000),'client':('127.0.0.1',5000),'query_string':b''})
        return download_files(req,dict(project_id='project',producer_kind='attempt',producer_id='a',
                                      files=self.files,directory=str(self.dest)))['jobs']

    def test_batch_one_click_no_extension_and_never_overwrite(self):
        self.add('CHGCAR',b'plain text\n')
        self.add('other/CHGCAR',b'different\n')
        self.add('file.xml',b'original')
        (self.dest/'file.xml').write_text('keep')
        keys=self.queue()
        self.assertEqual(self.queue(),keys)
        for key in keys:
            job=transfers.run(key)
            self.assertEqual(job['state'],'COMPLETED',job.get('error'))
            self.assertIsNone(job['download_url'])
            self.assertTrue(Path(job['output_path']).is_file())
        self.assertEqual({p.name:p.read_bytes() for p in self.dest.iterdir()},
                         {'CHGCAR':b'plain text\n','CHGCAR (1)':b'different\n',
                          'file.xml':b'keep','file (1).xml':b'original'})

    def test_destination_is_global_but_does_not_redirect_pending_downloads(self):
        self.add('WAVECAR',b'abc')
        key=self.queue()[0]
        other=self.root/'other'
        other.mkdir()
        workbench_settings.save({'history_limit':10})
        self.assertEqual(downloads.directory(),str(self.dest))
        workbench_settings.save({'download_directory':str(other)})
        self.assertEqual(workbench_settings.read()['history_limit'],10)
        with self.assertRaisesRegex(ValueError,'目录已更改'):
            downloads.enqueue('project','attempt','a',self.files,str(self.dest))
        self.assertEqual(transfers.run(key)['output_path'],str(self.dest/'WAVECAR'))
        self.assertEqual(list(other.iterdir()),[])

    def test_rejects_stale_selection_before_enqueuing_any_file(self):
        self.add('CHGCAR',b'one')
        self.add('WAVECAR',b'two')
        self.files[1]['size_bytes']+=1
        with self.assertRaisesRegex(ValueError,'已变化'):
            downloads.enqueue('project','attempt','a',self.files,str(self.dest))
        self.assertFalse(transfers.listing('project'))

    def test_failed_download_is_retryable_with_the_pinned_version(self):
        self.add('CHGCAR',b'content')
        key=self.queue()[0]
        with patch.object(transfers,'_copy_local',side_effect=OSError('interrupted')):
            self.assertEqual(transfers.run(key)['state'],'FAILED')
        self.assertFalse((self.dest/'CHGCAR').exists())
        self.assertEqual(transfers.action(key,'retry')['state'],'PENDING')
        self.assertEqual(transfers.run(key)['state'],'COMPLETED')
        self.assertEqual((self.dest/'CHGCAR').read_bytes(),b'content')
        self.assertFalse(transfers.dependents('attempt','a'))

    def test_changed_file_is_not_published(self):
        source=self.add('CHGCAR',b'abc')
        key=self.queue()[0]
        source.write_bytes(b'changed')
        self.assertEqual(transfers.run(key)['state'],'FAILED')
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_resume_keeps_partial_private(self):
        data=b'wave'*3000000
        self.add('WAVECAR',data)
        key=self.queue()[0]
        part=downloads.prepare(transfers.get(key))
        part.write_bytes(data[:4000])
        transfers.action(key,'cancel')
        self.assertFalse((self.dest/'WAVECAR').exists())
        self.assertEqual(self.queue(),[key])
        self.assertEqual(transfers.get(key)['bytes_transferred'],4000)
        self.assertEqual(transfers.run(key)['state'],'COMPLETED')
        self.assertEqual((self.dest/'WAVECAR').read_bytes(),data)
        self.assertFalse(part.exists())

    def test_small_remote_file_uses_existing_bounded_transport(self):
        source=self.add('CONTCAR',b'content')
        self.items[0].update(origin_kind='remote',locations=[dict(kind='remote',alias='synthetic',path=str(source))])
        stamp={**transfers._stamp(source),'kind':'remote','alias':'synthetic','connection':{}}
        self.mock(patch.object(transfers.site_registration,'connection_identity',return_value={}))
        self.mock(patch.object(transfers.site_registration,'host_operation',return_value=nullcontext()))
        self.mock(patch.object(transfers,'observe',return_value=stamp))
        pull=self.mock(patch('backend.artifacts.pull',return_value=(b'content','CONTCAR')))
        with patch.dict(os.environ,{'FPILOT_REMOTE_DISABLED':'0'}):
            self.assertEqual(transfers.run(self.queue()[0])['state'],'COMPLETED')
        pull.assert_called_once_with('a','CONTCAR')
        self.assertEqual((self.dest/'CONTCAR').read_bytes(),b'content')

    @unittest.skipUnless(__import__('shutil').which('rsync') and os.name=='posix','requires local rsync')
    def test_large_remote_resume_publishes_original_name_in_chosen_directory(self):
        import sys
        ssh=self.root/'ssh'
        ssh.write_text('#!'+sys.executable+'\nimport os,sys\na=sys.argv[1:]\nwhile a and a[0]=="-o":a=a[2:]\nassert a.pop(0)=="synthetic"\nos.execv("/bin/sh",["sh","-c"," ".join(a)])\n')
        ssh.chmod(0o755)
        data=b'CHGCAR test contents\n'*600000
        source=self.add('CHGCAR',data)
        self.items[0].update(origin_kind='remote',locations=[dict(kind='remote',alias='synthetic',path=str(source))])
        stamp={**transfers._stamp(source),'kind':'remote','alias':'synthetic','connection':{}}
        self.mock(patch.object(transfers.site_registration,'connection_identity',return_value={}))
        self.mock(patch.object(transfers.site_registration,'host_operation',return_value=nullcontext()))
        self.mock(patch.object(transfers,'observe',return_value=stamp))
        key=self.queue()[0]
        part=downloads.prepare(transfers.get(key))
        part.write_bytes(data[:1234567])
        with patch.dict(os.environ,{'PATH':str(self.root)+os.pathsep+os.environ['PATH'],'FPILOT_REMOTE_DISABLED':'0'}):
            result=transfers.run(key)
        self.assertEqual(result['state'],'COMPLETED',result.get('error'))
        self.assertEqual(list(self.dest.iterdir()),[self.dest/'CHGCAR'])
        self.assertEqual((self.dest/'CHGCAR').read_bytes(),data)
        self.assertFalse((transfers._base()/key/'payload').exists())

    def test_invalid_directory_and_cancelled_picker_do_not_change_settings(self):
        with self.assertRaises(ValueError):
            workbench_settings.save({'download_directory':'relative/path'})
        with patch.object(downloads.sys,'platform','darwin'),patch.object(downloads.subprocess,'run') as run:
            run.return_value.returncode=0
            run.return_value.stdout='\n'
            self.assertIsNone(downloads.pick_directory())
            run.return_value.stdout=str(self.dest)+'/\n'
            self.assertEqual(downloads.pick_directory(),str(self.dest))
        self.assertEqual(downloads.directory(),str(self.dest))
