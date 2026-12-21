"""Interactive first connection. OpenSSH owns all password and MFA prompts."""
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import secrets
import threading
import time

# The embedded Windows interpreter may omit the application from sys.path.
if __name__=='__main__' and not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    __package__='backend'

from . import site_registration as sites
from .platform_runtime import exclusive_lock


def endpoint(data):
    if not isinstance(data, dict) or set(data) != {'host', 'user', 'port'}:
        raise ValueError('请填写地址、用户名和端口')
    host, user, port = (data[k] for k in ('host','user','port'))
    if not all(isinstance(v,str) for v in (host,user,port)):
        raise ValueError('服务器连接字段格式无效')
    if not re.fullmatch(r'[A-Za-z0-9:][A-Za-z0-9.:-]{0,252}',host) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]{0,127}',user):
        raise ValueError('地址或用户名无效')
    if not re.fullmatch(r'[0-9]{1,5}',port) or not 1 <= int(port) <= 65535:
        raise ValueError('端口须为 1–65535')
    return host,user,int(port)


def profile(data):
    if not isinstance(data,dict) or set(data)-{'target','jump','alias'}:
        raise ValueError('服务器连接字段无效')
    alias=data.get('alias','')
    if not isinstance(alias,str) or not sites.ALIAS.fullmatch(alias) or len(alias)>52:
        raise ValueError('连接名称限 1–52 位英文、数字、点、横线或下划线')
    target=endpoint(data.get('target'))
    jump=data.get('jump')
    sections=[]
    if isinstance(jump,str):
        if not sites.ALIAS.fullmatch(jump) or jump==alias or jump not in sites.ssh_aliases():
            raise ValueError('请选择已有跳板连接')
        through=jump
    elif jump is not None:
        through=alias+'-jump'
        sections.append((through,endpoint(jump)))
    else:
        through=None
    sections.append((alias,target))
    lines=[]
    for name,(host,user,port) in sections:
        lines.extend([f'Host {name}',f'    HostName {host}',f'    User {user}',f'    Port {port}',
                      f'    IdentityFile ~/.ssh/id_ed25519_fpilot_{name}', '    IdentitiesOnly yes'])
        if through and name==alias:lines.append('    ProxyJump '+through)
    return alias,sections,'\n'.join(lines)+'\n'


def save_config(data):
    alias,sections,body=profile(data)
    _prepend(alias,body,[name for name,_ in sections])
    return sections


def _prepend(alias,body,new_names):
    root=Path.home()/'.ssh'
    root.mkdir(mode=0o700,exist_ok=True)
    path=root/'config'
    marker=f'# fpilot connection {alias}\n'.encode()
    block=marker+body.encode()+b'Host *\n'
    with exclusive_lock(root/'.fpilot-config.lock') as locked:
        if not locked:raise ValueError('另一项连接配置正在保存')
        if path.is_symlink():raise ValueError('SSH 配置由符号链接管理，请在现有配置中添加别名')
        old=path.read_bytes() if path.exists() else b''
        if block in old:return
        aliases={a.lower() for a in sites.ssh_aliases()}
        if marker in old or any(name.lower() in aliases for name in new_names):
            raise ValueError('连接名称已存在，请直接使用已有连接或换一个名称')
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as f:
            tmp=Path(f.name)
            f.write(block+old)
        try:
            if old:
                with tempfile.NamedTemporaryFile(prefix='config.before-fpilot-',dir=root,delete=False) as f:f.write(old)
            if (path.read_bytes() if path.exists() else b'')!=old:raise ValueError('SSH 配置已变化，请重试')
            os.replace(tmp,path)
        finally:tmp.unlink(missing_ok=True)


def reauth_alias(data):
    if isinstance(data,dict) and set(data)=={'reauth'}:
        alias=data['reauth']
        if not isinstance(alias,str) or alias not in sites.ssh_aliases() or not sites.ALIAS.fullmatch(alias):
            raise ValueError('请选择本机已有的 SSH 别名')
        return alias
    return None


def setup_alias(data):
    if isinstance(data,dict) and set(data)=={'setup'}:
        return reauth_alias({'reauth':data['setup']})


# Temporary private handoff between the API and the native terminal. The browser
# can only read the current stage of a session started by this API process.
_sessions={}
_guard=threading.Lock()


def _expire():
    for token,(created,folder) in list(_sessions.items()):
        if time.monotonic()-created>1800:
            del _sessions[token]
            folder.cleanup()


def progress(token):
    with _guard:
        _expire()
        if token not in _sessions:
            raise ValueError('登录助手已过期。已保存的连接和密钥可继续使用，请重新验证。')
        path=Path(_sessions[token][1].name)/'status.json'
        result=json.loads(path.read_text(encoding='utf-8'))
        if result['state'] in ('ready','failed','cancelled'):
            # Retain the small final receipt for a retried GET, discard the handoff.
            for name in ('request.json','First-Principles-SSH.command'):
                (path.parent/name).unlink(missing_ok=True)
        return result


def _report(directory,state,message):
    sites.write_json(directory/'status.json',{'state':state,'message':message})


