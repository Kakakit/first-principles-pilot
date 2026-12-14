"""User-requested downloads into a machine-local directory, separate from input caches."""
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path, PurePosixPath

from . import workbench_settings


def validate_directory(value):
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise ValueError('请选择本机下载文件夹')
    path = Path(value).expanduser()
    if not path.is_absolute() or not path.is_dir() or not os.access(path, os.W_OK | os.X_OK):
        raise ValueError('请选择存在且可写的本机文件夹')
    return str(path.resolve())


def directory():
    return workbench_settings.read().get('download_directory') or str(Path.home() / 'Downloads')


def pick_directory():
    if sys.platform == 'darwin':
        args = ['osascript', '-e', 'try', '-e', 'activate', '-e',
                'return POSIX path of (choose folder with prompt "选择工作台下载目录")',
                '-e', 'on error number -128', '-e', 'return ""', '-e', 'end try']
    elif os.name == 'nt':
        args = ['powershell.exe', '-NoProfile', '-STA', '-Command',
                'Add-Type -AssemblyName System.Windows.Forms; '
                '[Console]::OutputEncoding=[Text.Encoding]::UTF8; '
                '$f=New-Object System.Windows.Forms.FolderBrowserDialog; '
                'if($f.ShowDialog() -eq "OK"){$f.SelectedPath}']
    elif shutil.which('zenity'):
        args = ['zenity','--file-selection','--directory','--title=选择工作台下载目录']
    else:
        raise ValueError('当前系统没有可用的文件夹选择器，请输入绝对路径')
    try:
        result = subprocess.run(args, capture_output=True, encoding='utf-8', timeout=120)
    except subprocess.TimeoutExpired:
        raise ValueError('选择文件夹超时，可重新选择或输入绝对路径')
    if result.returncode:
        if args[0] == 'zenity' and result.returncode == 1:
            return None
        raise ValueError('未能打开文件夹选择器，请输入本机绝对路径')
    selected = result.stdout.rstrip('\r\n')
    return validate_directory(selected) if selected else None


def enqueue(project_id, kind, producer_id, files, expected_directory):
    """Resolve one catalog snapshot. The worker pins exact source stamps before copying."""
    from . import artifact_refs, file_transfers as transfers, site_registration
    if not isinstance(files, list) or not files:
        raise ValueError('请勾选要下载的文件')
    target = directory()
    if target != expected_directory:
        raise ValueError('全局下载目录已更改，请确认新目录后重新下载')
    if target == str(Path.home() / 'Downloads'):
        Path(target).mkdir(exist_ok=True)
    target = validate_directory(target)
    items = artifact_refs.catalog(project_id, kind, producer_id)['items']
    catalog = {item['reference']['artifact_id']:item for item in items}
    selected = {}
    connections = {}
    for file in files:
        name = file.get('path') if isinstance(file, dict) else None
        item = catalog.get(name) if isinstance(name, str) else None
        if not item or any(file.get(k) != item['reference']['version'].get(k) for k in ('size_bytes','modified_at')):
            raise ValueError('来源文件已变化或不可用，请刷新文件列表后重新选择')
        ref = item['reference']
        location = next((loc for loc in item['locations'] if loc['kind']=='local'), item['locations'][0])
        source = {**location, 'size_bytes':ref['version']['size_bytes']}
        if source['kind']=='remote':
            alias = source['alias']
            if alias not in connections:
                connections[alias] = site_registration.connection_identity(alias)
            source['connection'] = connections[alias]
        selected[name] = dict(project_id=project_id, producer_kind=kind, producer_id=producer_id,
                              name=name, reference=ref, origin_kind=item['origin_kind'], source=source,
                              download_dir=target, stamp_pending=True, state='PENDING', background=True,
                              bytes_transferred=0)
    ids = []
    with transfers._db() as db:
        db.execute('BEGIN IMMEDIATE')
        existing = (json.loads(raw) for raw, in db.execute('SELECT body FROM jobs'))
        recent = {r['name']:r for r in sorted(existing, key=lambda item:item['created_at']) if r.get('download_dir') == target
                  and r['project_id']==project_id and r['producer_kind']==kind
                  and r['producer_id']==producer_id}
        for name,row in selected.items():
            previous = recent.get(name)
            if previous and previous['reference']==row['reference'] and previous['state']!='COMPLETED':
                # Batch selection also resumes a paused download with its original pinned version.
                if previous['state'] in ('CANCELLED','FAILED'):
                    previous.update(state='PENDING',error=None)
                    db.execute('UPDATE jobs SET body=? WHERE id=?',(json.dumps(previous),previous['id']))
                ids.append(previous['id'])
                continue
            key = secrets.token_hex(32)
            row.update(id=key, created_at=time.time())
            db.execute('INSERT INTO jobs VALUES (?,?)', (key,json.dumps(row)))
            ids.append(key)
    transfers._event.set()
    return {'jobs':ids,'directory':target}


def check_version(source, expected, origin_kind):
    if expected.get('size_bytes') is not None and expected['size_bytes'] != source['size_bytes']:
        raise ValueError('来源大小已变化，请刷新文件清单再选择')
    if source['kind']=='local' and origin_kind=='remote':
        return
    if expected.get('mtime_ns') is not None and expected['mtime_ns'] != source['mtime_ns']:
        raise ValueError('来源修改时间已变化，请刷新文件清单再选择')
    if expected.get('modified_at') and source['kind']=='remote':
        if int(datetime.fromisoformat(expected['modified_at']).timestamp()) != source['mtime_ns']//10**9:
            raise ValueError('来源修改时间已变化，请刷新文件清单再选择')


def staging(row):
    return Path(row['download_dir']) / ('.fpilot-' + row['id'])


def prepare(row):
    folder = staging(row)
    if validate_directory(row['download_dir']) != row['download_dir']:
        raise ValueError('下载目录已变化，请重新选择')
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or any((folder/n).is_symlink() for n in ('payload.part','transport.log')):
        raise ValueError('临时下载目录已变化，请重新下载')
    return folder / 'payload.part'


def publish(row, part):
    """Publish a complete file without replacing an existing file, even on a name race."""
    name = PurePosixPath(row['name']).name
    if not name or name in ('.','..') or '/' in name or '\\' in name or (os.name=='nt' and ':' in name):
        raise ValueError('文件名不能在本机使用')
    target = Path(row['download_dir']) / name
    for index in range(10000):
        path = target if not index else target.with_name(f'{target.stem} ({index}){target.suffix}')
        try:
            os.link(part, path)
        except FileExistsError:
            continue
        row['output_path'] = str(path)
        try:
            part.unlink()
            (part.parent / 'transport.log').unlink(missing_ok=True)
            part.parent.rmdir()
        except OSError:
            pass  # Publication succeeded. A cleanup error must not cause a second download.
        return
    raise ValueError('同名文件过多，请更换下载目录')
