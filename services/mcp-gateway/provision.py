"""Fixed remote installer. Runs on a supported Linux VPS under administrative SSH."""
import fcntl
import grp
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import socket
import subprocess
import tempfile


class Refused(Exception):
    pass


def check(ok, message):
    if not ok:
        raise Refused(message)


def run(*args, required=True, timeout=30):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                            env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C', 'HOME': '/root',
                                 'DEBIAN_FRONTEND': 'noninteractive'})
    if required:
        check(result.returncode == 0, '固定安装步骤失败，请在 VPS 管理终端检查系统配置。')
    return result


def private_dir(folder):
    folder.mkdir(exist_ok=True, mode=0o755)
    info = folder.lstat()
    check(not folder.is_symlink() and folder.is_dir() and info.st_uid == 0 and not info.st_mode & 0o022,
          '部署目录必须由 root 独占写权限。')


def write(folder, name, data, gid=0, mode=0o644):
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        f.write(data.encode())
        os.fchown(f.fileno(), 0, gid)
        os.fchmod(f.fileno(), mode)
    os.replace(f.name, folder / name)


def validate_account(user, operator):
    name, uid, gid = user.pw_name, user.pw_uid, user.pw_gid
    check(uid >= 1000 and uid != 65534 and gid != 0, '禁止使用 root、系统账号或特权主组。')
    check(operator not in (name, str(uid)), '运行账号是 Tailscale 操作员，已拒绝部署。')
    group = grp.getgrgid(gid)
    check(group.gr_name == name and set(group.gr_mem) <= {name} and set(os.getgrouplist(name, gid)) == {gid}
          and not any(p.pw_gid == gid and p.pw_uid != uid for p in pwd.getpwall()),
          '账号存在额外用户组或共享主组，已拒绝部署。')
    if Path('/usr/bin/sudo').exists():
        probe = run('/usr/bin/sudo', '-n', '-l', '-U', name, required=False)
        check(probe.returncode == 1 and b'not allowed to run sudo' in probe.stdout + probe.stderr,
              '账号具有 sudo 授权或无法确认 sudo 权限。')
    check(not any(Path(p).exists() for p in ('/etc/doas.conf', '/usr/local/etc/doas.conf', '/usr/local/bin/sudo')),
          '检测到其他提权策略，需要人工核验。')


def check_access(name):
    code = """import os, socket, sys
if os.geteuid()==0 or set(os.getgroups())-{os.getegid()}: sys.exit(2)
if os.access('/var/lib/tailscale/tailscaled.state', os.R_OK): sys.exit(3)
s=socket.socket(socket.AF_UNIX)
s.settimeout(2)
try: s.connect('/run/tailscale/tailscaled.sock')
except PermissionError: sys.exit(0)
sys.exit(4)
"""
    check(run('runuser', '-u', name, '--', '/usr/bin/python3', '-I', '-c', code, required=False).returncode == 0,
          '账号仍可访问 Tailscale 管理接口或无法验证隔离，未发放连接配置。')
    check(run('runuser', '-u', name, '--', '/usr/bin/tailscale', 'status', '--json', required=False).returncode != 0,
          '运行账号仍可读取 Tailscale 节点信息。')


def isolate(name, existing):
    folder = Path('/run/tailscale')
    check(not folder.is_symlink() and folder.stat().st_uid == 0 and (folder/'tailscaled.sock').is_socket(),
          '无法核实 Tailscale 系统套接字。')
    if existing:
        check_access(name)
    check(b'tailscale' in run('systemctl', 'show', 'tailscaled.service', '-p', 'RuntimeDirectory', '--value').stdout.split(),
          'Tailscale 运行目录不受支持。')
    if not Path('/usr/bin/setfacl').is_file():
        run('apt-get', 'update', timeout=600)
        run('apt-get', 'install', '-y', '--no-install-recommends', 'acl', timeout=600)
    drop = Path('/etc/systemd/system/tailscaled.service.d')
    private_dir(drop)
    file = drop / ('60-private-mcp-' + name + '.conf')
    args = ['/usr/bin/setfacl', '-n', '-m', 'u:' + name + ':---', str(folder)]
    # A new extended ACL needs a mask. Never widen an existing ACL mask.
    if b'mask::' not in run('/usr/bin/getfacl', '-cp', str(folder)).stdout:
        args.remove('-n')
    unit = '[Service]\nExecStartPre=/usr/bin/setfacl -m u:' + name + ':--- /run/tailscale\n'
    check(not file.is_symlink() and (not file.exists() or file.read_text() == unit),
          '存在同名 systemd 配置，未覆盖。')
    run(*args)
    write(drop, file.name, unit)
    run('systemctl', 'daemon-reload')
    check_access(name)


