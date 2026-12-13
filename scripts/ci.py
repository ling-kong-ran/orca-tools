"""Shared local and Actions test entry point. Never touches a real VPS."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd=ROOT):
    print('>', *args, flush=True)
    subprocess.run(args, cwd=cwd, check=True)


def suite(directory, *tests):
    run(sys.executable, '-m', 'unittest', *(tests or ['discover']), '-q', cwd=ROOT/directory)


if __name__ == '__main__':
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
