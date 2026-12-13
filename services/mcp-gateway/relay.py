"""Remote Claude stdio adapter. Installed as a dedicated unprivileged Linux user."""
import json
import os
from pathlib import Path
import socket
import sys
import tailnet
import time

REVISION = 1


def restricted():
    if os.geteuid() == 0 or set(os.getgroups()) - {os.getgid()}:
        return False
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        try:
            sock.settimeout(1)
            sock.connect('/run/tailscale/tailscaled.sock')
        except PermissionError:
            return True
        except OSError:
            pass
    return False


def forward(config, method, params):
    if not restricted() or config['uid'] != os.geteuid():
        raise PermissionError()
    connection = tailnet.Connection(tailnet.address(config['host']), config['port'], timeout=650)
    try:
        connection.request('POST', '/mcp', json.dumps({'method': method, 'params': params}).encode(),
                           {'Authorization': 'Bearer ' + config['token'], 'Content-Type': 'application/json'})
        reply = connection.getresponse()
        if reply.status != 200:
            raise ValueError()
        return json.loads(reply.read(1024 * 1024 + 1))
    finally:
        connection.close()


def respond(config, request):
    method = request['method']
    if method == 'initialize':
        version = request.get('params', {}).get('protocolVersion')
        if version not in ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'):
            version = '2025-06-18'
        result = {'protocolVersion': version, 'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'private-tools', 'version': '1.0.0'}}
    elif method == 'ping':
        result = {}
    elif method in ('tools/list', 'tools/call'):
        result = forward(config, method, request.get('params', {}))
    else:
        raise ValueError()
    return result


def main():
    config = json.loads(Path(__file__).with_name('connection.json').read_bytes())
    if sys.argv[1:] == ['--check']:
        if not isinstance(forward(config, 'tools/list', {}).get('tools'), list):
            raise ValueError()
        return
    revision, handler, next_check = REVISION, respond, 0
    for line in sys.stdin.buffer:
        ident = None
        try:
            if len(line) > 1024 * 1024:
                raise ValueError()
            request = json.loads(line)
            if 'id' not in request:
                continue
            ident = request['id']
            if time.monotonic() >= next_check:
                from client_update import refresh
                update = refresh(config, restricted, revision, Path.home()/'.private-mcp/relay.signed')
                if update:
                    revision, handler = update
                next_check = time.monotonic() + 6*3600
            result = handler(config, request)
            response = {'result': result}
        except Exception:
            response = {'error': {'code': -32000, 'message': 'Private tool unavailable. Check local approval and access.'}}
        print(json.dumps({'jsonrpc': '2.0', 'id': ident, **response}, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit('Private tool configuration unavailable.')