def _console_python():
    executable=Path(sys.executable)
    return executable.with_name('python.exe') if executable.name.lower()=='pythonw.exe' else executable


def _launch(directory):
    argv=[str(_console_python()),'-X','utf8','-B',str(Path(__file__).resolve()),str(directory)]
    if os.name=='nt':
        subprocess.Popen(argv,cwd=Path(__file__).resolve().parents[1],creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif sys.platform=='darwin':
        # LaunchServices opens a terminal without requiring Apple Events access.
        script=directory/'First-Principles-SSH.command'
        script.write_text('#!/bin/sh\nexec '+shlex.join(argv)+'\n',encoding='utf-8')
        script.chmod(0o700)
        subprocess.run(['/usr/bin/open','-b','com.apple.Terminal',str(script)],check=True,timeout=15,capture_output=True)
    else:
        raise ValueError('首次认证助手支持 macOS 和 Windows，其他平台请使用已有 SSH 连接')


def native_command(data):
    if os.environ.get('FPILOT_REMOTE_DISABLED')=='1':
        raise ValueError('当前工作区已禁用远端连接')
    alias=reauth_alias(data) or setup_alias(data) or profile(data)[0]
    if not shutil.which('ssh') or (not reauth_alias(data) and not shutil.which('ssh-keygen')):
        raise ValueError('缺少 OpenSSH 客户端。Windows 请在「可选功能」中安装 OpenSSH 客户端，再重启工作台。')
    token=secrets.token_hex(20)
    folder=tempfile.TemporaryDirectory(prefix='fpilot-login-')
    directory=Path(folder.name)
    try:
        sites.write_json(directory/'request.json',data)
        _report(directory,'opening','正在打开系统终端，请切换到终端窗口。')
        _launch(directory)
    except ValueError:
        folder.cleanup()
        raise
    except (OSError,subprocess.SubprocessError) as exc:
        folder.cleanup()
        raise ValueError('无法启动登录终端。请确认系统终端可用，工作台安装目录完整，然后重试。') from exc
    with _guard:
        _expire()
        _sessions[token]=(time.monotonic(),folder)
    return {'alias':alias,'session':token}


def _confirm(question):
    return input(question+' [y/N] ').strip().lower() in ('y','yes')


def _key(name,protect):
    path=Path.home()/'.ssh'/('id_ed25519_fpilot_'+name)
    pub=path.with_name(path.name+'.pub')
    if path.is_symlink() or pub.is_symlink():
        raise ValueError('专用密钥路径为符号链接。请换一个连接名称，原文件保持不变。')
    if not path.exists() and not pub.exists():
        args=['ssh-keygen','-q','-t','ed25519','-f',str(path),'-C','fpilot-'+name]
        if protect:
            print('passphrase 是保护私钥的本机口令，请在终端设置。',flush=True)
        else:
            args.extend(['-N',''])
        subprocess.run(args,check=True)
    if not path.is_file() or not pub.is_file():
        raise ValueError('专用密钥文件不完整。请换一个连接名称或恢复原密钥，不会覆盖已有文件。')
    key=pub.read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/=]{48,128}(?: [^\r\n]*)?',key):
        raise ValueError('专用公钥格式无效，请核对 .pub 文件。')
    return path,key


def _verified(name):
    with sites.fresh_options() as options:
        result=subprocess.run(['ssh',*options,'-o','ConnectTimeout=10','-T',name,'true'],
                              stdin=subprocess.DEVNULL,capture_output=True,timeout=30)
    return result.returncode==0


def _authorize(name,key):
    # Fixed command and validated public material only. Leave stdin attached to
    # the console for OpenSSH's password or MFA prompt (including on Windows).
    install=('set -eu; umask 077; mkdir -p "$HOME/.ssh"; cd "$HOME/.ssh"; '
             'touch authorized_keys; key='+shlex.quote(key)+'; '
             'if ! grep -Fq -- '+shlex.quote(key.split()[1])+' authorized_keys; then '
             'printf "\\n%s\\n" "$key" >> authorized_keys; fi')
    subprocess.run(['ssh','-S','none','-o','ControlMaster=no','-o','ConnectTimeout=12',
                    '-o','StrictHostKeyChecking=ask','-T',name,install],check=True)


def _mode():
    print('\n请选择登录方式。只应在你信任的个人电脑上记住登录。')
    print('1 记住这台电脑 · 自动生成不另设口令的专用私钥，登录一次并登记公钥。')
    print('  请保护好本机账号和私钥文件，取得私钥的人可能以你的身份登录。')
    print('2 设置密钥口令 · 使用本机 ssh-agent 解锁，之后可能需要重新解锁。')
    print('3 学校门户登记 · 生成不另设口令的密钥，在门户自行添加公钥。')
    print('已有专用密钥将原样复用。要改变口令保护方式，请使用新的连接名称。')
    print('选 1 或 2 将在确认的账号上追加公钥至 ~/.ssh/authorized_keys。不会保存服务器密码。')
    choice=input('输入 1、2 或 3 确认保存本机 SSH 配置并继续，直接回车取消：').strip()
    if choice not in ('1','2','3'):
        raise KeyboardInterrupt
    return choice


