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


def app_icon():
    from PySide6.QtWidgets import QApplication
    from harbor import icon
    qt = QApplication(['icons', '-platform', 'offscreen'])
    pix = icon().pixmap(64, 64)
    if sys.platform == 'win32':
        path = BUILD/'harbor.ico'
        if not pix.save(str(path), 'ICO'):
            raise RuntimeError('Cannot create Windows icon')
    else:
        from PySide6.QtCore import Qt
        folder = BUILD/'harbor.iconset'
        folder.mkdir(exist_ok=True)
        for size in (16, 32, 128, 256, 512):
            for factor, suffix in ((1, ''), (2, '@2x')):
                image = pix.scaledToWidth(size*factor, Qt.TransformationMode.SmoothTransformation)
                image.save(str(folder/f'icon_{size}x{size}{suffix}.png'))
        path = BUILD/'harbor.icns'
        subprocess.run(['iconutil', '-c', 'icns', '-o', path, folder], check=True)
    return path


def build():
    BUILD.mkdir(exist_ok=True, parents=True)
    DIST.mkdir(exist_ok=True, parents=True)
    bundle.package(BUILD/'toolkit.zip')
    cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--windowed', '--onedir',
           '--name', NAME, '--distpath', DIST, '--specpath', BUILD, '--workpath', BUILD/'work',
           '--osx-bundle-identifier', 'org.mcpharbor.desktop', '--log-level', 'WARN',
           '--add-data', f'{BUILD/"toolkit.zip"}{os.pathsep}.']
    if sys.platform in ('win32', 'darwin'):
        cmd.extend(['--icon', app_icon()])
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