def install(data):
    check(os.geteuid() == 0, '部署连接需要 root 或免交互 sudo。')
    name = data['worker']
    check(re.fullmatch('[a-z][a-z0-9_]{0,29}', name) and name not in ('root', data['admin']),
          '运行用户必须独立于管理员。')
    private = ipaddress.ip_network('100.64.0.0/10')
    check(all(ipaddress.ip_address(data[k]) in private for k in ('peer', 'host')), '仅支持 Tailscale IPv4。')
    socket.if_nametoindex('tailscale0')
    state = json.loads(run('/usr/bin/tailscale', 'status', '--json').stdout)
    check(state.get('BackendState') == 'Running' and data['peer'] in state['Self']['TailscaleIPs']
          and any(data['host'] in n.get('TailscaleIPs', []) for n in state['Peer'].values()),
          '无法确认本机与 VPS 的 Tailscale 身份。')
    prefs = json.loads(run('/usr/bin/tailscale', 'debug', 'prefs').stdout)
    check(isinstance(prefs, dict) and prefs.get('WantRunning') is True, '无法读取 Tailscale 操作员配置。')
    operator = str(prefs.get('OperatorUser') or '')
    check(operator != name, '运行账号是 Tailscale 操作员，已拒绝部署。')
    root = Path('/opt/private-mcp')
    private_dir(root)
    lock = (root / 'install.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    target = root / name
    private_dir(target)
    marker = target / 'uid'
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        user = None
    existing = user is not None
    if existing:
        validate_account(user, operator)
        check(marker.is_file() and marker.read_text() == str(user.pw_uid),
              '同名账号不是本助手创建的专用用户，请换一个新用户名。')
    else:
        home = Path('/home') / name
        check(not marker.exists() and not home.exists() and not home.is_symlink(), '已有同名数据，已停止。')
        run('useradd', '--create-home', '--home-dir', str(home), '--user-group', '--shell', '/bin/bash',
            '--password', '!', '--key', 'HOME_MODE=0700', name)
        user = pwd.getpwnam(name)
        write(target, 'uid', str(user.pw_uid))
        validate_account(user, operator)
    isolate(name, (target / 'connection.json').exists())
    gid = user.pw_gid
    check(Path('/usr/bin/openssl').is_file(), '缺少 OpenSSL，无法验证客户端更新。')
    write(target, 'client_update.py', data['updater'])
    write(target, 'relay.py', data['relay'])
    write(target, 'tailnet.py', data['network'])
    mcp = {'mcpServers': {'private-tools': {'command': '/usr/bin/python3',
                                            'args': ['-EsB', str(target / 'relay.py')]}}}
    write(target, 'mcp.json', json.dumps(mcp))
    cmd = ['runuser', '-u', name, '--', '/usr/bin/env', 'HOME=' + user.pw_dir,
           'PATH=' + user.pw_dir + '/.local/bin:/usr/local/bin:/usr/bin:/bin']
    if run(*cmd, 'claude', '--version', required=False).returncode:
        # The official installer runs entirely under the restricted account.
        check(Path('/usr/bin/curl').is_file(), 'VPS 缺少 curl，安装后可重试。')
        run(*cmd, '/bin/bash', '-c', 'set -eo pipefail; cd "$HOME"; curl -fsSL https://claude.ai/install.sh | bash -s stable',
            timeout=900)
    run(*cmd, 'claude', '--version')
    check_access(name)
    write(target, 'connection.json', json.dumps({'uid': user.pw_uid, 'host': data['host'],
          'port': data['port'], 'token': data['token']}), gid, 0o640)
    launch = 'claude --mcp-config ' + str(target / 'mcp.json')
    return {'worker': name, 'command': ('sudo -iu ' + name + ' ' + launch if Path('/usr/bin/sudo').exists()
            else 'runuser -l ' + name + " -c '" + launch + "'")}


def execute(data):
    try:
        result = install(data)
    except Refused as exc:
        result = {'error': str(exc)}
    except Exception:
        result = {'error': '无法完成 VPS 权限与环境检查。请核实 Linux、systemd、Tailscale 和管理员权限。'}
    print(json.dumps(result))