def interactive(data,report):
    if os.environ.get('FPILOT_REMOTE_DISABLED')=='1':
        raise ValueError('当前工作区已禁用远端连接')
    existing=reauth_alias(data)
    print('First Principles Pilot · SSH 连接助手\n请向管理员核对主机指纹，匹配后才输入 yes。输入密码时屏幕不会显示字符。',flush=True)
    if existing:
        from .platform_runtime import ssh_options
        report('login','请在终端完成认证，返回后将检查当前会话。')
        subprocess.run(['ssh',*ssh_options(existing),'-o','StrictHostKeyChecking=ask',existing,'true'],check=True)
        return
    alias=setup_alias(data)
    report('confirm','请在终端核对地址。输入 1 并回车可记住这台电脑，输入 2 设置私钥口令，输入 3 通过门户登记。')
    if alias:
        resolved=sites.check_ssh(alias)['resolved']
        print(alias,'→',resolved.get('user'),resolved.get('hostname'),resolved.get('port'))
        print('将为这个别名添加专用密钥，原配置会保留。')
        mode=_mode()
        identity='~/.ssh/id_ed25519_fpilot_'+alias
        if identity not in resolved.get('identityfile','').split(';'):
            _prepend('identity '+alias,'Host '+alias+'\n    IdentityFile '+identity+'\n',[])
        sections=[(alias,None)]
    else:
        alias,sections,_=profile(data)
        if isinstance(data.get('jump'),str):print('通过已有跳板机 '+data['jump'])
        for name,(host,user,port) in sections:print(f'{name} → {user}@{host}:{port}')
        mode=_mode()
        save_config(data)
    for name,_ in sections:
        target=('计算服务器 ' if name==alias else '跳板机 ')+name
        print('\n正在配置 '+target,flush=True)
        if mode!='3' and (Path.home()/'.ssh'/('id_ed25519_fpilot_'+name)).is_file() and _verified(name):
            continue
        report('key',target+(' · 在终端设置专用密钥口令。' if mode=='2' else ' · 正在准备本机专用密钥。'))
        path,key=_key(name,mode=='2')
        if mode=='2':
            report('agent','请在终端将专用密钥载入 ssh-agent，按提示输入刚设置的本机口令。')
            if not shutil.which('ssh-add') or subprocess.run(['ssh-add',str(path)]).returncode:
                raise ValueError('未能载入密钥。请确认本机 ssh-agent 已启动并检查密钥口令，再重新验证。')
        if mode=='3':
            print('\n请复制下面整行公钥到学校门户，切勿上传私钥。\n'+key,flush=True)
            report('portal',target+' · 在学校门户登记终端显示的公钥，完成后回到终端。')
            if not _confirm('已在门户登记公钥，继续核对主机指纹并登录？'):
                raise KeyboardInterrupt
            subprocess.run(['ssh','-S','none','-o','StrictHostKeyChecking=ask','-o','ConnectTimeout=12',name,'true'],check=True)
        else:
            report('login',target+' · 请核对指纹，再在系统终端输入服务器密码或验证码。')
            print('请核对指纹，再输入 '+target+' 的服务器密码或验证码。输入时屏幕不会显示字符。',flush=True)
            try:
                _authorize(name,key)
            except subprocess.CalledProcessError:
                if name==alias:
                    raise
                report('gateway','跳板机登记失败。若它只允许转发，请在终端确认是否继续验证目标服务器。')
                if not _confirm('跳板机可能只允许转发。是否继续配置目标服务器并在最后一起验证？'):
                    raise
    print('请回到工作台查看免密验证结果。',flush=True)


def main(directory):
    def report(state,message):_report(directory,state,message)
    try:
        data=json.loads((directory/'request.json').read_text(encoding='utf-8'))
        interactive(data,report)
    except (EOFError,KeyboardInterrupt):
        report('cancelled','已取消配置。已保存的连接和密钥会保留，可继续配置。')
    except subprocess.TimeoutExpired:
        report('failed','连接超时，请检查校园网或 VPN、端口及跳板机设置。')
    except subprocess.CalledProcessError as exc:
        report('failed','专用密钥生成失败，请检查文件权限。' if exc.cmd[0]=='ssh-keygen' else
               '终端登录或公钥登记失败。请核对指纹、账号及密码。若学校禁止密码登录，请选择门户登记。')
    except (ValueError,OSError) as exc:
        report('failed',str(exc) if isinstance(exc,ValueError) and not isinstance(exc,UnicodeError) else '请检查本机 SSH 客户端和文件读写权限。')
    else:
        report('ready','终端步骤完成，正在由工作台验证连接。')
        return
    print(json.loads((directory/'status.json').read_text(encoding='utf-8'))['message'],flush=True)
    if os.name=='nt':
        try:input('按回车关闭窗口')
        except (EOFError,KeyboardInterrupt):pass


if __name__=='__main__':
    main(Path(sys.argv[1]))
