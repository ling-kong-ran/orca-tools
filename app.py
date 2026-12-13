"""Run the cross-platform MCP console without Orca or a Node runtime."""
import importlib.util
import os
import runpy
import subprocess
import sys
from pathlib import Path

if __name__ == '__main__':
    if sys.version_info < (3, 10):
        sys.exit('Python 3.10+ required')
    root = Path(__file__).resolve().parent
    env = Path.home()/'.private-mcp'/('python-%d.%d' % sys.version_info[:2])
    exe = env/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if sys.argv[1:2] == ['--setup']:
        sys.argv.pop(1)
        if not exe.is_file():
            subprocess.run([sys.executable, '-m', 'venv', str(env)], check=True)
        subprocess.run([str(exe), '-m', 'pip', 'install', '--no-cache-dir', '-r', str(root/'services/deploy/requirements.txt')], check=True)
    if exe.is_file() and Path(sys.prefix) != env and importlib.util.find_spec('paramiko') is None:
        os.execv(str(exe), [str(exe), '-B', str(root/'app.py'), *sys.argv[1:]])
    sys.dont_write_bytecode = True
    if (root/'.harbor-web').is_file():
        sys.path.insert(0, str(root/'services/mcp-gateway'))
        import updates
        if sys.argv[1:] == ['--smoke-test']:
            import gateway
            import paramiko
            if updates.VERSION != os.environ['HARBOR_EXPECTED_VERSION']:
                sys.exit(1)
            updates.client_update(gateway.HERE, 0)
            sys.exit(0)
        os.environ['HARBOR_WEB_PACKAGE'] = '1'
        pending = updates.Updater(env.parent).pending()
        if pending:
            os.execv(pending[0], [*pending, *sys.argv[1:]])
    runpy.run_path(str(root / 'services/mcp-gateway/gateway.py'), run_name='__main__')
