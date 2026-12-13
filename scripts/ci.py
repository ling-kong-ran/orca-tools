"""Shared local and Actions test entry point. Never touches a real VPS."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd=ROOT):
    print('>', cwd, *args, flush=True)
    subprocess.run(args, cwd=cwd, check=True, timeout=300)


def suite(directory, *tests):
    run(sys.executable, '-m', 'unittest', *(tests or ['discover']), '-q', cwd=ROOT/directory)


if __name__ == '__main__':
    if sys.platform == 'win32':
        # Hosted runners can expose the same temp directory under an 8.3 alias.
        os.environ['TMP'] = os.environ['TEMP'] = str(Path(tempfile.gettempdir()).resolve())
    run(sys.executable, 'scripts/check.py')
    for path in ('desktop', 'services/mcp-gateway', 'services/deploy'):
        suite(path)
    for path in ('plugins/toolkit/modules/downloads/test_remote.py', 'tools/account-switcher/test_panel.py'):
        run(sys.executable, path)
    run(sys.executable, 'desktop/harbor.py', '--smoke-test')
    tests = sorted(p.relative_to(ROOT) for folder in ('plugins/toolkit', 'tools/orca-startup')
                   for p in (ROOT/folder).rglob('test*.cjs') if 'dependencies' not in p.parts and 'node_modules' not in p.parts)
    run('node', '--test', *tests)
    if sys.platform == 'linux':
        suite('services/git-broker')
    if sys.platform == 'win32':
        suite('scripts')
        suite('services/local-gpu-bridge')
    else:
        suite('scripts', 'test_git_vps_time')
        suite('services/local-gpu-bridge', 'test_remote_privacy', 'test_private_relay', 'test_transfer_time')
    run(sys.executable, 'scripts/build-private-mcp.py')
    with tempfile.TemporaryDirectory() as folder:
        with zipfile.ZipFile(ROOT/'dist/mcp-harbor-web.zip') as package:
            package.extractall(folder)
        sys.path.insert(0, str(ROOT/'services/mcp-gateway'))
        import updates
        os.environ['HARBOR_EXPECTED_VERSION'] = updates.VERSION
        run(sys.executable, '-B', 'app.py', '--smoke-test', cwd=Path(folder)/'mcp-harbor')
