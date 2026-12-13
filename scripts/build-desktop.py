"""Build and smoke-test the native application on the host OS."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'desktop'))
import bundle

NAME = 'MCP Harbor'
BUILD = ROOT/'.build/harbor'
DIST = ROOT/'dist/harbor'
PATHS = ('desktop', 'services/mcp-gateway', 'services/local-gpu-bridge',
         'services/local-gpu-bridge/plugin', 'services/deploy')


def build():
    BUILD.mkdir(exist_ok=True, parents=True)
    DIST.mkdir(exist_ok=True, parents=True)
    bundle.package(BUILD/'toolkit.zip')
    cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
           '--name', NAME, '--distpath', DIST, '--specpath', BUILD, '--workpath', BUILD/'work',
           '--osx-bundle-identifier', 'org.mcpharbor.desktop', '--log-level', 'WARN',
           '--add-data', f'{BUILD/"toolkit.zip"}{os.pathsep}.']
    for name in PATHS:
        cmd.extend(['--paths', ROOT/name])
    for name in ('services/mcp-gateway/relay.py', 'services/mcp-gateway/provision.py',
                 'services/mcp-gateway/client_update.py', 'services/mcp-gateway/relay.signed',
                 'services/local-gpu-bridge/plugin/tailnet.py'):
        cmd.extend(['--add-data', f'{ROOT/name}{os.pathsep}{Path(name).parent}'])
    subprocess.run([*cmd, ROOT/'desktop/harbor.py'], cwd=ROOT, check=True)
    mac = sys.platform == 'darwin'
    folder = DIST/(NAME + '.app' if mac else NAME)
    exe = folder/('Contents/MacOS/'+NAME if mac else NAME+'.exe' if os.name == 'nt' else NAME)
    subprocess.run([exe, '--smoke-test'], cwd=BUILD, check=True, timeout=90)
    system = 'macOS' if mac else platform.system()
    arch = {'amd64':'x86_64', 'aarch64':'arm64'}.get(platform.machine().lower(), platform.machine().lower())
    output = DIST/f'mcp-harbor-{system}-{arch}'
    if mac:
        output = output.with_suffix('.zip')
        subprocess.run(['ditto', '-c', '-k', '--keepParent', folder, output], check=True)
    elif os.name == 'nt':
        output = shutil.make_archive(str(output), 'zip', DIST, NAME)
    else:
        output = output.with_suffix('.tar.gz')
        with tarfile.open(output, 'w:gz') as archive:
            archive.add(folder, arcname=NAME)
    print(output)


if __name__ == '__main__':
    build()
