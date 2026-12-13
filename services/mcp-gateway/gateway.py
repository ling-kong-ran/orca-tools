"""Standalone local Web console and Tailscale-only MCP tool gateway."""
import argparse
import base64
import hmac
import http.server
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser

HERE = (Path(sys._MEIPASS) / 'services/mcp-gateway' if getattr(sys, 'frozen', False)
        else Path(__file__).resolve().parent)
GPU = HERE.parent / 'local-gpu-bridge'
sys.path[:0] = [str(HERE), str(GPU), str(GPU / 'plugin'), str(HERE.parent / 'deploy')]
import tailnet
import policy
import updates
from policy import compact


class LocalServer:
    """One trusted local stdio server. Only tools/list and tools/call cross this boundary."""
    def __init__(self, command):
        self.lock = threading.Lock()
        self.replies = queue.Queue(8)
        env = os.environ.copy()
        if getattr(sys, 'frozen', False):
            env.pop('LD_LIBRARY_PATH', None)
            if env.get('LD_LIBRARY_PATH_ORIG'):
                env['LD_LIBRARY_PATH'] = env['LD_LIBRARY_PATH_ORIG']
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, shell=False, env=env,
                                        creationflags=0x08000000 if os.name == 'nt' else 0)
        threading.Thread(target=self.read, daemon=True).start()
        try:
            self.call('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                      'clientInfo': {'name': 'local-console', 'version': '1.0'}})
            self.send({'method': 'notifications/initialized'})
            self.tools = []
            params = {}
            for _ in range(20):
                page = self.call('tools/list', params)
                self.tools.extend(page['tools'])
                if not page.get('nextCursor'):
                    break
                params = {'cursor': page['nextCursor']}
            else:
                raise ValueError('Too many tool pages.')
        except BaseException:
            self.close()
            raise

    def send(self, value):
        self.process.stdin.write((compact({'jsonrpc': '2.0', **value}) + '\n').encode())
        self.process.stdin.flush()

    def read(self):
        try:
            while True:
                line = self.process.stdout.readline(8 * 1024**2)
                if not line.endswith(b'\n'):
                    break
                obj = json.loads(line)
                if 'id' in obj and 'method' not in obj:
                    self.replies.put_nowait(obj)
                elif 'id' in obj:
                    # Never forward sampling, roots, elicitation or upstream server requests.
                    break
        except Exception:
            pass
        finally:
            try:
                self.replies.put_nowait(None)
            except queue.Full:
                pass

    def call(self, method, params):
        with self.lock:
            ident = secrets.token_hex(12)
            self.send({'id': ident, 'method': method, 'params': params})
            try:
                item = self.replies.get(timeout=600 if method == 'tools/call' else 30)
            except queue.Empty:
                self.process.kill()
                raise
            if not item or item.get('id') != ident or 'error' in item:
                raise ValueError()
            return item['result']

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()


class Gateway:
    def __init__(self, backend, root):
        self.backend = backend
        self.root = root
        self.lock = threading.RLock()
        self.deploy_lock = threading.Lock()
        self.tools = {}
        self.rules = {}
        self.budget = 4096
        self.before = self.after = self.calls = 0
        self.listener = None
        self.updater = None
        self.config = {}
        self.approved_host = None
        self.raw_size = len(compact(backend.tools).encode())
        for tool in backend.tools:
            try:
                public = policy.public_tool(tool)
            except (KeyError, AttributeError, TypeError, ValueError):
                continue
            if public['name'] in self.tools:
                raise ValueError('Duplicate tool name.')
            self.tools[public['name']] = public

    def preferences(self, body):
        rules = body['rules']
        budget = body['budget']
        if (not isinstance(rules, dict) or any(k not in self.tools or v not in ('summary', 'filtered')
                for k, v in rules.items()) or type(budget) is not int or not 512 <= budget <= 32768
                or len(compact([self.tools[k] for k in rules]).encode()) > 512 * 1024):
            raise ValueError()
        with self.lock:
            self.rules = dict(rules)
            self.budget = budget

    def handle(self, method, params):
        with self.lock:
            if method == 'tools/list':
                return {'tools': [v for k, v in self.tools.items() if k in self.rules]}
            name = params.get('name')
            args = params.get('arguments', {})
            if method != 'tools/call' or name not in self.rules or not isinstance(args, dict):
                raise ValueError()
            mode = self.rules[name]
        raw = self.backend.call(method, {'name': name, 'arguments': args})
        with self.lock:
            if name not in self.rules:
                raise ValueError()
            reply = policy.result(raw, mode == self.rules[name] == 'filtered', self.budget)
            self.before += len(compact(raw).encode())
            self.after += len(compact(reply).encode())
            self.calls += 1
            return reply

    def serve_peer(self, config):
        address = tailnet.address(config['host'])
        if not tailnet.accepts(address, config['peer']) or not re.fullmatch('[0-9a-f]{64}', config['token']):
            raise ValueError()
        if self.listener and self.listener.server_address != (address, config['port']):
            raise ValueError()
        self.config = config
        if not self.listener:
            self.listener = Server((address, config['port']), handler(self, None))
            threading.Thread(target=self.listener.serve_forever, daemon=True).start()

    def state(self, network=False):
        with self.lock:
            data = {'sample': getattr(self.backend, 'sample', False),
                    'tools': list(self.tools.values()), 'blocked': len(self.backend.tools)-len(self.tools),
                    'rules': self.rules, 'budget': self.budget, 'calls': self.calls,
                    'before': self.before, 'after': self.after, 'raw': self.raw_size,
                    'sent': len(compact(self.handle('tools/list', {})['tools']).encode()),
                    'peer': self.config.get('peer'), 'worker': self.config.get('worker')}
        if network:
            if self.updater:
                data.update(version=updates.VERSION, update=self.updater.status)
            try:
                own, peers = tailnet.status()
                data.update(local=own, peers=sorted(peers))
            except Exception:
                data.update(local='', peers=[])
        return data

    def deploy(self, body, probing):
        from transport import SSH, probe
        peer = tailnet.address(body['peer'])
        own, peers = tailnet.status()
        worker, admin, port = body['worker'], body['admin'], body['port']
        if peer == own or peer not in peers or type(port) is not int or not 1 <= port <= 65535:
            raise ValueError()
        if not all(re.fullmatch('[a-z][a-z0-9_]{0,29}', u) for u in (worker, admin)) or worker in ('root', admin):
            raise ValueError()
        plan = {'host': peer, 'ssh_port': port, 'ssh_user': admin}
        if probing:
            self.approved_host = None
            fp = probe(plan)['fingerprint']
            self.approved_host = (plan, worker, fp, time.monotonic())
            return {'fingerprint': fp}
        known = self.approved_host
        self.approved_host = None
        if (not known or known[:3] != (plan, worker, body['fingerprint']) or
                time.monotonic() - known[3] > 600 or body.get('confirmed') is not True):
            raise ValueError()
        connection = SSH(plan, known[2], password=body.get('password'), key_file=body.get('key') or None,
                         key_passphrase=body.get('passphrase'))
        try:
            config = {'host': own, 'peer': peer, 'worker': worker, 'port': 18779, 'token': secrets.token_hex(32)}
            package = {**config, 'admin': admin, 'network': (GPU/'plugin/tailnet.py').read_text(encoding='utf8'),
                       'updater': (HERE/'client_update.py').read_text(encoding='utf8'),
                       'relay': (HERE/'relay.py').read_text(encoding='utf8')}
            script = (HERE/'provision.py').read_bytes()
            prefix = '' if admin == 'root' else 'sudo -n '
            command = prefix + "/usr/bin/python3 -I -c 'import sys,json,base64;data=json.load(sys.stdin);exec(base64.b64decode(data.pop(\"program\")));execute(data)'"
            channel = connection.client.get_transport().open_session(timeout=15)
            channel.settimeout(1900)
            channel.exec_command(command)
            channel.sendall(compact({**package, 'program': base64.b64encode(script).decode()}).encode())
            channel.shutdown_write()
            with channel.makefile('rb') as output:
                result = json.loads(output.read(8192))
            if channel.recv_exit_status() != 0 or result.get('worker') != worker:
                return {'error': result.get('error', '部署失败，请检查管理员权限。')}
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as stream:
                stream.write(compact(config).encode())
            os.replace(stream.name, self.root/'connection.json')
            self.serve_peer(config)
            # Test the real adapter with the worker UID, never with the installation identity.
            channel = connection.client.get_transport().open_session(timeout=15)
            command = prefix + f'/usr/sbin/runuser -u {worker} -- /usr/bin/python3 -EsB /opt/private-mcp/{worker}/relay.py --check'
            channel.exec_command(command)
            channel.shutdown_write()
            end = time.monotonic() + 35
            while not channel.exit_status_ready() and time.monotonic() < end:
                time.sleep(.1)
            if not channel.exit_status_ready() or channel.recv_exit_status() != 0:
                return {'error':'账号已安装，但受限账号回连失败。请检查 Tailscale 对端、访问策略和 TCP 18779。'}
            return {'command': result['command']}
        finally:
            connection.close()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, request, client_address):
        pass


