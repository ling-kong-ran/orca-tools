"""Orca desktop integration. Only the bundled local-tools.toolkit can be installed."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

KEY = 'local-tools.toolkit'


class OrcaError(Exception):
    pass


def candidates(platform, home, env):
    if platform == 'win32':
        for root in (Path(env.get('LOCALAPPDATA') or home/'AppData/Local')/'Programs',
                     Path(env.get('ProgramFiles') or 'C:/Program Files')):
            yield root/'orca/resources/bin/orca.exe'
    elif platform == 'darwin':
        for root in (Path('/Applications'), home/'Applications'):
            yield root/'Orca.app/Contents/Resources/bin/orca'
    else:
        for root in (Path('/opt/Orca'), Path('/opt/orca'), Path('/usr/lib/orca'), home/'.local/share/Orca'):
            yield root/'resources/bin/orca'
            yield root/'resources/bin/orca-ide'
    # On Linux "orca" on PATH commonly belongs to the GNOME screen reader.
    if platform != 'linux':
        found = shutil.which('orca.exe' if platform == 'win32' else 'orca', path=env.get('PATH'))
        if found:
            yield Path(found)


def version(value):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?', value or '')
    if not match:
        raise OrcaError('无法识别版本号，已停止安装。')
    return tuple(map(int, match.groups()))


class Toolkit:
    def __init__(self, source, executable=None, execute=subprocess.run):
        self.source = Path(source).resolve()
        self.exe = executable or next((p for p in candidates(sys.platform, Path.home(), os.environ)
                                       if p.is_file() and os.access(p, os.X_OK)), None)
        self.execute = execute

    def run(self, operation, *args):
        if not self.exe:
            raise OrcaError('未找到 Orca。请先安装 Orca 桌面端，或手动选择其 resources/bin 目录内的 CLI。')
        env = {k:v for k,v in os.environ.items() if k.upper() not in
               {'ORCA_ENVIRONMENT', 'ORCA_PAIRING_CODE', 'ORCA_CLI_CWD', 'ELECTRON_RUN_AS_NODE', 'NODE_OPTIONS'}}
        if 'LD_LIBRARY_PATH_ORIG' in env:
            env['LD_LIBRARY_PATH'] = env['LD_LIBRARY_PATH_ORIG']
        elif getattr(sys, 'frozen', False):
            env.pop('LD_LIBRARY_PATH', None)
        local = [] if operation == 'inspect' else ['--environment', 'local']
        try:
            output = self.execute([str(self.exe), 'plugin', operation, *args, *local, '--json'],
                                  capture_output=True, stdin=subprocess.DEVNULL, timeout=90, env=env,
                                  creationflags=0x08000000 if os.name == 'nt' else 0)
            value = json.loads(output.stdout or output.stderr)
            if not isinstance(value, dict):
                raise ValueError()
        except (ValueError, OSError, subprocess.SubprocessError):
            raise OrcaError('无法调用 Orca CLI，请启动 Orca 并确认其支持 plugin 命令。') from None
        if output.returncode == 0 and value.get('ok') is True:
            return value['result']
        error = value.get('error') or {}
        if operation == 'install' and error.get('code') == 'approval_required' and '--approve' not in args:
            data = error.get('data') or error.get('details') or error
            fingerprint = data.get('approvalFingerprint')
            if isinstance(fingerprint, str) and re.fullmatch(r'ap1-[A-Za-z0-9_+/=-]{10,200}', fingerprint):
                return {'approval': fingerprint}
        if error.get('code') == 'approval_stale':
            raise OrcaError('插件内容已改变，请重新检测、核对后再安装。')
        raise OrcaError('Orca 未完成操作。请检查桌面端是否正在运行、插件系统是否开启，或升级 Orca。')

    def inspect(self):
        info = self.run('inspect', str(self.source))
        plugin = info.get('plugin') or {}
        grants = plugin.get('grants') or {}
        caps = [cap.get('kind') for cap in grants.get('capabilities', [])]
        if (info.get('valid') is not True or plugin.get('pluginKey') != KEY or not info.get('contentHash')
                or grants.get('execution') != 'trusted-worker' or caps != ['notifications:show']):
            raise OrcaError('插件标识、内容或权限与内置版本不符，已停止安装。')
        version(plugin['version'])
        return plugin['version'], info['contentHash']

    def detect(self):
        bundle, digest = self.inspect()
        installed = next((p for p in self.run('list')['plugins'] if p.get('pluginKey') == KEY), None)
        current = installed['version'] if installed else ''
        if installed and installed.get('isDev'):
            raise OrcaError('检测到开发模式下的 Toolkit，已保留现有开发版本。')
        return {'version':bundle, 'digest':digest, 'current':current,
                'status': ('pending' if installed.get('needsReconsent') else installed.get('status')) if installed else 'missing',
                'upgrade': not installed or version(current) < version(bundle)}

    def install(self, reviewed):
        latest = self.detect()
        if latest != reviewed or not latest['upgrade']:
            raise OrcaError('插件状态已变化或已是最新版本，请刷新检测。')
        output = self.run('install', str(self.source))
        if 'approval' in output:
            if self.inspect() != (reviewed['version'], reviewed['digest']):
                raise OrcaError('插件内容已改变，授权已取消。')
            self.run('install', str(self.source), '--approve', output['approval'])
        final = self.detect()
        if final['current'] != reviewed['version']:
            raise OrcaError('未能验证安装版本。请在 Orca 中刷新插件列表后重新检测。')
        return final
