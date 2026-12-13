"""Package only reviewed cross-platform sources, without credentials or machine state."""
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ['app.py', 'services/deploy/requirements.txt', 'services/deploy/transport.py',
           'services/local-gpu-bridge/plugin/tailnet.py', 'services/local-gpu-bridge/remote_privacy.py']
SOURCES += ['services/mcp-gateway/' + name for name in
            ('gateway.py', 'index.html', 'policy.py', 'provision.py', 'relay.py', 'sample.py', 'test_gateway.py',
             'client_update.py', 'updates.py', 'relay.signed')]


def build():
    output = ROOT/'dist/mcp-harbor-web.zip'
    output.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(output, 'w') as package:
        package.writestr(zipfile.ZipInfo('mcp-harbor/.harbor-web'), b'1')
        for source in [*SOURCES, 'docs/private-mcp.md']:
            path = ROOT/source
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError('Unexpected source path.')
            name = 'README.md' if source == 'docs/private-mcp.md' else source
            entry = zipfile.ZipInfo('mcp-harbor/' + name)
            package.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return output


if __name__ == '__main__':
    print(build())