def handler(app, session):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_error(self, code, *args):
            self.send(code, {'error': 'Invalid request.'})

        def send(self, code, data, html=False):
            payload = (data if html else compact(data)).encode()
            self.send_response_only(code)
            self.send_header('Content-Type', ('text/html' if html else 'application/json') + '; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if html:
                self.send_header('Content-Security-Policy', f"default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'nonce-{session}'")
            self.end_headers()
            self.wfile.write(payload)

        def dispatch(self):
            self.connection.settimeout(20)
            host = '%s:%s' % self.server.server_address
            if self.headers.get_all('Host') != [host]:
                return self.send_error(403)
            if session:
                if self.command == 'GET' and self.path == '/':
                    page = (HERE/'index.html').read_text(encoding='utf8')
                    return self.send(200, page.replace('__TOKEN__', session), True)
                if self.headers.get_all('Origin') != ['http://' + host] or self.headers.get('X-Session') != session:
                    return self.send_error(403)
            else:
                cfg = app.config
                auth = self.headers.get_all('Authorization', [])
                if (self.path not in ('/mcp', '/client-update') or 'Origin' in self.headers or self.client_address[0] != cfg['peer']
                        or len(auth) != 1 or not hmac.compare_digest(auth[0].encode(), ('Bearer '+cfg['token']).encode())
                        or not tailnet.accepts(self.connection.getsockname()[0], cfg['peer'])):
                    return self.send_error(403)
            if (self.command != 'POST' or self.headers.get_content_type() != 'application/json'
                    or 'Transfer-Encoding' in self.headers or len(self.headers.get_all('Content-Length', [])) != 1):
                return self.send_error(400)
            try:
                size = int(self.headers['Content-Length'])
                if not 0 < size <= 1024 * 1024:
                    raise ValueError()
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError()
                if not session:
                    if self.path == '/client-update':
                        data = updates.client_update(HERE, body['revision'])
                    else:
                        data = app.handle(body['method'], body.get('params', {}))
                elif self.path == '/state':
                    data = app.state(True)
                elif self.path == '/rules':
                    app.preferences(body)
                    data = app.state()
                elif self.path == '/preview':
                    data = policy.result(body['result'], body.get('filtered') is True, app.budget)
                elif self.path in ('/probe', '/deploy'):
                    try:
                        import paramiko
                    except ImportError:
                        return self.send(400, {'error':'请先安装 SSH 依赖。python -m pip install -r services/deploy/requirements.txt'})
                    if not app.deploy_lock.acquire(False):
                        return self.send_error(409)
                    try:
                        data = app.deploy(body, self.path == '/probe')
                    finally:
                        app.deploy_lock.release()
                else:
                    return self.send_error(404)
                self.send(200, data)
            except Exception:
                self.send(400, {'error': '请检查连接、主机指纹、管理员权限和输入格式。' if session else 'Tool unavailable.'})

        do_GET = do_POST = dispatch
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-open', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=Path.home()/'.private-mcp')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cmd = args.command[1:] if args.command[:1] == ['--'] else args.command
    backend = LocalServer(cmd or [sys.executable, '-B', str(HERE/'sample.py')])
    backend.sample = not cmd
    app = Gateway(backend, args.data_dir)
    app.updater = updates.Updater(Path.home()/'.private-mcp')
    app.updater.start()
    restart = None
    try:
        path = args.data_dir/'connection.json'
        if path.exists():
            try:
                app.serve_peer(json.loads(path.read_bytes()))
            except Exception:
                print('Tailscale listener unavailable. Check the network and restart.', flush=True)
        with Server(('127.0.0.1', 0), handler(app, secrets.token_hex(32))) as server:
            url = f'http://127.0.0.1:{server.server_port}/'
            print('MCP Harbor ' + url, flush=True)
            if not args.no_open:
                webbrowser.open(url)
            server.timeout = 1
            while True:
                server.handle_request()
                if (app.updater.ready and not app.deploy_lock.locked() and
                        not backend.lock.locked() and not app.rules):
                    restart = app.updater.ready
                    break
    except KeyboardInterrupt:
        pass
    finally:
        app.updater.stop.set()
        if app.listener:
            app.listener.shutdown()
            app.listener.server_close()
        backend.close()
    if restart:
        os.execv(restart[0], [*restart, *sys.argv[1:]])


if __name__ == '__main__':
    main()
