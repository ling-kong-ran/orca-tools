"""Signed stable updates. The distribution channel never supplies the trust anchor."""
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile

VERSION = '1.0.0'
KEY = 'MCowBQYDK2VwAyEAbeStuCfZeyXfMcJHF4D+/qPoWEat23qH9T8EYugsmV0='
RELEASES = 'https://github.com/ling-kong-ran/mcp-harbor/releases/'
MAX_SIZE = 256 * 1024 * 1024
PERIOD = 6 * 3600


def client_record(folder):
    source = (folder/'relay.py').read_text(encoding='utf8')
    revision = int(re.search(r'^REVISION = ([0-9]+)$', source, re.MULTILINE)[1])
    return {'type':'harbor-relay-v1', 'revision':revision, 'source':source}


def client_update(folder, revision):
    if type(revision) is not int or revision < 0:
        raise ValueError()
    record = client_record(folder)
    if revision >= record['revision']:
        return {}
    packet = (folder/'relay.signed').read_bytes()
    if verify(packet) != record:
        raise ValueError()
    return json.loads(packet)


def version(value):
    if not re.fullmatch(r'(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}', value, re.ASCII):
        raise ValueError('Invalid version')
    return tuple(map(int, value.split('.')))


def verify(document):
    from cryptography.hazmat.primitives.serialization import load_der_public_key
    record = json.loads(document)
    body = base64.b64decode(record['body'], validate=True)
    signature = base64.b64decode(record['signature'], validate=True)
    load_der_public_key(base64.b64decode(KEY)).verify(signature, body)
    return json.loads(body)


def target():
    if not getattr(sys, 'frozen', False):
        return 'web.zip'
    os_name = 'macOS' if sys.platform == 'darwin' else platform.system()
    arch = platform.machine().lower()
    arch = {'amd64':'x86_64', 'aarch64':'arm64'}.get(arch, arch)
    return f'{os_name}-{arch}.' + ('tar.gz' if sys.platform == 'linux' else 'zip')


def fetch(suffix, limit):
    req = urllib.request.Request(RELEASES + suffix, headers={'User-Agent':'MCP-Harbor'})
    with urllib.request.urlopen(req, timeout=30) as response:
        if not response.url.startswith('https://'):
            raise ValueError()
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError()
    return data


def command(folder, kind):
    if kind == 'web.zip':
        return [sys.executable, '-B', str(folder/'mcp-harbor/app.py')]
    if kind.startswith('macOS-'):
        return [str(folder/'MCP Harbor.app/Contents/MacOS/MCP Harbor')]
    return [str(folder/'MCP Harbor'/('MCP Harbor.exe' if kind.startswith('Windows-') else 'MCP Harbor'))]


def environment():
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1')
    if getattr(sys, 'frozen', False):
        env.pop('LD_LIBRARY_PATH', None)
        if env.get('LD_LIBRARY_PATH_ORIG'):
            env['LD_LIBRARY_PATH'] = env['LD_LIBRARY_PATH_ORIG']
    return env


def install(folder, kind, archive, digest, release):
    if hashlib.sha256(archive).hexdigest() != digest:
        raise ValueError('Invalid asset digest')
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        path = Path(staging)/kind
        path.write_bytes(archive)
        app = Path(staging)/'app'
        app.mkdir()
        if kind.startswith('macOS-'):
            subprocess.run(['/usr/bin/ditto', '-x', '-k', path, app], check=True, timeout=120)
        elif kind.endswith('tar.gz'):
            with tarfile.open(path) as package:
                package.extractall(app, filter='data')
        else:
            with zipfile.ZipFile(path) as package:
                package.extractall(app)
        subprocess.run([*command(app, kind), '--smoke-test'], check=True, timeout=90,
                       env=dict(environment(), HARBOR_EXPECTED_VERSION=release), cwd=app)
        destination = folder/release
        if not destination.exists():
            os.rename(app, destination)
        else:
            raise FileExistsError(destination)


class Updater:
    def __init__(self, root):
        self.kind = target()
        self.folder = root/'updates'/self.kind
        self.enabled = (getattr(sys, 'frozen', False) or os.environ.get('HARBOR_WEB_PACKAGE') == '1')
        self.enabled = self.enabled and os.environ.get('MCP_HARBOR_UPDATES') != '0'
        self.status = '等待检查' if self.enabled else '自动更新已关闭'
        self.ready = None
        self.stop = threading.Event()

    def pending(self):
        if not self.enabled:
            return None
        try:
            manifest = verify((self.folder/'current').read_bytes())
            release = manifest['version']
            if (version(release) > version(VERSION) and self.kind in manifest['assets']
                    and (self.folder/release).is_dir()):
                return command(self.folder/release, self.kind)
        except Exception:
            pass
        return None

    def check(self):
        self.status = '检查更新中'
        document = fetch('latest/download/harbor.json', 16384)
        manifest = verify(document)
        release = manifest['version']
        if version(release) <= version(VERSION):
            self.status = '已是最新版本'
            return
        digest = manifest['assets'][self.kind]
        self.folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.status = '正在下载 ' + release
        archive = fetch(f'download/v{release}/mcp-harbor-{self.kind}', MAX_SIZE)
        install(self.folder, self.kind, archive, digest, release)
        with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as f:
            f.write(document)
        os.replace(f.name, self.folder/'current')
        self.ready = self.pending()
        self.status = '已安装 ' + release + '，等待空闲重启'

    def monitor(self):
        while not self.stop.is_set():
            try:
                self.check()
            except urllib.error.HTTPError as exc:
                self.status = '暂无稳定发布' if exc.code == 404 else '检查失败，将重试'
            except Exception:
                self.status = '更新未通过检查，保留当前版本'
            if self.ready or self.stop.wait(PERIOD):
                return

    def start(self):
        if self.enabled:
            threading.Thread(target=self.monitor, daemon=True).start()
